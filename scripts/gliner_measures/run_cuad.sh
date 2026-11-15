#!/usr/bin/env bash
# Independent check of the post-processing rules on CUAD test (span mode), GLiNER and SLM.
set -euo pipefail
EXP="$(cd "$(dirname "$0")/../.." && pwd)"
RUN="${1:?run dir}"
export PYTHONPATH="$EXP/src"
PY="$HOME/wipro-polyrag/.venv/bin/python"
C="$HOME/wipro-data/cuad/build"
G="$HOME/wipro-runs/gliner/opt-twopass-20261114T101009Z-ea6a4134c10c/cuad-test/candidates.jsonl"
S="$HOME/wipro-polyrag/runs/slm-gemma4-e4b-cuad-test/candidates.jsonl"
mkdir -p "$RUN/cuad"
for pair in "gliner:$G" "slm:$S"; do
  name="${pair%%:*}"; src="${pair#*:}"
  cp "$src" "$RUN/cuad/$name-base.jsonl"
  [[ -f "$RUN/cuad/$name-rules.jsonl" ]] || "$PY" "$EXP/scripts/postprocess_candidates.py" "$src" "$C/corpus.jsonl" \
    --rule role-context-v1 --rule supersedes-trigger-v1 --output "$RUN/cuad/$name-rules.jsonl" | tail -n 12
  for v in base rules; do
    echo "== CUAD test $name $v"
    "$PY" "$EXP/scripts/score_extraction.py" "$RUN/cuad/$name-$v.jsonl" "$C/extraktion" --value-norm strict --split test \
      --out "$RUN/cuad/$name-$v.tf1.json" | sed -n '/\[A\]/,/^$/p'
  done
done
echo "CUAD DONE"
