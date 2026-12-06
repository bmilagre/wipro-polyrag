#!/usr/bin/env bash
# Phasen nacheinander ausführen; bei einem Fehler anhalten. Bereits erledigte Aufträge werden übersprungen.
#   kette.sh test-antworten test-latenz-1 test-latenz-2 test-latenz-3 erag
H=${WIPRO_RUN:-$HOME/wipro-runs/haupt}
for p in "$@"; do
  bash $H/haupt.sh $p || { echo "$(date '+%F %T') KETTE ANGEHALTEN bei $p" | tee -a $H/progress.log; exit 1; }
done
echo "$(date '+%F %T') == KETTE FERTIG: $*" | tee -a $H/progress.log
