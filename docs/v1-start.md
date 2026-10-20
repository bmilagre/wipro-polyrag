# V1 starten

## Implementierter Umfang

V1 enthält einen ausführbaren Import- und Retrievalkern:

- JSONL-Import mit ursprünglicher `doc_id` und unverändertem Text.
- Reproduzierbare 500/100-Tokenfenster mit `cl100k_base`, Unicode-sicheren
  Originaltextspannen und stabilen Chunk-IDs.
- Lokaler Ollama-Client für embeddinggemma mit festgeschriebenem Modell-Digest,
  Tokenizer-Limitprüfung, `truncate: false` und Dimensionsmessung.
- PostgreSQL 18 + pgvector, transaktionaler Import und exakte Cosine-top-k-5-Suche.
- Bindung des Bestands an Konfiguration und Korpus-Hash. Ein fehlgeschlagener
  Import kann fortgesetzt werden; bis zum erfolgreichen Abschluss ist die Suche gesperrt.
- Retrievalauswertung für Recall@5 und MRR@5 mit dokumentbasierten Relevanzlabels.

Antwortgenerierung, Antwortbewertung und eine Weboberfläche sind noch nicht
implementiert. Das lokale Antwortmodell und sein Kontextbudget sind noch offen.
Die erste V1-Stufe liefert Quellen und Textausschnitte als überprüfbare Grundlage.
V2/BM25 und V3/KG sind nicht Teil dieses Implementierungsstands.

## 1. Python und Datenbank

Im Projektordner, mit Python >= 3.11 und `uv`:

```sh
uv sync --frozen --extra dev
cp wipro.example.toml wipro.toml
```

Eine lokale `.env` anlegen:

```dotenv
POSTGRES_PASSWORD=hier-ein-lokales-passwort-eintragen
```

Danach:

```sh
docker compose up -d --wait
export DATABASE_URL='postgresql://wipro:hier-ein-lokales-passwort-eintragen@localhost:55432/wipro'
```

URL-Sonderzeichen im Passwort müssen in `DATABASE_URL` URL-kodiert werden.
Die Datenbank ist nur auf Loopback erreichbar. Compose verwendet ein eigenes
Volume. `init-db` wird einmal auf einer leeren Datenbank ausgeführt.

## 2. Lokales Modell und Tokenizer

Ollama lokal starten und embeddinggemma installieren, falls noch nicht vorhanden:

```sh
ollama pull embeddinggemma
uv run wipro inspect-model
```

Den exakten installierten Namen und Digest nach `wipro.toml` übernehmen.
`tokenizer_path` muss auf die lokale `tokenizer.json` derselben Modellrevision
zeigen. Die Anwendung lädt weder Modelle noch Tokenizer automatisch herunter.
Der Modelltokenizer muss zur verwendeten Ollama-Modellfassung passen.

Die Vorlage enthält die Retrieval-Präfixe als explizite Konfiguration.
Sie werden nur für Embeddingeingaben verwendet und verändern den gespeicherten
Originaltext nicht. Titel werden in V1 nicht zusätzlich in den Inhalt gemischt.

```sh
uv run wipro preflight
```

Der Probelauf prüft Dokument- und Queryeingaben, ermittelt die tatsächliche
Dimension und vergleicht die lokale Tokenzählung mit Ollamas `prompt_eval_count`.
Bei Abweichung stoppen und Modellrevision, Spezialtoken-Konfiguration sowie
Runtime-Formatierung abgleichen. Die Prüfung nicht durch eine willkürliche
Tokenkorrektur umgehen.

Jede spätere Eingabe wird ebenfalls geprüft. Der initiale Vergleich ist keine
allgemeine Garantie für jedes Tokenizerdetail. Modell-Digest, Tokenizerdatei,
Präfixe, Runtimeversion und Dimension werden im Datenbankmanifest festgehalten.
Ein anderer Modellstand verlangt einen separaten Experimentbestand.

Technische Referenzen: [Ollama Embed API](https://docs.ollama.com/api/embed),
[EmbeddingGemma-Modellkarte](https://ai.google.dev/gemma/docs/embeddinggemma/model_card).

## 3. Schema, Import und Suche

```sh
uv run wipro init-db
uv run wipro ingest examples/corpus.jsonl
uv run wipro search "Wann findet die Wartung statt?"
uv run wipro evaluate examples/questions.jsonl
```

Die Beispiele sind kleine, eigens erstellte Funktionsproben, kein Benchmark.
Vor einem echten Benchmark eine separate leere Datenbank verwenden.

Importformat: eine JSON-Zeile je Dokument, nur folgende Felder:

```json
{"doc_id":"original-benchmark-id","text":"Originaltext\nmit Zeilenumbrüchen","title":"Optionaler Titel","source_uri":"optional"}
```

Optional ist ausserdem `source_metadata` als JSON-Objekt für unveränderte
Benchmarkattribute und Herkunftsangaben erlaubt.

`doc_id` und `text` sind Pflicht. IDs müssen Strings sein; sie werden nicht
umgeschrieben oder in interne UUIDs umgewandelt. Der Import verändert weder
Whitespace noch Unicode. NUL und ungültige Unicode-Surrogate werden abgelehnt.
Leere Texte bleiben als Dokument ohne Chunks erhalten.

Ein identischer Wiederholungsimport überspringt unveränderte Dokumente.
Andere Inhalte unter derselben ID sowie ein anderer Korpus-Hash werden
zurückgewiesen. Kein verstecktes Überschreiben, keine Reset-Option.
Das JSONL wird vorab zeilenweise validiert und danach zeilenweise importiert.
Die ID-Menge bleibt zur Dublettenprüfung im Speicher; die Dokumenttexte werden
nicht gemeinsam im Speicher gehalten.

Für EnterpriseRAG-Bench steht `wipro download-benchmark` bereit. Download,
Stichprobe und Dateiformate beschreibt die [Benchmark-Anleitung](benchmark.md).
Der alte Vespa-Loader wird durch `wipro ingest` ersetzt.

## 4. Tests

```sh
uv run pytest -q
```

Ohne Testdatenbank werden die Integrationstests explizit übersprungen.
Für sie eine separate, entbehrliche PostgreSQL-Datenbank angeben:

```sh
export WIPRO_TEST_DATABASE_URL='postgresql://user:password@localhost:port/testdb'
uv run pytest -q
```

Integrationstests erstellen und entfernen eigene zufällig benannte Schemas.
Niemals eine Produktionsdatenbank als Testziel verwenden.

Die Tests verwenden synthetische Vektoren und einen simulierten Ollama-Client.
Sie prüfen Implementierungsverhalten, keine semantische Qualität von
embeddinggemma. Ein echter Modell- und Benchmarklauf bleibt erforderlich.

Verifikation am 20. Oktober 2026: **34 Tests bestanden**, darunter vier
Integrationstests gegen PostgreSQL 18.4 im Image `pgvector/pgvector:0.8.2-pg18`.
Geprüft wurden unter anderem Transaktionsrollback, Wiederholungsimport,
Quelltextschutz, Cosine-Rangfolge, fünf Treffer und der Verzicht auf
Gültigkeitsfilter. Beim Entwicklungscheck war kein Ollama-Dienst auf
`localhost:11434` erreichbar; ein echter embeddinggemma-Lauf wurde daher nicht
durchgeführt.

## Grenzen dieses ersten Stands

- Ein Korpus und eine Konfiguration je Datenbank; ein CLI-Import zur gleichen Zeit.
- Kein Hintergrunddienst, automatisches Retry oder verteilte Verarbeitung.
- Die Tokenzählung erfolgt pro Embedding; das reduziert Durchsatz, erlaubt aber
  die genaue Prüfung jeder Eingabe.
- Datenbankzugriffe durch die CLI sind konfigurationsgebunden. Direkte manuelle
  SQL-Änderungen müssen separat kontrolliert werden.
- Keine Migration vorhandener Datenbanken. Das ursprüngliche SQL-Schema wird
  für den Python-Client gerendert und um `v1_manifest` ergänzt.
- BM25-/AGE-Kompatibilität wird durch den V1-Datenbanktest nicht bestätigt.
