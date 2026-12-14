#!/usr/bin/env bash
# Wartet, bis die Phase entwicklung fertig ist, und startet dann die Kette. Bei einem Fehler in entwicklung: nichts starten.
H=~/wipro-runs/haupt
echo "$(date '+%F %T') Waechter gestartet (PID $$), wartet auf entwicklung" >> $H/progress.log
# Nur Fehler ab dem eigenen Start zählen; ältere FEHLER-Zeilen (frühere Läufe) blockieren die Kette nicht.
# Ein Fehler davor zeigt sich darin, dass entwicklung nicht läuft und nicht fertig ist (Prüfung unten).
START=$(wc -l < $H/progress.log)
until [ -f $H/entwicklung/PHASE_DONE ]; do
  tail -n +$START $H/progress.log | grep -q "FEHLER" && { echo "$(date '+%F %T') Waechter: Fehler in entwicklung, Kette NICHT gestartet" >> $H/progress.log; exit 1; }
  pgrep -f "haupt.sh entwicklung" > /dev/null || [ -f $H/entwicklung/PHASE_DONE ] || { echo "$(date '+%F %T') Waechter: entwicklung laeuft nicht mehr und ist nicht fertig, Kette NICHT gestartet" >> $H/progress.log; exit 1; }
  sleep 60
done
echo "$(date '+%F %T') Waechter: entwicklung fertig, starte Kette" >> $H/progress.log
exec bash $H/kette.sh test-antworten test-latenz-1 test-latenz-2 test-latenz-3 erag
