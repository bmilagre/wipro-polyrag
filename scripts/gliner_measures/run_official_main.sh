#!/usr/bin/env bash
# Main comparison from the official GLiNER run (final.jsonl = frozen thresholds + rules) + date-cue-v1,
# against the official SLM runs; gold 0.5.1, official product-v2 scoring, stage A, paired bootstrap.
set -euo pipefail
# Exactly one directory per glob; several or no matches would silently build wrong paths.
one_dir() { [ $# -eq 1 ] && [ -d "$1" ] || { echo "ERROR: expected exactly one directory, got: $*" >&2; exit 1; }; echo "$1"; }
EXP=$HOME/wipro-gliner-exp; PY=$HOME/wipro-polyrag/.venv/bin/python; export PYTHONPATH=$EXP/src
C=$HOME/wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl; GOLD=$EXP/gold-0.5.1/extraktion
G=$(one_dir "$HOME"/wipro-runs/gliner/official-redwood-0.5.0-*); OUT="$G/daterule-gold-0.5.1"; mkdir -p "$OUT"
EN=$(cat $EXP/SLM_RUN_EN)/redwood-test/daterule/slm-tf1-v1-en-rules-date-cue-v1.jsonl
V2DIR=$(one_dir "$HOME"/wipro-runs/slm/official-redwood-0.5.0-tf1-v2-*)
V2="$V2DIR/redwood-test/daterule/slm-tf1-v2-rules-date-cue-v1.jsonl"
for p in tf1-v1 tf1-v1-en; do
  $PY $EXP/scripts/postprocess_candidates.py $G/redwood-test-$p/final.jsonl $C --rule date-cue-v1 --output $OUT/gliner-$p-date-cue-v1.jsonl > /dev/null
done
RUNS=(--run gliner-tf1-v1-en=$OUT/gliner-tf1-v1-en-date-cue-v1.jsonl --run slm-tf1-v1-en=$EN
      --run gliner-tf1-v1=$OUT/gliner-tf1-v1-date-cue-v1.jsonl --run slm-tf1-v2=$V2)
$PY $EXP/scripts/bootstrap_extraction.py $GOLD "${RUNS[@]}" --value-norm product-lenient-v1 --out $OUT/ci-main.json
$PY $EXP/scripts/bootstrap_extraction.py $GOLD "${RUNS[@]}" --value-norm product-lenient-v1 --reference gliner-tf1-v1 --out $OUT/ci-vs-primary.json | tail -3
for r in "${RUNS[@]}"; do [[ $r == --run ]] && continue; n=${r%%=*}; f=${r#*=}
  $PY $EXP/scripts/score_extraction.py $f $GOLD --split test --value-norm product-lenient-v1 --out $OUT/$n.json > /dev/null
  $PY - $OUT/$n.json $n <<'PY'
import json, sys
F=('customer_name','document_identifier','document_type','document_version','effective_date','expiration_date','organization_name','product_name','supersedes_reference')
for st in 'AB':
    b=json.load(open(sys.argv[1]))['stages'][st]['test/value']; f=[b[x]['f1'] or 0 for x in F]
    print(st, sys.argv[2].ljust(18), ' '.join(f'{v:.3f}' for v in f), f'{sum(f)/9:.4f}')
PY
done
echo "OFFICIAL MAIN DONE"
