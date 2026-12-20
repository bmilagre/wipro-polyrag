#!/usr/bin/env bash
# Apply the shared date rule (date-cue-v1, chosen on development) to the SLM tf1-v2 run and compare.
set -euo pipefail
# Exactly one directory per glob; several or no matches would silently build wrong paths.
one_dir() { [ $# -eq 1 ] && [ -d "$1" ] || { echo "ERROR: expected exactly one directory, got: $*" >&2; exit 1; }; echo "$1"; }
EXP=$HOME/wipro-gliner-exp; PY=$HOME/wipro-polyrag/.venv/bin/python; export PYTHONPATH=$EXP/src
RUN=$(one_dir "$HOME"/wipro-runs/slm/official-redwood-0.5.0-tf1-v2-*); OUT="$RUN/redwood-test/daterule"; mkdir -p "$OUT"
C=$HOME/wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl; GOLD=$EXP/gold-0.5.0/extraktion
M=$HOME/wipro-runs/gliner/measures-20261114T134444Z/split-0.5.0/daterule
$PY $EXP/scripts/postprocess_candidates.py $RUN/redwood-test/final.jsonl $C --rule date-cue-v1 --output $OUT/slm-tf1-v2-rules-date-cue-v1.jsonl
$PY $EXP/scripts/score_extraction.py $OUT/slm-tf1-v2-rules-date-cue-v1.jsonl $GOLD --value-norm strict --split test --out $OUT/slm-tf1-v2-rules-date-cue-v1.test.tf1.json > /dev/null
$PY - $OUT $M <<'PY' | tee $OUT/SUMMARY.txt
import json, sys
from pathlib import Path
F=('customer_name','document_identifier','document_type','document_version','effective_date','expiration_date','organization_name','product_name','supersedes_reference')
out, m = map(Path, sys.argv[1:3])
rows = [('GLiNER tf1-v1 official + date-cue-v1', m/'gliner-date-cue-v1.test.tf1.json'),
        ('SLM tf1-v1 + rules + date-cue-v1', m/'slm-date-cue-v1.test.tf1.json'),
        ('SLM tf1-v2 + rules + date-cue-v1', out/'slm-tf1-v2-rules-date-cue-v1.test.tf1.json')]
for stage in 'AB':
    print(f'\nRedwood 0.5.0 test, stage {stage}')
    print(f"{'run':40}" + ''.join(f'{f[:8]:>9}' for f in F) + f"{'macro':>9}")
    for name, p in rows:
        b = next(iter(json.loads(p.read_text(encoding='utf-8'))['stages'][stage].values()))
        f1 = [b.get(f, {}).get('f1') or 0.0 for f in F]
        print(f'{name:40}' + ''.join(f'{v:9.3f}' for v in f1) + f'{sum(f1)/len(F):9.4f}')
PY
echo "SLM V2 DATERULE DONE"
