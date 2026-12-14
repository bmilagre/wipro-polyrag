#!/usr/bin/env bash
# Rescore the compared runs on Redwood 0.5.1 gold (product annotation rule product-v2), test, with CIs.
set -euo pipefail
# Exactly one directory per glob; several or no matches would silently build wrong paths.
one_dir() { [ $# -eq 1 ] && [ -d "$1" ] || { echo "ERROR: expected exactly one directory, got: $*" >&2; exit 1; }; echo "$1"; }
EXP=$HOME/wipro-gliner-exp; PY=$HOME/wipro-polyrag/.venv/bin/python; export PYTHONPATH=$EXP/src
GOLD=$EXP/gold-0.5.1/extraktion
D=$HOME/wipro-runs/gliner/measures-20261114T134444Z/split-0.5.0/daterule
V2DIR=$(one_dir "$HOME"/wipro-runs/slm/official-redwood-0.5.0-tf1-v2-*)
V2="$V2DIR/redwood-test/daterule"
OUT=$HOME/wipro-runs/gliner/measures-20261114T134444Z/gold-0.5.1; mkdir -p $OUT
RUNS=(--run gliner-tf1-v1=$D/gliner-date-cue-v1.jsonl --run gliner-tf1-v1-en=$D/gliner-en-date-cue-v1.jsonl
      --run slm-tf1-v1=$D/slm-date-cue-v1.jsonl --run slm-tf1-v2=$V2/slm-tf1-v2-rules-date-cue-v1.jsonl)
[[ -n "${SLM_EN:-}" ]] && RUNS+=(--run slm-tf1-v1-en=$SLM_EN)
echo "== gold 0.5.1, with date-cue-v1, strict"
$PY $EXP/scripts/bootstrap_extraction.py $GOLD "${RUNS[@]}" --value-norm strict --out $OUT/ci-date${SLM_EN:+-en}.json
echo "== gold 0.5.1, with date-cue-v1, product-lenient-v1"
$PY $EXP/scripts/bootstrap_extraction.py $GOLD "${RUNS[@]}" --value-norm product-lenient-v1 --out $OUT/ci-date-lenient${SLM_EN:+-en}.json
echo "== per field, test stage A, strict (gold 0.5.1)"
for r in "${RUNS[@]}"; do [[ $r == --run ]] && continue; n=${r%%=*}; f=${r#*=}
  $PY $EXP/scripts/score_extraction.py $f $GOLD --value-norm strict --split test --out $OUT/$n.json > /dev/null
  $PY - $OUT/$n.json $n <<'PY'
import json, sys
F=('customer_name','document_identifier','document_type','document_version','effective_date','expiration_date','organization_name','product_name','supersedes_reference')
b=json.load(open(sys.argv[1]))['stages']['A']['test/value']; f1=[b.get(f,{}).get('f1') or 0.0 for f in F]
pr=b['product_name']
print(f'  {sys.argv[2]:18}'+''.join(f'{v:7.3f}' for v in f1)+f'{sum(f1)/9:8.4f}   product P {pr["precision"] or 0:.3f} R {pr["recall"] or 0:.3f}')
PY
done
echo "GOLD051 DONE"
