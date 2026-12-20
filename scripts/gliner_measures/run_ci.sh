#!/usr/bin/env bash
# Paired bootstrap CIs (test 0.5.0, stage A) and product-lenient-v1 sensitivity for the compared runs.
set -euo pipefail
# Exactly one directory per glob; several or no matches would silently build wrong paths.
one_dir() { [ $# -eq 1 ] && [ -d "$1" ] || { echo "ERROR: expected exactly one directory, got: $*" >&2; exit 1; }; echo "$1"; }
EXP=$HOME/wipro-gliner-exp; PY=$HOME/wipro-polyrag/.venv/bin/python; export PYTHONPATH=$EXP/src
GOLD=$EXP/gold-0.5.0/extraktion
D=$HOME/wipro-runs/gliner/measures-20261114T134444Z/split-0.5.0/daterule
V2DIR=$(one_dir "$HOME"/wipro-runs/slm/official-redwood-0.5.0-tf1-v2-*)
V2="$V2DIR/redwood-test/daterule"
OUT=$HOME/wipro-runs/gliner/measures-20261114T134444Z/split-0.5.0/ci; mkdir -p $OUT
RUNS=(--run gliner-tf1-v1=$D/gliner-date-cue-v1.jsonl --run gliner-tf1-v1-en=$D/gliner-en-date-cue-v1.jsonl
      --run slm-tf1-v1=$D/slm-date-cue-v1.jsonl --run slm-tf1-v2=$V2/slm-tf1-v2-rules-date-cue-v1.jsonl)
EXTRA=${SLM_EN:-}
[[ -n "$EXTRA" ]] && RUNS+=(--run slm-tf1-v1-en=$EXTRA)
echo "== without date rule (official configs: GLiNER thresholds+rules, SLM rules)"
$PY $EXP/scripts/bootstrap_extraction.py $GOLD --value-norm strict --run gliner-tf1-v1=$D/gliner-none.jsonl --run slm-tf1-v1=$D/slm-none.jsonl \
  --out $OUT/ci-nodate.json
echo "== with date-cue-v1 (all runs), strict"
$PY $EXP/scripts/bootstrap_extraction.py $GOLD "${RUNS[@]}" --value-norm strict --out $OUT/ci-date.json
echo "== with date-cue-v1, value_norm product-lenient-v1"
$PY $EXP/scripts/bootstrap_extraction.py $GOLD "${RUNS[@]}" --value-norm product-lenient-v1 --out $OUT/ci-date-lenient.json
echo "== product_name F1 strict vs lenient (test, stage A)"
for r in "${RUNS[@]}"; do [[ $r == --run ]] && continue; n=${r%%=*}; f=${r#*=}
  for vn in strict product-lenient-v1; do
    $PY $EXP/scripts/score_extraction.py $f $GOLD --split test --value-norm $vn --out $OUT/$n.$vn.json > /dev/null
  done
  $PY -c "import json,sys;g=lambda p:json.load(open(p))['stages']['A']['test/value']['product_name'];a,b=g('$OUT/$n.strict.json'),g('$OUT/$n.product-lenient-v1.json');print(f'  $n'.ljust(22),'strict',round(a['f1'] or 0,3),'lenient',round(b['f1'] or 0,3),'P',round(b['precision'] or 0,3),'R',round(b['recall'] or 0,3))"
done
echo "CI DONE"
