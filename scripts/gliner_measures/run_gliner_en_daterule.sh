#!/usr/bin/env bash
# GLiNER tf1-v1-en (+ dev thresholds + role/supersedes rules) with date-cue-v1, test scoring.
set -euo pipefail
EXP=$HOME/wipro-gliner-exp; PY=$HOME/wipro-polyrag/.venv/bin/python; export PYTHONPATH=$EXP/src
C=$HOME/wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl; GOLD=$EXP/gold-0.5.0/extraktion
S=$HOME/wipro-runs/gliner/measures-20261114T134444Z/split-0.5.0; O=$S/daterule
$PY $EXP/scripts/postprocess_candidates.py $S/gliner-tf1-v1-en-rules.jsonl $C --thresholds $S/field-thresholds-tf1-v1-en.json --output $O/gliner-en-none.jsonl > /dev/null
$PY $EXP/scripts/postprocess_candidates.py $O/gliner-en-none.jsonl $C --rule date-cue-v1 --output $O/gliner-en-date-cue-v1.jsonl > /dev/null
for f in gliner-en-none gliner-en-date-cue-v1; do $PY $EXP/scripts/score_extraction.py $O/$f.jsonl $GOLD --value-norm strict --split test --out $O/$f.test.tf1.json > /dev/null; done
$PY - $O <<'PY'
import json, sys
from pathlib import Path
F=('customer_name','document_identifier','document_type','document_version','effective_date','expiration_date','organization_name','product_name','supersedes_reference')
o=Path(sys.argv[1])
for st in 'AB':
    for n in ('gliner-en-none','gliner-en-date-cue-v1'):
        b=next(iter(json.loads((o/f'{n}.test.tf1.json').read_text(encoding='utf-8'))['stages'][st].values()))
        f1=[b.get(f,{}).get('f1') or 0.0 for f in F]
        print(st, f'{n:24}'+''.join(f'{v:7.3f}' for v in f1)+f'{sum(f1)/9:8.4f}')
PY
echo "GL EN DATERULE DONE"
