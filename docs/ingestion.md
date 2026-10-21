# Ingestion und Informationsextraktion

## 1. Korpus und Provenienz

Datensatzname, Release/Revision, Subset, Quelldatei-Hashes und Importcodeversion vor dem Import festhalten. Eine Datenbankinstanz enthält im vorliegenden Schema einen eingefrorenen Korpus- und Konfigurationsstand.

`doc_id` ist die ursprüngliche Benchmark-ID. Sie wird nicht durch eine extrahierte Vertragsnummer ersetzt. `logical_doc_id` wird beim Erstimport identisch gesetzt. Nur dokumentierte Versionsbeziehungen erlauben eine spätere Gruppierung; Evaluation und Quellenangaben verwenden weiterhin `doc_id`.

Bei identischer ID und identischem Text ist ein Wiederholungsimport idempotent zu behandeln. Bei gleicher ID und anderem Text bricht der Import ab. Ein veränderter Korpus wird in einem neuen Experimentbestand abgelegt. Bei mehreren Datensätzen mit kollidierenden IDs ist eine Schemaerweiterung mit separatem Dataset-Schlüssel nötig.

## 2. Unveränderter Originaltext

`documents.original_text` enthält exakt den vom Benchmark gelieferten Text: keine Normalisierung von Unicode, Leerzeichen oder Zeilenumbrüchen; kein Entfernen von Kopfzeilen; kein Anfügen von Titel, IDs oder extrahierten Attributen.

Falls Rohdateien zuerst OCR/Text-Extraktion benötigen, sind Rohdatei und Hash separat zu erhalten. Der extrahierte Text wird einmal als feste Ausgangsrepräsentation definiert; Extraktor und Version werden dokumentiert. „Unverändert“ bezieht sich dann auf diese gespeicherte Repräsentation und bedeutet nicht, dass PDF-Bytes ein Textstring sind.

SHA-256 wird über UTF-8 des gespeicherten Originaltexts berechnet. Der Import prüft den Hash selbst; das SQL-Schema prüft nur sein Format. PostgreSQL-Text kann unter anderem kein NUL-Zeichen speichern. Solche Fälle werden mit Fehlerbericht zurückgewiesen, nicht still verändert.

Abgeleitete Informationen gehören nach `source_metadata`, `attributes` oder `extraction_candidates`. Originale Rohdateien bleiben ausserhalb dieses Schemas erhalten.

## 3. Deterministisches Chunking

1. Gesamten Originaltext mit `cl100k_base` tokenisieren; Version und Behandlung von Zeichenfolgen, die Spezialtokens ähneln, festhalten. Quelltext soll als gewöhnlicher Text behandelt werden.
2. Fenster auf Dokumenttokenpositionen `[0,500)`, `[400,900)`, usw. bilden. Sobald das Fenster das Dokumentende erreicht, stoppen; kein zusätzliches vollständig enthaltenes Restfenster erzeugen.
3. Tokenbytepositionen auf UTF-8- und Unicode-Codepoint-Grenzen abbilden. Ein Tokenfenster kann mitten in einem Mehrbytezeichen beginnen oder enden. Solche Grenzen nicht mit Ersatzzeichen dekodieren.
4. Implementierungsvorschlag: Grenze deterministisch nach innen auf die nächste gültige Zeichengrenze verschieben. Dadurch können tatsächliche Grösse und Überlappung leicht abweichen; Abweichungen speichern und prüfen, dass keine Textlücke entsteht. Bei einer Lücke den Import stoppen.
5. Chunktext ausschliesslich als Slice des Originaltexts gewinnen. `char_start` ist inklusiv, `char_end` exklusiv, beide zählen Unicode-Codepoints, keine Bytes oder UTF-16-Codeunits.
6. Den resultierenden Chunk separat mit `cl100k_base` nachzählen. Wenn er über 500 Tokens liegt, den Lauf stoppen und die Regel vor dem Vergleich versioniert korrigieren.

`token_start`/`token_end` bezeichnen das nominelle Fenster in der Gesamttokenisierung. `chunk_token_count` misst den tatsächlichen Chunk bei erneuter Tokenisierung. Die Differenz ist bei angepassten Grenzen zulässig. `chunk_index` beginnt bei 0.

Vorgeschlagene stabile `chunk_id`: SHA-256 einer kanonisch serialisierten Liste aus `doc_id`, Originaltext-Hash, Chunking-Konfigurationskennung, Chunk-Index und Zeichenpositionen. Keine mehrdeutige Stringverkettung verwenden. Das SQL-Schema prüft Eindeutigkeit, aber erzeugt diese ID nicht.

## 4. Embedding und Tokenizer-Limitprüfung

`cl100k_base` dient dem Chunking. Er ist nicht automatisch der Tokenizer von embeddinggemma.

Vor dem Vollimport einen Probelauf durchführen, danach **jede** vollständige Dokument- und Queryeingabe validieren:

- Tatsächliche Modellrevision, Runtime, Quantisierung, Tokenizer und Eingabelimit feststellen.
- Dokument-/Queryformatierung der gewählten Laufzeit prüfen. Präfixe nicht doppelt hinzufügen, falls sie bereits von der Laufzeit gesetzt werden.
- Titel, Präfixe und Spezialtokens bei der Tokenzählung berücksichtigen.
- Stille Trunkierung deaktivieren. Bei Ollama `/api/embed` unterstützt `truncate: false` das Zurückweisen zu langer Eingaben; dies ersetzt die Modelltokenizerprüfung nicht.
- Überlänge als Fehler behandeln. Chunkgrösse nicht pro Variante nachträglich ändern. Falls nötig eine neue gemeinsame Chunking-Konfiguration erstellen und alle Vergleichsbestände neu berechnen.
- Vektorlänge für Queries und Dokumente messen, auf Gleichheit prüfen und als bestätigte Dimension festschreiben.
- Nur endliche, nichtleere Vektoren mit Norm grösser als null akzeptieren.

Die V1-Implementierung bereitet bis zu 64 Dokumente gemeinsam vor. Bereits
vollständig gespeicherte Dokumente werden vor dem Embedding anhand von Originaltext,
Metadaten und Chunk-IDs geprüft und ausgelassen. Die Chunks der neuen Dokumente
werden in stabiler Reihenfolge zu Anfragen mit bis zu 32 Eingaben zusammengeführt.
`ingest --batch-size` begrenzt die Eingaben pro Anfrage,
`--document-batch-size` die Dokumente pro vorbereiteter Gruppe. Vor der ersten
Anfrage werden sämtliche neuen Eingaben dieser Gruppe auf das Modelllimit geprüft.
`truncate: false` bleibt für jeden Batch gesetzt. Ollamas `prompt_eval_count`
wird mit der Summe der lokal gezählten Tokens des jeweiligen Batches abgeglichen.
Die pro Chunk gespeicherte `model_token_count` ist weiterhin die lokale
Tokenzählung der vollständigen Eingabe. Einzelergebnisse werden in Eingabereihenfolge
zugeordnet und auf Anzahl, Dimension und Werte geprüft. Bei einem Fehler in
einem späteren Batch wird das Dokument nicht teilweise gespeichert.

Offizielle technische Referenzen, gelesen am 20. Oktober 2026: [EmbeddingGemma-Modellkarte](https://ai.google.dev/gemma/docs/embeddinggemma/model_card), [Ollama Embed API](https://docs.ollama.com/api/embed). Die lokal effektive Dimension bleibt trotz Modellkarte prüfpflichtig.

`model_token_count` speichert die geprüfte vollständige Dokumenteingabe. `embedding_model` enthält Modell plus Revision/Digest, `embedding_config_id` referenziert die vollständige Laufkonfiguration. `embedding_input_sha256` identifiziert die tatsächlich eingebettete Eingabe einschliesslich Zusätzen. Diese Konfiguration gehört in den Experimentnachweis, auch wenn das Paket noch keine Manifestdatei implementiert.

## 5. Dokumentattribute und GLiNER-Kandidaten

Titel aus dem Benchmark direkt übernehmen. Zunächst Kandidaten für Eigenkennung, Version, Gültigkeitsbeginn/-ende und Vorgängerverweise extrahieren. Das konkrete GLiNER-/GLiNER2-Modell ist noch auszuwählen.

Beispielstruktur eines Kandidaten (Werte sind illustrativ):

```json
{
  "field": "document_version",
  "value": "2.0",
  "evidence_text": "Version 2.0",
  "char_start": 120,
  "char_end": 131,
  "score": 0.91,
  "extractor": "GLiNER-Modell und Revision eintragen",
  "status": "candidate",
  "review": null
}
```

Scores sind Modellwerte, keine kalibrierten Wahrheitswahrscheinlichkeiten. Evidenztext und Offsets müssen gegen den Originaltext geprüft werden. Bei Extraktion aus Chunks lokale Offsets in Dokumentoffsets umrechnen und überlappungsbedingte Dubletten zusammenführen, ohne Evidenz zu verlieren.

Zulässige Statusvorschläge: `candidate`, `confirmed`, `rejected`, `conflict`. Bestätigung benötigt Regel oder prüfende Person, Zeitpunkt und Begründung. Nur bestätigte Werte gelangen in die wirksamen Dokumentfelder. Änderungen und alte Kandidaten werden nachvollziehbar erhalten.

Ein Datum kann Unterschrifts-, Publikations-, Ereignis- oder Gültigkeitsdatum sein. Die Bedeutung muss aus dem Kontext folgen. Ebenso ist ein Verweis auf eine ältere Kennung zunächst nur ein Kandidat für eine Vorgängerbeziehung.

## 6. Gültigkeit und Gruppierung

Normalisierte Intervalle verwenden vorgeschlagen `[valid_from, valid_to)`. Originale Datumsstrings, Präzision, Bedeutung und Normalisierung bleiben in den Attributen nachvollziehbar. `confirmed` mit fehlender Grenze bedeutet nur dann ein offenes Intervall, wenn genau dies geprüft wurde. `unknown` oder `conflict` darf keinen harten Ausschluss auslösen.

Bei bestätigtem Zustand lautet die fachliche Prüfung für ein Referenzdatum `t`:

```text
(valid_from fehlt oder valid_from <= t)
und (valid_to fehlt oder t < valid_to)
```

Gültigkeit ist nicht mit Importzeit oder „höchste Versionsnummer“ gleichzusetzen. Mehrere gleichzeitig gültige Versionen und widersprüchliche Nachfolgeverweise sind gesonderte Prüffälle.

Eine Zusammenführung über `logical_doc_id` erfordert identische fachliche Dokumentfamilie und belegte Versionsbeziehung. Keine automatische Gruppierung allein wegen ähnlichem Titel. Änderung mit alter/neuer Gruppe und Evidenz in `attributes` protokollieren. Der spätere KG übernimmt nur bestätigte Beziehungen mit Quellenreferenz.

## 7. Transaktion und Abnahme

Alle neuen Embeddings einer vorbereiteten Dokumentgruppe zunächst berechnen und
validieren. Während dieser Modellaufrufe wird keine Schreibtransaktion offengehalten.
Anschliessend jedes Dokument und seine Chunks in einer eigenen Transaktion
speichern. Dabei Konfiguration und eventuelle zwischenzeitliche Importe unter der
Importsperre erneut prüfen. Die Chunkzeilen eines Dokuments werden gemeinsam an
PostgreSQL übergeben. Ein Status für ein neues Dokument wird erst nach dem Commit
zurückgegeben. Schlägt die Embedding-Gruppe fehl, bleibt sie ungespeichert; schlägt
eine Schreibtransaktion fehl, wird nur das betroffene Dokument zurückgerollt.
Bereits erfolgreich gespeicherte Dokumente bleiben für die Wiederaufnahme erhalten.
Einen Bestand erst zur Evaluation freigeben, wenn alle erwarteten Dokumente
importiert oder Ausschlüsse ausdrücklich erfasst sind. V1 verlangt derzeit
einen vollständig erfolgreichen Import ohne stille Ausschlüsse.

Prüfungen: eindeutige IDs, stabile Hashes, lückenlose Chunkabdeckung, exakte Textslices, Tokenlimits, konsistente Dimension/Modellkonfiguration, keine Nullvektoren, FK-Konsistenz, reproduzierbarer Wiederholungsimport. Mindestens Umlaute, Emoji, kombinierende Zeichen, leere Texte, kurze Texte und Fenstergrenzen testen. Leere Dokumente bleiben mit null Chunks und dokumentiertem Status erhalten.
