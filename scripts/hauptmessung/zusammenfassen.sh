#!/usr/bin/env bash
# Teile einer Phase je Variante zusammenführen und auswerten (Retrieval, Testkatalog). Nur Dateien unter ~/wipro-runs/haupt.
#   zusammenfassen.sh <phase> <fragedatei ohne .jsonl>     z. B. test-antworten test | erag erag | entwicklung entwicklung
set -euo pipefail
H=${WIPRO_RUN:-$HOME/wipro-runs/haupt}; SHA=$(cat $H/COMMIT); SRC=~/wipro-runs/src/wipro-polyrag-$SHA; DS=$(cat $H/DATASET_DIR)
cd ~/wipro-polyrag
P=$(grep ^POSTGRES_PASSWORD= .env | cut -d= -f2-)
export DATABASE_URL="postgresql://wipro:$P@localhost:55432/wipro_v3" PYTHONPATH="$SRC/src" PYTHONUTF8=1
export PGOPTIONS="-c default_transaction_read_only=on"
PY=.venv/bin/python; PHASE=$1; Q=$H/fragen/$2.jsonl; OUT=$H/$PHASE/gesamt
TK="$SRC/annotations/testkatalog $DS/testkatalog"
# V3-G mit --version-context (Phase v3g-antworten) trägt eine eigene, einheitliche Antwortkonfiguration (E53).
OWN=""; [ "$PHASE" = v3g-antworten ] && OWN=--own-config
FAILED=""
for v in v1 v2 v3 v3t v3g; do
  parts=$(ls -d $H/$PHASE/$v $H/$PHASE/$v-[0-9][0-9] 2>/dev/null | sort || true)
  [ -n "$parts" ] || continue
  for d in $parts; do [ -f $d/DONE ] || { echo "nicht fertig: $d"; exit 1; }; done
  mkdir -p $OUT/$v
  for d in $parts; do grep '"query_id"' $d/retrieval.jsonl; done > $OUT/$v/retrieval.jsonl
  # Zusammenfassungszeile wie `wipro evaluate` (Mittel über Fragen mit Relevanzlabels) für summarize_retrieval.py
  python3 - $OUT/$v/retrieval.jsonl $v >> $OUT/$v/retrieval.jsonl <<'PY2'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1], encoding='utf-8')]
ok = [r['metrics'] for r in rows if r['metrics']['relevant_documents']]
print(json.dumps({'summary': {'variant': sys.argv[2], 'questions': len(rows),
      'questions_without_relevance_labels': len(rows) - len(ok),
      **{k: sum(m[k] for m in ok) / len(ok) if ok else None for k in ('recall_at_5', 'mrr_at_5')}}}))
PY2
  n=$(grep -c query_id $OUT/$v/retrieval.jsonl); want=$(wc -l < $Q)
  [ $n = $want ] || { echo "$v: $n Zeilen, erwartet $want"; exit 1; }
  $PY $SRC/scripts/summarize_retrieval.py $OUT/$v/retrieval.jsonl $Q --out $OUT/$v/summary > $OUT/$v/summary.log 2>&1
  $PY $SRC/scripts/evaluate_testkatalog.py $OUT/$v/retrieval.jsonl $TK --out $OUT/$v/testkatalog.json > /dev/null 2>> $OUT/$v/summary.log || true
  cfg=""
  if grep -q '"answer_config_id"' $OUT/$v/retrieval.jsonl; then
    # Abweichung (exit 1) nicht abbrechen lassen: übrige Varianten trotzdem zusammenführen, Befund unten melden
    $PY $SRC/scripts/check_answer_config.py $OWN $OUT/$v/retrieval.jsonl | tee $OUT/$v/answer-config.txt \
      || { cfg=", ANTWORTKONFIGURATION ABWEICHEND (siehe $OUT/$v/answer-config.txt)"; FAILED="$FAILED $v"; }
  fi
  echo "$v: $n Fragen zusammengeführt$cfg"
done
[ -z "$FAILED" ] || { echo "FEHLER: Antwortkonfiguration abweichend bei$FAILED"; exit 1; }
