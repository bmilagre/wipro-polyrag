#!/usr/bin/env bash
# Evaluation before/after the E48 graph sync (Claude, 27.11.2026). Runs from the repo checkout with
# the code in /tmp/claude-cd/src; writes only to /tmp/claude-cd/eval-20261127 and, in phase 2,
# the graph in wipro_v3 (backup: backups/wipro_v3-before-e48-20261127-1334.dump).
set -uo pipefail
cd ~/wipro-polyrag
P=$(grep ^POSTGRES_PASSWORD= .env | cut -d= -f2-)
export DATABASE_URL="postgresql://wipro:$P@localhost:55432/wipro_v3" PYTHONPATH=/tmp/claude-cd/src PYTHONUTF8=1
PY=.venv/bin/python
OUT=/tmp/claude-cd/eval-20261127
Q=/tmp/claude-cd/results/v3-dev-20261125/fragen-entwicklung.jsonl
TK="annotations/testkatalog ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/testkatalog"
RO="-c default_transaction_read_only=on"
FAST="-c enable_seqscan=off -c enable_mergejoin=off -c enable_hashjoin=off"
mkdir -p $OUT
log() { echo "$(date '+%F %T') $*" | tee -a $OUT/progress.log; }

run_variant() {   # phase variant flags...
  local dir=$OUT/$1/$2; shift 2; mkdir -p $dir
  log "start $dir"
  { ollama --version; docker exec -e PGPASSWORD=$P wipro-polyrag-db-1 psql -U wipro -d wipro_v3 -Atc \
      "SELECT version(), (SELECT string_agg(extname||' '||extversion, ', ') FROM pg_extension)"; nproc; } > $dir/environment.txt 2>&1
  local t0=$(date +%s)
  PGOPTIONS="$RO" $PY -m wipro.cli evaluate "$@" --answer $Q > $dir/retrieval.jsonl 2> $dir/evaluation.log
  echo "exit=$? duration_seconds=$(( $(date +%s) - t0 ))" > $dir/time.txt
  PGOPTIONS="$RO" $PY /tmp/claude-cd/scripts/summarize_retrieval.py $dir/retrieval.jsonl $Q --out $dir/summary >> $dir/evaluation.log 2>&1
  PGOPTIONS="$RO" $PY /tmp/claude-cd/scripts/evaluate_testkatalog.py $dir/retrieval.jsonl $TK --out $dir/testkatalog.json > /dev/null 2>> $dir/evaluation.log
  log "done $dir $(cat $dir/time.txt)"
}

# Phase 1: current graph
run_variant vorher v3 --variant v3
run_variant vorher v3-a1 --variant v3 --no-interval-filter
run_variant vorher v3-a2 --variant v3 --no-graph
run_variant vorher v1 --variant v1
run_variant vorher v2 --variant v2

log "phase 1 done"
