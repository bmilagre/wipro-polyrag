#!/usr/bin/env bash
# GLiNER measures experiment, part 2: thresholds on dev, post-processing, scoring (incl. SLM).
set -euo pipefail
EXP="$(cd "$(dirname "$0")/../.." && pwd)"
RUN="${1:?run dir}"
export PYTHONPATH="$EXP/src"
PY="$HOME/wipro-polyrag/.venv/bin/python"
R="$HOME/wipro-rag-datasets/datasets/redwood-contracts-ext/build"
SLM_TEST="$HOME/wipro-polyrag/runs/slm-gemma4-e4b-test/candidates.jsonl"
SLM_DEV="$HOME/wipro-polyrag/runs/slm-gemma4-e4b-dev/candidates.jsonl"
until [[ -f "$RUN/EXTRACT_DONE" ]]; do sleep 30; done
RULES=(--rule role-context-v1 --rule supersedes-trigger-v1)
sc () { "$PY" "$EXP/scripts/score_extraction.py" "$1" "$R/extraktion" --value-norm strict --split "$2" --out "${1%.jsonl}.tf1.json" > /dev/null; }
pp () { [[ -f "$2" ]] || "$PY" "$EXP/scripts/postprocess_candidates.py" "$1" "$R/corpus.jsonl" "${@:3}" --output "$2" > /dev/null; }
for pack in tf1-v1 tf1-v1-en; do
  dev="$RUN/development-$pack/candidates.jsonl"; test="$RUN/test-$pack/candidates.jsonl"
  echo "== sweep $pack (development)"
  "$PY" "$EXP/scripts/sweep_field_thresholds.py" "$dev" "$R/extraktion" --split development \
    --out "$RUN/development-$pack/field-thresholds.json"
  echo '{"thresholds": {"customer_name":0.5,"document_identifier":0.5,"document_type":0.5,"document_version":0.5,"effective_date":0.5,"expiration_date":0.5,"organization_name":0.5,"product_name":0.5,"supersedes_reference":0.5}}' > "$RUN/t05.json"
  for split in development test; do
    src="$RUN/$split-$pack/candidates.jsonl"
    pp "$src" "$RUN/$split-$pack/v-t05.jsonl" --thresholds "$RUN/t05.json"
    pp "$src" "$RUN/$split-$pack/v-t05-rules.jsonl" --thresholds "$RUN/t05.json" "${RULES[@]}"
    pp "$src" "$RUN/$split-$pack/v-tfield.jsonl" --thresholds "$RUN/development-$pack/field-thresholds.json"
    pp "$src" "$RUN/$split-$pack/v-tfield-rules.jsonl" --thresholds "$RUN/development-$pack/field-thresholds.json" "${RULES[@]}"
    for v in v-t05 v-t05-rules v-tfield v-tfield-rules; do sc "$RUN/$split-$pack/$v.jsonl" "$split"; done
  done
done
mkdir -p "$RUN/slm"
pp "$SLM_TEST" "$RUN/slm/test-rules.jsonl" "${RULES[@]}"; sc "$RUN/slm/test-rules.jsonl" test
cp "$SLM_TEST" "$RUN/slm/test-base.jsonl"; sc "$RUN/slm/test-base.jsonl" test
pp "$SLM_DEV" "$RUN/slm/development-rules.jsonl" "${RULES[@]}"; sc "$RUN/slm/development-rules.jsonl" development
cp "$SLM_DEV" "$RUN/slm/development-base.jsonl"; sc "$RUN/slm/development-base.jsonl" development
"$PY" "$EXP/scripts/gliner_measures/summary.py" "$RUN" | tee "$RUN/SUMMARY.txt"
