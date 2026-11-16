#!/usr/bin/env bash
# GLiNER measures experiment, part 1: extraction (Redwood dev + test), threshold 0.3.
set -euo pipefail
EXP="$(cd "$(dirname "$0")/../.." && pwd)"
RUN="${1:?run dir}"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONPATH="$EXP/src"
PY="$HOME/wipro-polyrag/.venv/bin/python"
CK="$HOME/wipro-data/gliner/cf5593a5d45e3bbf204b9df621b13b1c0cf25ee3"
L="$HOME/wipro-data/cuad/document_type_labels.txt"
R="$HOME/wipro-rag-datasets/datasets/redwood-contracts-ext/build"
mkdir -p "$RUN"
for pack in tf1-v1 tf1-v1-en; do
  for split in development test; do
    out="$RUN/$split-$pack/candidates.jsonl"
    [[ -f "$out" ]] && { echo "skip $out"; continue; }
    echo "==== $split $pack $(date -u +%H:%M:%S) ===="
    "$PY" "$EXP/scripts/extract_documents.py" "$R/corpus.jsonl" \
      --checkpoint "$CK" --model-id fastino/gliner2.5-multi-v1 --labels "$L" \
      --gold "$R/extraktion" --split "$split" --strategy optimized-twopass \
      --labels-pack "$pack" --threshold 0.3 --threads 8 --output "$out"
  done
done
echo "EXTRACT DONE $(date -u +%H:%M:%S)" | tee "$RUN/EXTRACT_DONE"
