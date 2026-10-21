# Abweichende Tokenzahlen beim Import

Beim Import kann die lokal berechnete Tokenzahl von Ollamas `prompt_eval_count`
abweichen. Eine solche Meldung beweist noch keine Überschreitung des Kontextlimits.
Die konkrete Ursache des gemeldeten Fehlers unter Ollama 0.40.7 wurde auf dem
Windows-Rechner noch nicht reproduziert. Insbesondere ist damit kein Fehler in
Ollama 0.40.7 nachgewiesen.

## Behandlung während des Imports

1. Jeder formatierte Input wird vor dem ersten Embedding-Aufruf lokal geprüft.
   Das umfasst den Modellpräfix und die konfigurierten Special Tokens. Die
   500/100-Chunks werden weiterhin mit `cl100k_base` gebildet; die zusätzliche
   Modell-Limitprüfung verwendet den konfigurierten Modell-Tokenizer.
2. Jeder Aufruf verwendet `truncate: false`. Ollama soll einen zu langen Input
   ablehnen, statt ihn zu kürzen.
3. Bei einem Batch prüfen wir die gemeldete Gesamttokenzahl. Wenn sie abweicht,
   werden ausschliesslich die Inputs dieses Batches einzeln erneut eingebettet.
   Die Vektoren der abweichenden Batch-Antwort werden verworfen.
4. Bei diesen Einzelaufrufen muss Ollama eine positive ganzzahlige Tokenzahl
   innerhalb des konfigurierten Limits melden. Lokal- und Laufzeitprüfung müssen
   beide das Limit einhalten. Für diese Inputs speichern wir Ollamas einzeln
   gemessene Tokenzahl in `chunks.model_token_count`; die lokale Zahl darf davon
   abweichen. Das ist eine bewusste Lockerung der früheren Forderung nach exakt
   gleichen Tokenzahlen, keine Abschaltung der Limitprüfung.
5. Fehlende/ungültige Zähler, Vektoranzahl, Dimension, nicht endliche Werte,
   Nullvektoren, Modell-Digest und HTTP-Fehler werden weiterhin geprüft.
   Einzelaufrufe, die diese Prüfungen nicht bestehen, brechen die Dokumentgruppe ab.

Die normalen Einzelaufrufe für Preflight und Suche bleiben streng: Dort müssen
lokale und gemeldete Tokenzahl übereinstimmen. Ein grundsätzlich falsch
konfigurierter Tokenizer soll weiterhin früh auffallen. Modell, Tokenizer-Datei,
Präfixe, Chunks und Originaltext werden durch den Wiederholungsversuch nicht
verändert. Bei passenden Batch-Summen bleibt die pro Input gespeicherte Zahl
lokal berechnet; die API liefert für Batches nur eine Summe, keine Einzelzahlen.

## Diagnose

Die Meldung enthält lokale Summe, Ollama-Summe, Input-Anzahl und den SHA-256 des
ersten formatierten Inputs, jedoch keinen Dokumenttext. Bei aktiviertem
Fortschrittsbalken erscheinen die Angaben als Status. Ohne Fortschrittscallback
schreibt der Client eine Warnung. Der erfolgreiche Import liefert zusätzlich
`embedding_token_diagnostics` im abschliessenden JSON:

- `fallback_batches`: Anzahl einzeln nachgeprüfter Batches.
- `fallback_inputs`: Anzahl erfolgreich nachgeprüfter Inputs.
- `single_count_differences`: Anzahl dieser Inputs mit weiterhin abweichender Tokenzahl.
- `last_mismatch`: Summen und Input-Hash des letzten betroffenen Batches, nach
  erfolgreicher Nachprüfung ergänzt um die Summe der einzeln gemessenen Zahlen.

Sind die Einzelzahlen gleich, aber die Batch-Summe abweichend, deutet das auf
einen Unterschied im Batch-Verhalten hin. Weichen auch Einzelzahlen ab, muss die
Tokenizer-/Laufzeit-Kompatibilität genauer untersucht werden. Diese Beobachtungen
sind Hinweise, kein Nachweis einer bestimmten Ursache. Wiederholungsaufrufe werden
in `ingestion_stats.embedding_requests` mitgezählt und können den Import bremsen.
Die Zähler gelten jeweils für den aktuellen Prozess.

## Nach einem Abbruch fortsetzen

Nach Übernahme der Änderung denselben Import erneut starten, beispielsweise:

```sh
uv run wipro ingest data/enterpriserag-full/corpus.jsonl --batch-size 32 --document-batch-size 32
```

Bereits vollständig gespeicherte Dokumente werden geprüft und übersprungen.
Die aktuelle Dokumentgruppe wird erst nach erfolgreichem Embedding geschrieben;
ein Embedding-Fehler schreibt diese Gruppe daher nicht teilweise. Die Datenbank
muss für diesen Fehler nicht geleert werden. Korpus und Modellkonfiguration
müssen weiterhin zu ihrem gespeicherten Manifest passen. Ollama nicht mitten in
diesem Import wechseln: Die Laufzeitversion ist Teil der Konfiguration.

Die angezeigte Rate beim Überspringen vorhandener Dokumente misst keine neue
Embedding-Leistung.

## Validierung und Quellen

HTTP-Tests simulieren abweichende Summen und Einzelzahlen sowie ungültige Zähler,
Kontextüberschreitungen, Vektoren, Modellwechsel und HTTP-Fehler. PostgreSQL-Tests
prüfen gespeicherte Vektoren, Input-Hashes, Einzel-Tokenzahlen und die tatsächliche
Request-Anzahl. Ein Test gegen die konkrete Windows-/GPU-/Ollama-Installation
steht aus.

- [Ollama Embed API](https://docs.ollama.com/api/embed): Batch-Inputs,
  `prompt_eval_count` und Verhalten von `truncate: false`.
- [Ollama 0.40.7 Serverimplementierung](https://github.com/ollama/ollama/blob/v0.40.7/server/routes.go):
  `EmbedHandler` aggregiert die Tokenzahlen der Inputs.
