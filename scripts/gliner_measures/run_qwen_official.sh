#!/usr/bin/env bash
# Second SLM (qwen3:4b-instruct-2507-q4_K_M, run of 01.12.2026) scored like the official TF1 comparison
# (15.11.2026): date-cue-v1, gold 0.5.1, product-lenient-v1, paired bootstrap. Writes only to a new subfolder.
set -euo pipefail
# Exactly one directory per glob; several or no matches would silently build wrong paths.
one_dir() { [ $# -eq 1 ] && [ -d "$1" ] || { echo "ERROR: expected exactly one directory, got: $*" >&2; exit 1; }; echo "$1"; }
EXP=$HOME/wipro-gliner-exp; PY=$HOME/wipro-polyrag/.venv/bin/python; export PYTHONPATH=$EXP/src
R=$HOME/wipro-runs/slm/official-redwood-0.5.0-qwen3-4b-20261201T094658Z-8ed503b463c1; O=$R/offiziell-gold-0.5.1; mkdir -p $O
C=$(cat $R/DATASET_DIR)/datasets/redwood-contracts-ext/build/corpus.jsonl; [ -f "$C" ] || C=$HOME/wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl
GOLD=$EXP/gold-0.5.1/extraktion; G=$HOME/wipro-runs/gliner/official-redwood-0.5.0-20261114T142936Z-8ed503b463c1/daterule-gold-0.5.1
M=$HOME/wipro-runs/gliner/measures-20261114T134444Z/split-0.5.0/daterule; SLM=$HOME/wipro-runs/slm
V2DIR=$(one_dir "$SLM"/official-redwood-0.5.0-tf1-v2-*)
echo "Korpus $C"
for p in tf1-v1 tf1-v1-en tf1-v2; do
  $PY $EXP/scripts/postprocess_candidates.py $R/redwood-test-$p/final.jsonl $C --rule date-cue-v1 --output $O/qwen-$p-rules-date-cue-v1.jsonl > /dev/null
done
RUNS=(gliner-tf1-v1=$G/gliner-tf1-v1-date-cue-v1.jsonl gliner-tf1-v1-en=$G/gliner-tf1-v1-en-date-cue-v1.jsonl
      gemma-tf1-v1=$M/slm-date-cue-v1.jsonl
      gemma-tf1-v1-en=$SLM/official-redwood-0.5.0-tf1-v1-en-20261115T091615Z-8ed503b463c1/redwood-test/daterule/slm-tf1-v1-en-rules-date-cue-v1.jsonl
      gemma-tf1-v2="$V2DIR"/redwood-test/daterule/slm-tf1-v2-rules-date-cue-v1.jsonl
      qwen-tf1-v1=$O/qwen-tf1-v1-rules-date-cue-v1.jsonl qwen-tf1-v1-en=$O/qwen-tf1-v1-en-rules-date-cue-v1.jsonl qwen-tf1-v2=$O/qwen-tf1-v2-rules-date-cue-v1.jsonl)
F='customer_name document_identifier document_type document_version effective_date expiration_date organization_name product_name supersedes_reference'
printf '%-18s' run; for f in $F; do printf '%9.8s' $f; done; printf '%9s\n' makro
for n in "${RUNS[@]}"; do
  $PY $EXP/scripts/score_extraction.py ${n#*=} $GOLD --split test --value-norm product-lenient-v1 --out $O/${n%%=*}.official.json > /dev/null
  $PY -c "import json,sys;F=sys.argv[2].split();b=json.load(open(sys.argv[1]))['stages']['A']['test/value'];f=[b[x]['f1'] or 0 for x in F];print(sys.argv[3].ljust(18)+''.join(f'{v:9.3f}' for v in f)+f'{sum(f)/9:9.4f}')" $O/${n%%=*}.official.json "$F" ${n%%=*}
done
ARGS=(); for n in "${RUNS[@]}"; do ARGS+=(--run $n); done
for ref in gliner-tf1-v1-en gemma-tf1-v1-en gemma-tf1-v2; do
  $PY $EXP/scripts/bootstrap_extraction.py $GOLD --split test --value-norm product-lenient-v1 "${ARGS[@]}" --reference $ref --out $O/ci-ref-$ref.json > $O/ci-ref-$ref.txt
  echo "== Bootstrap, Referenz $ref"; cat $O/ci-ref-$ref.txt
done
echo "== OFFIZIELL FERTIG"
