#!/usr/bin/env bash
# Main comparison: same descriptions (tf1-v1-en), gold 0.5.1, official product-v2 scoring, shared rules + date-cue-v1.
set -euo pipefail
# Paths default to the VM layout under $HOME; override via environment variables.
EXP="${WIPRO_GLINER_EXP:-$HOME/wipro-gliner-exp}"
RUNS="${WIPRO_RUNS:-$HOME/wipro-runs}"
PY="${WIPRO_PYTHON:-$HOME/wipro-polyrag/.venv/bin/python}"
export PYTHONPATH="$EXP/src"
"$PY" $EXP/scripts/bootstrap_extraction.py $EXP/gold-0.5.1/extraktion --value-norm product-lenient-v1 --run gliner-tf1-v1-en=$RUNS/gliner/measures-20261114T134444Z/split-0.5.0/daterule/gliner-en-date-cue-v1.jsonl --run slm-tf1-v1-en=$RUNS/slm/official-redwood-0.5.0-tf1-v1-en-20261115T091615Z-8ed503b463c1/redwood-test/daterule/slm-tf1-v1-en-rules-date-cue-v1.jsonl --out $RUNS/gliner/measures-20261114T134444Z/gold-0.5.1/ci-main.json
for n in gliner-tf1-v1=$RUNS/gliner/measures-20261114T134444Z/split-0.5.0/daterule/gliner-date-cue-v1.jsonl gliner-tf1-v1-en=$RUNS/gliner/measures-20261114T134444Z/split-0.5.0/daterule/gliner-en-date-cue-v1.jsonl slm-tf1-v1-en=$RUNS/slm/official-redwood-0.5.0-tf1-v1-en-20261115T091615Z-8ed503b463c1/redwood-test/daterule/slm-tf1-v1-en-rules-date-cue-v1.jsonl slm-tf1-v2=$(ls -d "$RUNS"/slm/official-redwood-0.5.0-tf1-v2-*)/redwood-test/daterule/slm-tf1-v2-rules-date-cue-v1.jsonl; do
  "$PY" $EXP/scripts/score_extraction.py ${n#*=} $EXP/gold-0.5.1/extraktion --split test --value-norm product-lenient-v1 --out $RUNS/gliner/measures-20261114T134444Z/gold-0.5.1/${n%%=*}.official.json > /dev/null
  "$PY" -c "import json;F=(\"customer_name\",\"document_identifier\",\"document_type\",\"document_version\",\"effective_date\",\"expiration_date\",\"organization_name\",\"product_name\",\"supersedes_reference\");b=json.load(open(\"$RUNS/gliner/measures-20261114T134444Z/gold-0.5.1/${n%%=*}.official.json\"))[\"stages\"][\"A\"][\"test/value\"];f=[b[x][\"f1\"] or 0 for x in F];print(\"${n%%=*}\".ljust(18),\" \".join(f\"{v:.3f}\" for v in f),f\"{sum(f)/9:.4f}\")"
done
echo MAIN DONE
