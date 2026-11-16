#!/usr/bin/env bash
# Re-evaluate an existing measures run against another gold version/split (no new extraction).
# Thresholds are chosen on the new development split after the rules, then frozen for test.
set -euo pipefail
EXP="$(cd "$(dirname "$0")/../.." && pwd)"
RUN="${1:?run dir}"; GOLD="${2:?gold extraktion dir}"; TAG="${3:?tag, e.g. split-0.5.0}"
export PYTHONPATH="$EXP/src"
PY="$HOME/wipro-polyrag/.venv/bin/python"
R="$HOME/wipro-rag-datasets/datasets/redwood-contracts-ext/build"
SLM_ALL="$(mktemp)"
cat "$HOME/wipro-polyrag/runs/slm-gemma4-e4b-dev/candidates.jsonl" "$HOME/wipro-polyrag/runs/slm-gemma4-e4b-test/candidates.jsonl" > "$SLM_ALL"
OUT="$RUN/$TAG"; mkdir -p "$OUT"
RULES=(--rule role-context-v1 --rule supersedes-trigger-v1)
pp () { [[ -f "$2" ]] || "$PY" "$EXP/scripts/postprocess_candidates.py" "$1" "$R/corpus.jsonl" "${@:3}" --output "$2" > /dev/null; }
sc () { for s in development test; do
          "$PY" "$EXP/scripts/score_extraction.py" "$1" "$GOLD" --value-norm strict --split "$s" --out "${1%.jsonl}.$s.tf1.json" > /dev/null; done; }
echo '{"thresholds": {"customer_name":0.5,"document_identifier":0.5,"document_type":0.5,"document_version":0.5,"effective_date":0.5,"expiration_date":0.5,"organization_name":0.5,"product_name":0.5,"supersedes_reference":0.5}}' > "$OUT/t05.json"
for pack in tf1-v1 tf1-v1-en; do
  all="$OUT/gliner-$pack-all.jsonl"
  [[ -f "$all" ]] || cat "$RUN/development-$pack/candidates.jsonl" "$RUN/test-$pack/candidates.jsonl" > "$all"
  pp "$all" "$OUT/gliner-$pack-t05.jsonl" --thresholds "$OUT/t05.json"
  pp "$all" "$OUT/gliner-$pack-rules.jsonl" "${RULES[@]}"
  pp "$OUT/gliner-$pack-rules.jsonl" "$OUT/gliner-$pack-t05-rules.jsonl" --thresholds "$OUT/t05.json"
  echo "== sweep $pack on new development (after rules)"
  "$PY" "$EXP/scripts/sweep_field_thresholds.py" "$OUT/gliner-$pack-rules.jsonl" "$GOLD" --split development \
    --out "$OUT/field-thresholds-$pack.json"
  pp "$OUT/gliner-$pack-rules.jsonl" "$OUT/gliner-$pack-tfield-rules.jsonl" --thresholds "$OUT/field-thresholds-$pack.json"
  for v in t05 t05-rules tfield-rules; do sc "$OUT/gliner-$pack-$v.jsonl"; done
done
cp "$SLM_ALL" "$OUT/slm-base.jsonl"; pp "$SLM_ALL" "$OUT/slm-rules.jsonl" "${RULES[@]}"
for v in base rules; do sc "$OUT/slm-$v.jsonl"; done
"$PY" - "$OUT" <<'EOF' | tee "$OUT/SUMMARY.txt"
import json, sys
from pathlib import Path
F = ('customer_name', 'document_identifier', 'document_type', 'document_version', 'effective_date',
     'expiration_date', 'organization_name', 'product_name', 'supersedes_reference')
S = ('cust', 'id', 'type', 'ver', 'eff', 'exp', 'org', 'prod', 'sup')
out = Path(sys.argv[1])
for split in ('development', 'test'):
    print(f'\n### {split} (stage A, value F1)')
    print(f"{'variant':28}" + ''.join(f'{s:>6}' for s in S) + '  macro')
    for p in sorted(out.glob(f'*.{split}.tf1.json')):
        rep = json.loads(p.read_text(encoding='utf-8'))
        block = next(iter(rep['stages']['A'].values()))
        f1 = [block.get(f, {}).get('f1') or 0.0 for f in F]
        print(f"{p.name.split('.')[0]:28}" + ''.join(f'{x:6.2f}' for x in f1) + f'  {sum(f1)/len(f1):.3f}  (docs {rep["documents"]})')
EOF
rm -f "$SLM_ALL"
echo "RESPLIT DONE"
