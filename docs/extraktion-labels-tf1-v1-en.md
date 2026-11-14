# TF1: Sprach-Ablation `tf1-v1-en` (Entwurf)

Stand: 14.11.2026. Ziel: messen, ob die deutschen Kernbeschreibungen aus
[`extraction-v1.json`](../src/wipro/schemas/extraction-v1.json) die Extraktion auf englischen
Texten verschlechtern, ohne die eingefrorene Methode zu verändern.

## Ausgangslage

- `tf1-v1` (deutsch) ist für GLiNER `optimized-twopass` eingefroren (Experiment 6).
- `tf1-v2` (englisch) ist der Default für SLM und GLiNER `original`, ändert aber neben der
  Sprache auch den Inhalt (Beispiele wie `Bill to:`, `L40S`, `Hosted API` aus Redwood).
- Ein Vergleich `tf1-v1` gegen `tf1-v2` vermischt daher Sprache und Inhalt.

## Entscheidung

- Neues Pack `tf1-v1-en` in `src/wipro/schemas/extraction-labels-tf1-v1-en.json`:
  wörtliche Übersetzung der neun `tf1-v1`-Kernbeschreibungen, keine neuen Beispiele oder Regeln.
- `extraction-v1.json` bleibt unverändert (Gold, Review, Annotationsrichtlinie).
- `optimized-twopass` bleibt per Default bei `tf1-v1`. `tf1-v1-en` nur explizit über
  `--labels-pack tf1-v1-en`; das Manifest markiert den Lauf mit `language_ablation: true`.
  `tf1-v2` wird für `optimized-twopass` weiter abgelehnt.
- SLM und GLiNER `original` können `tf1-v1-en` ebenfalls nutzen (gleiche CLI-Option).

## Ablauf

1. Dev-Split, `optimized-twopass`, gleiches Modell, Schwelle 0.5:
   `--labels-pack tf1-v1` gegen `--labels-pack tf1-v1-en`.
2. Optional gleiches Paar für das SLM.
3. Vergleich: F1 pro Kernfeld (Stufe A), Anteil übersetzter oder umgeformter Werte.
4. Erst danach entscheiden, ob ein englisches Pack für `optimized-twopass` eingefroren wird.

## Nicht-Ziele

- Keine Änderung an Gold, Fenstern, Schwelle, Distraktoren oder Experiment-6-Hashes.
- Keine neuen F1-Zahlen in diesem Änderungssatz.
