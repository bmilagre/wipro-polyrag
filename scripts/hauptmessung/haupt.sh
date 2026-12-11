#!/usr/bin/env bash
# Hauptmessung (02.12.2026): eine Phase ausführen. Jeder Auftrag schreibt in einen eigenen Ordner
# und gilt erst mit DONE als erledigt; ein abgebrochener Auftrag wird beim nächsten Start neu gerechnet.
#   haupt.sh probe | entwicklung | test-antworten | test-latenz-1 | test-latenz-2 | test-latenz-3 | erag
#   WIPRO_RUN=~/wipro-runs/ablation-v3t haupt.sh v3t-entwicklung | v3t-test | v3t-erag   (Ablation V3-T, E52)
#   WIPRO_RUN=~/wipro-runs/ablation-v3t haupt.sh v3t-antworten   (Antworten zu V3-T auf den Testfragen, E58)
#   WIPRO_RUN=~/wipro-runs/ablation-v3g haupt.sh v3g-entwicklung | v3g-test | v3g-erag | v3g-antworten-ohne | v3g-antworten
#     (Ablation V3-G, E53: v3g-* = V3-T + --fill-graph-only; Antworten: ohne / mit --version-context)
# Optional: NO_NEW_JOB_AFTER=HH:MM (keinen neuen Auftrag mehr nach dieser Uhrzeit beginnen).
# Optional: EVAL_EXTRA="--slm-timeout 1800" (technische Zusatzoptionen für `wipro evaluate`, landen in command.txt).
set -uo pipefail
H=${WIPRO_RUN:-$HOME/wipro-runs/haupt}; SHA=$(cat $H/COMMIT); SRC=~/wipro-runs/src/wipro-polyrag-$SHA; F=$H/fragen
cd ~/wipro-polyrag                      # wipro.toml, .env, Tokenizer; Code aus $SRC
P=$(grep ^POSTGRES_PASSWORD= .env | cut -d= -f2-)
export DATABASE_URL="postgresql://wipro:$P@localhost:55432/wipro_v3" PYTHONPATH="$SRC/src" PYTHONUTF8=1
export PGOPTIONS="-c default_transaction_read_only=on"
PY=.venv/bin/python
PHASE=${1:?Phase fehlt}; OUT=$H/$PHASE; mkdir -p $OUT
log() { echo "$(date '+%F %T') $*" | tee -a $H/progress.log; }

environment() {
  { echo "commit $SHA"; ollama --version; nproc; uptime
    docker exec -e PGPASSWORD=$P wipro-polyrag-db-1 psql -U wipro -d wipro_v3 -Atc \
      "SELECT version(), (SELECT string_agg(extname||' '||extversion, ', ') FROM pg_extension)"
    docker exec -e PGPASSWORD=$P wipro-polyrag-db-1 psql -U wipro -d wipro_v3 -Atc \
      "SELECT (SELECT count(*) FROM documents), (SELECT count(*) FROM chunks)"
    docker exec -e PGPASSWORD=$P wipro-polyrag-db-1 psql -U wipro -d wipro_v3 -Atc \
      "LOAD 'age'; SET search_path = ag_catalog, public; SELECT * FROM cypher('wipro_knowledge', \$\$ MATCH ()-[e]->() RETURN count(e) \$\$) AS (kanten agtype);"
  } > $1 2>&1
}

late() {
  [ -n "${NO_NEW_JOB_AFTER:-}" ] || return 1
  [ "$(date +%H:%M)" \> "$NO_NEW_JOB_AFTER" ] && [ "$(date +%H:%M)" \< "12:00" ]
}

job() {   # name variant questions answer(0|1)
  local dir=$OUT/$1 variant=$2 q=$F/$3.jsonl answer=$4
  [ -f $dir/DONE ] && { log "skip $PHASE/$1 (erledigt)"; return 0; }
  late && { log "stop vor $PHASE/$1 (Zeitfenster)"; exit 3; }
  rm -rf $dir; mkdir -p $dir; environment $dir/environment.txt
  local flags="--variant $variant ${EVAL_EXTRA:-}"; [ $answer = 1 ] && flags="$flags --answer"
  echo "$PY -m wipro.cli evaluate $flags $q" > $dir/command.txt
  log "start $PHASE/$1 ($variant, $(wc -l < $q) Fragen, Antwort $answer)"
  local t0=$(date +%s)
  $PY -m wipro.cli evaluate $flags $q > $dir/retrieval.jsonl 2> $dir/evaluation.log
  local rc=$?
  echo "exit=$rc duration_seconds=$(( $(date +%s) - t0 ))" > $dir/time.txt
  if [ $rc != 0 ]; then log "FEHLER $PHASE/$1 exit=$rc"; tail -5 $dir/evaluation.log | tee -a $H/progress.log; exit 1; fi
  if [ $answer = 1 ]; then
    local own=""; case "${EVAL_EXTRA:-}" in *--version-context*) own=--own-config;; esac
    $PY $SRC/scripts/check_answer_config.py $own $dir/retrieval.jsonl > $dir/answer-config.txt 2>&1 \
      || { log "FEHLER $PHASE/$1 Antwortkonfiguration"; cat $dir/answer-config.txt | tee -a $H/progress.log; exit 2; }
  fi
  touch $dir/DONE
  log "done $PHASE/$1 $(cat $dir/time.txt)"
}

warm() {  # answer(0|1): fünf Entwicklungsfragen je Variante, zählen nicht zur Messung
  for v in v1 v2 v3; do job aufwaermen-$v $v aufwaermen $1; done
}

$PY $SRC/scripts/check_answer_config.py --ollama http://localhost:11434 > $OUT/ollama-check.txt 2>&1 \
  || { log "FEHLER Modell-Digest"; cat $OUT/ollama-check.txt; exit 2; }
log "== Phase $PHASE (Commit $SHA)"
case $PHASE in
  probe)
    for v in v1 v2 v3; do job $v-probe $v aufwaermen 1; done               # Technik, fünf Fragen mit Antworten
    job v3-ohne-stichtag v3 rauchtest-ohne-stichtag 1 ;;
  entwicklung)
    warm 0
    job v1 v1 entwicklung 0; job v2 v2 entwicklung 0; job v3 v3 entwicklung 1 ;;
  test-antworten)
    warm 1
    for i in 01 02 03 04; do for v in v1 v2 v3; do job $v-$i $v test-$i 1; done; done ;;
  test-latenz-1) warm 0; for v in v1 v2 v3; do job $v $v test 0; done ;;
  test-latenz-2) warm 0; for v in v2 v3 v1; do job $v $v test 0; done ;;
  test-latenz-3) warm 0; for v in v3 v1 v2; do job $v $v test 0; done ;;
  erag)
    warm 1
    for i in 01 02 03 04 05; do for v in v1 v2 v3; do job $v-$i $v erag-$i 1; done; done ;;
  # Ablation V3-T (E52) bzw. Antworten dazu (E58); läuft im eigenen Ordner (WIPRO_RUN, siehe ablation-einrichten.sh)
  v3t-entwicklung|v3t-test|v3t-erag|v3t-antworten)
    [ "$H" != ~/wipro-runs/haupt ] || { log "FEHLER V3-T gehört nicht in den Ordner der Hauptmessung"; exit 1; }
    EVAL_EXTRA="${EVAL_EXTRA:-} --type-family"
    case $PHASE in v3t-antworten) warm_v3t=1 ;; *) warm_v3t=0 ;; esac
    job aufwaermen-v3t v3 aufwaermen $warm_v3t
    case $PHASE in
      v3t-entwicklung) job v3t v3 entwicklung 0 ;;
      v3t-test) job v3t v3 test 0 ;;
      v3t-erag) for i in 01 02 03 04 05; do job v3t-$i v3 erag-$i 0; done ;;
      v3t-antworten) for i in 01 02 03 04; do job v3t-$i v3 test-$i 1; done ;;   # E58, Antwortkonfiguration E50
    esac ;;
  # Ablation V3-G (E53): V3-T plus Auffüllen nur aus dem Graphen; eigener Ordner (ablation-einrichten.sh <sha> <tar> v3g)
  v3g-entwicklung|v3g-test|v3g-erag|v3g-antworten-ohne|v3g-antworten)
    [ "$H" != ~/wipro-runs/haupt ] || { log "FEHLER V3-G gehört nicht in den Ordner der Hauptmessung"; exit 1; }
    EVAL_EXTRA="${EVAL_EXTRA:-} --type-family --fill-graph-only"
    case $PHASE in
      v3g-antworten) EVAL_EXTRA="$EVAL_EXTRA --version-context" ;;
    esac
    case $PHASE in
      v3g-antworten*) warm_v3g=1 ;; *) warm_v3g=0 ;;
    esac
    job aufwaermen-v3g v3 aufwaermen $warm_v3g
    case $PHASE in
      v3g-entwicklung) job v3g v3 entwicklung 0 ;;
      v3g-test) job v3g v3 test 0 ;;
      v3g-erag) for i in 01 02 03 04 05; do job v3g-$i v3 erag-$i 0; done ;;
      v3g-antworten-ohne|v3g-antworten) for i in 01 02 03 04; do job v3g-$i v3 test-$i 1; done ;;
    esac ;;
  *) echo "unbekannte Phase $PHASE"; exit 1 ;;
esac
log "== Phase $PHASE fertig"
touch $OUT/PHASE_DONE
