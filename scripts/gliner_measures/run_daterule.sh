#!/usr/bin/env bash
# Compare date-role-v1 and date-cue-v1 on GLiNER and SLM candidates (Redwood 0.5.0).
# The rule is chosen on development only (mean macro-F1 of both methods, stage A), then reported on test.
set -euo pipefail
EXP="$(cd "$(dirname "$0")/../.." && pwd)"
RUN="${1:?measures run dir}"; GOLD="${2:?gold extraktion dir}"
export PYTHONPATH="$EXP/src"
PY="$HOME/wipro-polyrag/.venv/bin/python"
R="$HOME/wipro-rag-datasets/datasets/redwood-contracts-ext/build"
IN="$RUN/split-0.5.0"; OUT="$IN/daterule"; mkdir -p "$OUT"
TH="$EXP/docs/manifeste/gliner-field-thresholds-tf1-v1.json"
pp () { [[ -f "$2" ]] || "$PY" "$EXP/scripts/postprocess_candidates.py" "$1" "$R/corpus.jsonl" "${@:3}" --output "$2" > /dev/null; }
sc () { for s in development test; do
          "$PY" "$EXP/scripts/score_extraction.py" "$1" "$GOLD" --value-norm strict --split "$s" --out "${1%.jsonl}.$s.tf1.json" > /dev/null; done; }
# GLiNER official config (tf1-v1 + frozen thresholds + role/supersedes rules), then date rule
pp "$IN/gliner-tf1-v1-rules.jsonl" "$OUT/gliner-none.jsonl" --thresholds "$TH"
for d in date-role-v1 date-cue-v1; do pp "$OUT/gliner-none.jsonl" "$OUT/gliner-$d.jsonl" --rule "$d"; done
# SLM (earlier run, tf1-v1 descriptions) with role/supersedes rules, then date rule
cp "$IN/slm-rules.jsonl" "$OUT/slm-none.jsonl"
for d in date-role-v1 date-cue-v1; do pp "$OUT/slm-none.jsonl" "$OUT/slm-$d.jsonl" --rule "$d"; done
for f in "$OUT"/*-none.jsonl "$OUT"/*-date-*.jsonl; do sc "$f"; done
"$PY" - "$OUT" <<'EOF' | tee "$OUT/SUMMARY.txt"
import json, sys
from pathlib import Path
F = ('customer_name', 'document_identifier', 'document_type', 'document_version', 'effective_date',
     'expiration_date', 'organization_name', 'product_name', 'supersedes_reference')
out = Path(sys.argv[1])
def get(name, split, stage):
    rep = json.loads((out / f'{name}.{split}.tf1.json').read_text(encoding='utf-8'))
    b = next(iter(rep['stages'][stage].values()))
    f1 = {f: (b.get(f, {}).get('f1') or 0.0) for f in F}
    return f1, sum(f1.values()) / len(F)
for stage in ('A', 'B'):
    for split in ('development', 'test'):
        print(f'\n### stage {stage}, {split}')
        print(f"{'variant':22}{'eff':>7}{'exp':>7}{'macro':>8}")
        for m in ('gliner', 'slm'):
            for d in ('none', 'date-role-v1', 'date-cue-v1'):
                f1, mac = get(f'{m}-{d}', split, stage)
                print(f"{m + ' ' + d:22}{f1['effective_date']:7.3f}{f1['expiration_date']:7.3f}{mac:8.4f}")
dev = {d: sum(get(f'{m}-{d}', 'development', 'A')[1] for m in ('gliner', 'slm')) / 2 for d in ('none', 'date-role-v1', 'date-cue-v1')}
choice = max(dev, key=dev.get)
print('\nmean dev macro (stage A):', {k: round(v, 4) for k, v in dev.items()}, '-> chosen on development:', choice)
(out / 'CHOICE.json').write_text(json.dumps({'chosen_on': 'development, mean macro-F1 of GLiNER and SLM, stage A',
                                             'dev_mean_macro': dev, 'choice': choice}, indent=2) + '\n')
EOF
echo "DATERULE DONE"
