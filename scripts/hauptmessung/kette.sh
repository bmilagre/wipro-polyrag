#!/usr/bin/env bash
# Phasen nacheinander ausführen; bei einem Fehler anhalten. Bereits erledigte Aufträge werden übersprungen.
#   kette.sh test-antworten test-latenz-1 test-latenz-2 test-latenz-3 erag
H=${WIPRO_RUN:-$HOME/wipro-runs/haupt}
# NO_NEW_JOB_AFTER (siehe haupt.sh): Frist einmal beim Start der Kette festlegen, sonst rechnete jede Phase neu.
if [ -n "${NO_NEW_JOB_AFTER:-}" ] && [ -z "${NO_NEW_JOB_DEADLINE:-}" ]; then
  case $NO_NEW_JOB_AFTER in
    *-*) d=$(date -d "$NO_NEW_JOB_AFTER" +%s) ;;
    *) d=$(date -d "today $NO_NEW_JOB_AFTER" +%s) && { [ $d -gt $(date +%s) ] || d=$(date -d "tomorrow $NO_NEW_JOB_AFTER" +%s); } ;;
  esac || { echo "FEHLER: NO_NEW_JOB_AFTER=$NO_NEW_JOB_AFTER ungültig"; exit 1; }
  export NO_NEW_JOB_DEADLINE=$d
  echo "$(date '+%F %T') Kette: keine neuen Aufträge nach $(date -d @$d '+%F %T')" | tee -a $H/progress.log
fi
for p in "$@"; do
  bash $H/haupt.sh $p || { echo "$(date '+%F %T') KETTE ANGEHALTEN bei $p" | tee -a $H/progress.log; exit 1; }
done
echo "$(date '+%F %T') == KETTE FERTIG: $*" | tee -a $H/progress.log
