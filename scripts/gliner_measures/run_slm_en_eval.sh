#!/usr/bin/env bash
# After the SLM tf1-v1-en run: date-cue-v1 on its final.jsonl (rules already applied), score, CIs.
set -euo pipefail
EXP=$HOME/wipro-gliner-exp; PY=$HOME/wipro-polyrag/.venv/bin/python; export PYTHONPATH=$EXP/src
N=$(cat $EXP/SLM_RUN_EN); C=$HOME/wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl
GOLD=$EXP/gold-0.5.0/extraktion; O=$N/redwood-test/daterule; mkdir -p $O
echo "waiting for $N"; until grep -q '"done"' $N/status.json 2>/dev/null; do sleep 30; done
$PY $EXP/scripts/postprocess_candidates.py $N/redwood-test/final.jsonl $C --rule date-cue-v1 --output $O/slm-tf1-v1-en-rules-date-cue-v1.jsonl > /dev/null
cat $N/SUMMARY.txt
F=$O/slm-tf1-v1-en-rules-date-cue-v1.jsonl
D=$HOME/wipro-runs/gliner/measures-20261114T134444Z/split-0.5.0/daterule
CI=$HOME/wipro-runs/gliner/measures-20261114T134444Z/split-0.5.0/ci
echo "== same descriptions (tf1-v1-en) for both, date-cue-v1, reference GLiNER tf1-v1-en"
$PY $EXP/scripts/bootstrap_extraction.py $GOLD --value-norm strict --run gliner-tf1-v1-en=$D/gliner-en-date-cue-v1.jsonl \
  --run slm-tf1-v1-en=$F --run slm-tf1-v1=$D/slm-date-cue-v1.jsonl --out $CI/ci-same-descriptions.json
$PY $EXP/scripts/score_extraction.py $F $GOLD --value-norm strict --split test --out $O/slm-tf1-v1-en-rules-date-cue-v1.test.tf1.json > /dev/null
$PY - $O/slm-tf1-v1-en-rules-date-cue-v1.test.tf1.json $D/gliner-en-date-cue-v1.test.tf1.json <<'PY'
import json, sys
F=('customer_name','document_identifier','document_type','document_version','effective_date','expiration_date','organization_name','product_name','supersedes_reference')
for name, p in zip(('SLM tf1-v1-en + rules + date', 'GLiNER tf1-v1-en + date'), sys.argv[1:]):
    for st in 'AB':
        b = json.load(open(p))['stages'][st]['test/value']
        f1 = [b.get(f, {}).get('f1') or 0.0 for f in F]
        print(st, f'{name:32}' + ''.join(f'{v:7.3f}' for v in f1) + f'{sum(f1)/9:8.4f}')
PY
SLM_EN=$F bash $EXP/scripts/gliner_measures/run_ci.sh > $CI/../ci-with-en.log 2>&1
grep -A12 "with date-cue-v1 (all" $CI/../ci-with-en.log; grep "slm-tf1-v1-en " $CI/../ci-with-en.log
echo "SLM EN EVAL DONE"
