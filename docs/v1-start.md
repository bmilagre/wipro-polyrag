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

Die gemeinsame Antwortgenerierung für alle Varianten ist implementiert und für die
Hauptmessung eingefroren: `gemma4:e4b`, Prompt `answer-v1`, Kontextbudget 4'000 Tokens
mit höchstens fünf Chunks (E26, E50). Die Werkzeuge zur verblindeten Antwortbewertung
(E27) liegen vor ([Bewertungsablauf](evaluation.md#bewertungsablauf-werkzeug-01122026)), eine lesende
HTTP-API ebenfalls ([`wipro serve`](api.md)). Diese Anleitung beschreibt nur den V1-Kern.
V2/BM25 ist separat beschrieben in [V2 starten](v2-start.md), V3 in [V3 starten](v3-start.md)
und [V3-Retrieval](v3-retrieval.md). Die vollständige Einrichtung aller Varianten beschreibt
[Reproduktion](reproduktion.md).

V1: reine Vektorsuche mit pgvector als Hauptbaseline. V2: BM25 + Vektorsuche mit RRF als ergänzende starke Baseline. V3: strukturierte Dokumentattribute aus JSONB + Apache AGE + Vektorsuche als untersuchter Ansatz. Der primäre wissenschaftliche Vergleich ist V1 vs V3; V2 wird ergänzend ausgewertet. Alle Varianten liefern Text-Chunks als Kontext. Die V1-CLI unten implementiert ausschliesslich die Hauptbaseline; sie führt weder BM25/RRF noch Attributfilter oder Graphtraversierung aus.

Die geplante Erweiterung behält `documents`/`chunks`, unveränderte `doc_id` und stabile `chunk_id` bei. Versionen werden separat gespeichert und über belegte `logical_doc_id`-Gruppen verbunden. V3 nutzt JSONB-Attribute und Relationen in Apache AGE, die gemäss E37 das SLM `gemma4:e4b` extrahiert (statt GLiNER/GLiREL; GLiNER bleibt als TF1-Vergleich dokumentiert). Details: [Ingestion](ingestion.md) und [Evaluation](evaluation.md).

## 1. Python und Datenbank

Im Projektordner, mit Python >= 3.11 und `uv`:

```sh
uv sync --frozen --extra benchmark --extra dev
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

Vorausgesetzt ist Ollama 0.40.13 (Stand der Hauptmessung, E50). Mit älteren Versionen
bricht `wipro preflight` mit `TokenCountMismatch` ab, weil Ollama eine andere Tokenzahl
zurückmeldet (im Test am 08.12.2026 mit Ollama 0.12.6 festgestellt; Hintergrund:
[Tokenzählung](troubleshooting-token-counts.md)). Ollama lokal starten und embeddinggemma
installieren, falls noch nicht vorhanden:

```sh
ollama pull embeddinggemma
uv run wipro inspect-model
```

Den exakten installierten Namen und Digest nach `wipro.toml` übernehmen.
Der Digest gehört in das Feld `model_digest`; der Name in `model`.

### Tokenizer installieren

Für das Chunking wird `cl100k_base` beim ersten Gebrauch automatisch geladen.
Für die Modell-Limitprüfung benötigen wir zusätzlich die lokale Tokenizerdatei
von embeddinggemma. Die Bibliotheken und die Hugging-Face-CLI werden durch
`uv sync --frozen --extra benchmark --extra dev` aus Schritt 1 installiert.

1. Auf der [EmbeddingGemma-Modellseite](https://huggingface.co/google/embeddinggemma-300m)
   bei Hugging Face anmelden und die Nutzungsbedingungen von Google akzeptieren.
2. Im Projektordner im Terminal anmelden. Für den Login einen eigenen
   Hugging-Face-Token mit Leseberechtigung verwenden; nicht in `wipro.toml` eintragen.

   ```sh
   uv run hf auth login
   ```

3. Die Tokenizerdatei herunterladen:

   ```sh
   uv run hf download google/embeddinggemma-300m \
     --include tokenizer.json \
     --local-dir models/embeddinggemma
   ```

   Dieser Aufruf lädt die Tokenizerdatei, keine Modellgewichte. Bei einem
   Zugriffsfehler prüfen, ob Login und Freigabe der Nutzungsbedingungen mit
   demselben Hugging-Face-Konto erfolgt sind.

4. In `wipro.toml` den Pfad setzen:

   ```toml
   tokenizer_path = "models/embeddinggemma/tokenizer.json"
   ```

Der Pfad wird relativ zu `wipro.toml` aufgelöst. Die Anwendung lädt die Datei
nicht selbst herunter. Der Modelltokenizer muss zur verwendeten
Ollama-Modellfassung passen. Der Download verwendet standardmässig `main`;
für einen reproduzierbaren Experimentstand die passende feste Hub-Revision
ermitteln und mit `--revision COMMIT_ID` angeben. Der Ollama-Digest ist nicht
mit einer Hugging-Face-Commit-ID gleichzusetzen. Der Hash der verwendeten
Tokenizerdatei wird im Experimentmanifest erfasst.

### Konfiguration prüfen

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
Nur beim Retrieval (`search` und `evaluate`) darf ausschliesslich `ollama_version`
abweichen; eine Warnung nennt die gespeicherte und die aktuelle Version.
Alle anderen Manifestfelder und der Import bleiben strikt geprüft. Das
Datenbankmanifest und seine `config_id` werden dabei nicht verändert.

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

### Fortschritt im Terminal

Die Anzeige ist bei `ingest` automatisch aktiv. Zuerst erscheinen die Modellprüfung,
die Dateiprüfsummen und ein Zähler für die Vorabprüfung. Anschliessend zeigt ein
Fortschrittsbalken die verarbeiteten Dokumente, Prozent, Laufzeit, Dokumente pro
Sekunde und eine geschätzte Restzeit. Zusätzlich werden neu gespeicherte und
bereits vorhandene Dokumente sowie die aktuelle Phase angezeigt, etwa
`Embedding Batch 2/4; 32/100 Chunks fertig` oder das Speichern in PostgreSQL.

Ein Dokument zählt erst nach erfolgreichem Abschluss seiner Datenbanktransaktion
als verarbeitet. Bei einem Neustart werden bereits vorhandene Dokumente separat
gezählt. Die Restzeit ist eine Schätzung anhand der bisherigen Geschwindigkeit;
unterschiedliche Dokumentgrössen und viele übersprungene Dokumente beeinflussen sie.

Wenn der Dokumentbalken 100 % erreicht, folgt noch die abschliessende
Dateiprüfsumme. Erst `Import abgeschlossen. Retrieval ist freigegeben.` und die
JSON-Zusammenfassung mit `ready: true` bestätigen den vollständigen Import.
Während einer laufenden Modellanfrage zeigt die Anzeige den zuletzt gemeldeten Batch.

Die Anzeige steht auf stderr; stdout enthält weiterhin nur die JSON-Ergebnisse.
Für Skripte oder einen stillen Lauf kann sie abgeschaltet werden:

```sh
uv run wipro ingest data/enterpriserag-full/corpus.jsonl --no-progress
```

### Aktualisieren und einen laufenden Import fortsetzen

1. Den laufenden Import im Terminal mit Strg+C beenden und auf die Rückkehr der
   Eingabeaufforderung warten. Ein noch nicht vollständig gespeichertes Dokument
   wird beim nächsten Lauf erneut verarbeitet.
2. Sobald die Änderungen auf dem Git-Remote verfügbar sind, im Projektordner
   den Code aktualisieren und die festgeschriebenen Abhängigkeiten installieren:

   ```sh
   git pull --ff-only
   uv sync --frozen --extra benchmark --extra dev
   ```

   Ein nur lokal erstellter Commit muss zuerst auf das Remote gepusht werden,
   bevor ein anderer Rechner ihn mit `git pull` erhalten kann.
3. Ollama und PostgreSQL müssen laufen. `DATABASE_URL` muss im verwendeten
   Terminal weiterhin auf die bisherige Importdatenbank zeigen. `wipro.toml`,
   Modell, Tokenizer und die heruntergeladene `corpus.jsonl` unverändert lassen.
4. Den Import erneut starten, beispielsweise für den Vollkorpus:

   ```sh
   uv run wipro ingest data/enterpriserag-full/corpus.jsonl --batch-size 32
   ```

Die neue Anzeige ist automatisch aktiv. Die Vorabprüfung liest die gesamte
Datei erneut; danach werden bereits gespeicherte Dokumente geprüft und als
`vorhanden` gezählt. Das ist kein erneutes Embedden dieser Dokumente. Erst bei
noch fehlenden Dokumenten werden neue Embeddings berechnet.

Für das Aktivieren von Batching oder der Fortschrittsanzeige die Datenbank
weder löschen noch leeren und `init-db` nicht nochmals ausführen. Wenn der
Korpus-Hash nicht übereinstimmt, wurde eine andere Datei beziehungsweise ein
anderer Export gewählt; dann gilt die Anleitung für einen separaten Bestand.

### Embeddings in Batches berechnen

`ingest` bereitet standardmässig bis zu 64 Dokumente gemeinsam vor und prüft,
welche davon bereits vollständig gespeichert sind. Nur die Chunks neuer Dokumente
werden in ihrer Dokument- und Chunkreihenfolge zusammengeführt. Ollama erhält
je Anfrage bis zu 32 Chunks, auch wenn diese zu verschiedenen Dokumenten gehören.
So können viele kurze Dokumente einen gemeinsamen Batch füllen.

```sh
uv run wipro ingest data/enterpriserag-full/corpus.jsonl --batch-size 32 --document-batch-size 64
```

`--batch-size` begrenzt die Chunks pro Ollama-Anfrage; `--document-batch-size`
begrenzt die gleichzeitig vorbereiteten Dokumente und damit den Speicherbedarf.
Die letzte Gruppe darf kleiner sein. Ein einzelnes sehr grosses Dokument wird
vollständig vorbereitet und bei Bedarf auf mehrere Embedding-Anfragen verteilt.
Mit `--document-batch-size 1` lässt sich das bisherige Batching innerhalb einzelner
Dokumente zum Vergleich verwenden. Python führt weiterhin nur eine laufende
Embedding-Anfrage aus; CPU-Verarbeitung, Embedding und Schreiben sind noch nicht
als parallele Hintergrundstufen umgesetzt.

Bei knappem GPU-Speicher die Grösse reduzieren, beispielsweise auf 8. Mit
`--batch-size 1` wird je Anfrage ein Chunk verarbeitet. Die Modell-Kontextgrenze
gilt für jede einzelne Eingabe, nicht für die Summe aller Eingaben im Batch.

Jede vollständige Eingabe wird lokal inklusive Präfixen und Spezialtokens geprüft.
Ollama erhält immer `truncate: false`. Bei Batchantworten wird die zurückgemeldete
Tokenzahl mit der Summe der lokalen Tokenzahlen verglichen. Ollama meldet keine
separate Tokenzahl pro Eingabe zurück. Der Preflight verwendet weiterhin
Einzelanfragen für die Dokument- und Queryprobe. Anzahl, Reihenfolge und Dimension
der zurückgegebenen Vektoren werden geprüft und den jeweiligen Chunks zugeordnet.

Die Speicherung bleibt pro Dokument transaktional. Erst wenn alle Embeddings
einer vorbereiteten Gruppe geprüft sind, beginnt deren Speicherung. Ein Fehler
beim Embedding lässt die neuen Dokumente der aktuellen Gruppe ungespeichert;
frühere erfolgreich gespeicherte Dokumente bleiben erhalten. Ein Fehler beim Speichern rollt das betroffene Dokument zurück;
vorherige erfolgreich gespeicherte Dokumente bleiben ebenfalls erhalten.
Das Vorgehen zum Aktualisieren und Fortsetzen steht im [Abschnitt zur Wiederaufnahme](#aktualisieren-und-einen-laufenden-import-fortsetzen).

Beide Batchgrössen sind Laufparameter und werden als `embedding_batch_size`
und `document_batch_size` in der JSON-Zusammenfassung ausgegeben. Sie verändern
weder Chunking-/Modellkonfiguration noch deren Kennung. Ein bestehender Import
kann mit derselben Datei, Datenbank und Modellkonfiguration fortgesetzt werden.

### Durchsatz und Laufzeit vergleichen

Während des Imports erscheinen ungefähr alle 30 Sekunden nach einem
verarbeiteten Dokument kumulierte Zwischenstände. Ein blockierender Modell- oder
Datenbankaufruf kann die nächste Meldung verzögern. Mit `--no-progress` werden
auch diese Zwischenstände unterdrückt.

Die Terminalzusammenfassung und `ingestion_stats` im abschliessenden JSON enthalten:

- Vorbereitung: JSONL lesen und Dokumente in Chunks zerlegen.
- DB-Prüfung: Konfiguration und bestehende Dokumente/Chunks prüfen.
- Embedding: lokale Tokenprüfung, Ollama-Aufrufe und Antwortvalidierung.
- Speichern: Schreiben und Commit der einzelnen Dokumente.
- Zahl neu berechneter Chunks, Embedding-Gruppen und Embedding-Anfragen.
- Neue Dokumente und neu berechnete Chunks pro Sekunde über die Importphase.

`elapsed_seconds` misst die Importphase einschliesslich Gruppenvorbereitung und
Speicherung; Preflight, Vorabprüfung und die abschliessenden Dateihashes sind nicht
enthalten. Die Embeddingzeit ist keine reine GPU-Kernelzeit. Der Terminalbalken
zählt zusätzlich bereits vorhandene Dokumente, während `new_documents_per_second`
nur neu gespeicherte Dokumente berücksichtigt.

Für einen Vergleich mit den bisherigen etwa fünf Dokumenten pro Sekunde nach
der Phase mit übersprungenen Dokumenten die Geschwindigkeit während neuer
Dokumente betrachten. Für einen kontrollierten Vergleich dasselbe Subset in
zwei getrennte leere Experimentdatenbanken importieren: einmal mit
`--document-batch-size 1`, einmal mit `--document-batch-size 64`. Modell,
Chunking, `--batch-size`, Hardware und Korpus gleich lassen. Eine Beschleunigung
auf der tatsächlichen GPU muss erst gemessen werden.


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

Wegwerf-Datenbank mit allen Erweiterungen aus dem Projekt-Image, ohne Volume. pg_cron gilt nur für
die Datenbank in `cron.database_name`; deshalb zeigt sie hier auf die Testdatenbank, damit auch die
pg_cron-Tests der Pflege (E55) laufen (ohne pg_cron werden sie übersprungen):

```sh
docker build --target v3 -t wipro-db-test docker
docker run -d --name wipro-test-db -e POSTGRES_DB=wipro_test -e POSTGRES_USER=wipro \
  -e POSTGRES_PASSWORD=test -p 127.0.0.1:55433:5432 --tmpfs /var/lib/postgresql wipro-db-test \
  postgres -c shared_preload_libraries=pg_search,age,pg_cron -c cron.database_name=wipro_test
docker exec wipro-test-db psql -U wipro -d wipro_test -c "CREATE EXTENSION vector; \
  CREATE EXTENSION pg_search; CREATE EXTENSION age; CREATE EXTENSION pg_cron;"
export WIPRO_TEST_DATABASE_URL='postgresql://wipro:test@127.0.0.1:55433/wipro_test'
uv run pytest -q                     # nur die Datenbanktests: uv run pytest -q -m integration
docker rm -f wipro-test-db
```

Stand 14.12.2026: 720 Tests bestanden, keiner übersprungen (davon 55 mit `integration` markiert).

Die Tests verwenden synthetische Vektoren und einen simulierten Ollama-Client.
Sie prüfen Implementierungsverhalten, keine semantische Qualität von
embeddinggemma. Ein echter Modell- und Benchmarklauf bleibt erforderlich.

Verifikation am 20. Oktober 2026: **43 Tests bestanden**, darunter fünf
Integrationstests gegen PostgreSQL 18.4 im Image `pgvector/pgvector:0.8.2-pg18`.
Geprüft wurden unter anderem Transaktionsrollback, Wiederholungsimport,
Quelltextschutz, Cosine-Rangfolge, fünf Treffer und der Verzicht auf
Gültigkeitsfilter. Beim Entwicklungscheck war kein Ollama-Dienst auf
`localhost:11434` erreichbar; ein echter embeddinggemma-Lauf wurde daher nicht
durchgeführt.

## Grenzen dieses ersten Stands

- Ein Korpus und eine Konfiguration je Datenbank; ein CLI-Import zur gleichen Zeit.
- Kein Hintergrunddienst, automatisches Retry oder verteilte Verarbeitung.
- Die lokale Tokenlimitprüfung erfolgt pro Eingabe; der Runtime-Abgleich erfolgt
  bei Batches über die Summe der Tokenzahlen. Es gibt höchstens eine laufende
  Batchanfrage; Python führt keine parallelen Dokumentimporte aus.
- Datenbankzugriffe durch die CLI sind konfigurationsgebunden. Direkte manuelle
  SQL-Änderungen müssen separat kontrolliert werden.
- Keine Migration vorhandener Datenbanken. Das ursprüngliche SQL-Schema wird
  für den Python-Client gerendert und um `v1_manifest` ergänzt.
- BM25-/AGE-Kompatibilität wird durch den V1-Datenbanktest nicht bestätigt.
