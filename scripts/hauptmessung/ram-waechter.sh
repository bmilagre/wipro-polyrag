#!/usr/bin/env bash
# Entlädt das Antwortmodell, bevor der Prompt-Cache von llama-server den Arbeitsspeicher füllt (04.12.2026).
# Der Prozess wächst um rund 110 MB je Frage; ab etwa 50–60 Fragen ist der Speicher samt Swap voll,
# danach laufen Aufrufe in den Timeout. keep_alive 0 entlädt erst, wenn die laufende Anfrage fertig ist;
# die nächste Anfrage lädt das Modell neu. Modell, Digest und Antwortkonfiguration (E50) bleiben gleich.
# Läuft, solange kette.sh läuft.   ram-waechter.sh [Grenze_MB, Standard 10500]
H=${WIPRO_RUN:-$HOME/wipro-runs/haupt}; LIMIT=${1:-10500}
MODEL=gemma4:e4b; BLOB=sha256-370c2879f176   # Gewichte von gemma4:e4b
log() { echo "$(date '+%F %T') RAM-Waechter: $*" >> $H/progress.log; }
log "gestartet (PID $$, Grenze $LIMIT MB)"
while pgrep -f "kette.sh" > /dev/null; do
  P=$(pgrep -f "^/usr/local/lib/ollama/llama-server --model .*$BLOB" | head -1)
  if [ -n "$P" ]; then
    rss=$(( $(ps -o rss= -p $P 2>/dev/null || echo 0) / 1024 ))
    if [ $rss -gt $LIMIT ]; then
      log "llama-server $P bei $rss MB, entlade $MODEL"
      curl -s -m 30 http://localhost:11434/api/generate -d "{\"model\":\"$MODEL\",\"keep_alive\":0}" > /dev/null
      sleep 120
      continue
    fi
  fi
  sleep 30
done
log "beendet (kette.sh läuft nicht mehr)"
