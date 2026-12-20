# Redwood 0.4.0 importieren und auswerten

Der Zusatzdatensatz `redwood-contracts-ext` (Repo `wipro-rag-datasets`) ergänzt EnterpriseRAG-Bench
um Vertragsfamilien mit Versionen, Gültigkeitszeiträumen, Ablösungen und Widersprüchen.
Version 0.4.0 hat 13 Familien, 281 Dokumente und 296 Fragen; die Dokumente tragen das Präfix `wipro_`.

Es gibt zwei Wege. Der Hauptvergleich V1/V2/V3 läuft auf dem gemeinsamen Suchkorpus (E24/E32).
Der Vollkorpus mit allen 511'921 Dokumenten bleibt eine separate Messung.

## Entwicklung und Test

Jede Redwood-Frage hat im Testkatalog das Feld `split` (E23/E32, für 0.4.0 am 2026-11-10 erweitert):

| Split | Familien | Fragen |
|---|---|---|
| development | FAM-GPU-NFC, FAM-GPU-KLD | 51 |
| test | die übrigen 11 | 245 |

`evaluate_testkatalog.py` weist die Splits getrennt aus (`summary_by_split`). Benchmarkfälle aus
`annotations/testkatalog` haben kein Feld `split` und erscheinen als `unsplit`.

## A. Gemeinsamer Suchkorpus mit Redwood 0.4.0 (E32)

### 1. Korpus erzeugen

```sh
git -C ../wipro-rag-datasets pull
.venv/bin/python scripts/prepare_search_corpus.py \
  --redwood ../wipro-rag-datasets/datasets/redwood-contracts-ext/build \
  --redwood-count 281 --format wipro-e24-v2 \
  --output data/search-corpus-e24-v2
```

Die Auswahl-Domäne `wipro-e24-v1` bleibt unverändert. Die 50'000 EnterpriseRAG-IDs sind deshalb
dieselben wie in E24; nur die Redwood-Dokumente kommen neu dazu (50'281 insgesamt). Prüfen:

```sh
python -c "import json; a=json.load(open('data/search-corpus-e24/selection.json')); b=json.load(open('data/search-corpus-e24-v2/selection.json')); print(a['enterprise_ids']==b['enterprise_ids'])"
```

Erwartet: `True`. Danach `data/search-corpus-e24-v2/manifest.json` nach `docs/manifeste/` kopieren.

### 2. Importieren

In `wipro_v3` (siehe [V3 starten](v3-start.md)). Ein Bestand ist an den Hash seiner `corpus.jsonl`
gebunden. Liegt dort schon der Stand mit 50'075 Dokumenten, vorher sichern und eine leere
Datenbank verwenden:

```sh
docker compose exec -T db pg_dump -U wipro -d wipro_v3 -Fc -f /tmp/wipro_v3-e24-v1.dump
docker compose cp db:/tmp/wipro_v3-e24-v1.dump ./runs/wipro_v3-e24-v1.dump
DATABASE_URL=postgresql://wipro:<passwort>@127.0.0.1:55432/wipro_v3 uv run wipro init-db
DATABASE_URL=... uv run wipro ingest data/search-corpus-e24-v2/corpus.jsonl --batch-size 32
DATABASE_URL=... uv run wipro init-bm25
```

**Embeddings aus `wipro` übernehmen (CPU-Server).** Auf dem Server ohne GPU bettet Ollama etwa
2 Chunks pro Sekunde ein; der volle Import von E24-v2 dauerte rund 37 Stunden. Die 50'000
EnterpriseRAG-Dokumente sind in `wipro` mit derselben `config_id` bereits eingebettet. Nach
`init-db` (und vor oder nach einem abgebrochenen Import) deshalb zuerst kopieren:

```sh
DATABASE_URL=...wipro_v3 uv run python scripts/reuse_embeddings.py \
  data/search-corpus-e24-v2/corpus.jsonl --source-dsn postgresql://wipro:<passwort>@127.0.0.1:55432/wipro \
  --allow-ollama-version
DATABASE_URL=...wipro_v3 uv run wipro ingest data/search-corpus-e24-v2/corpus.jsonl
```

`wipro` wurde mit Ollama 0.40.7 eingebettet, der Server läuft mit 0.40.13; alle übrigen
Manifestfelder einschliesslich Modell-Digest sind gleich. Am 11.11.2026 hatten 2'443 Chunks, die
auf dem Server neu eingebettet wurden, gegenüber denselben Chunks in `wipro` einen Kosinus von
mindestens 0.999956 (Median 0.999993). Kopierte Chunks behalten ihre ursprüngliche
`embedding_config_id`; der gemischte Bestand wird im Bericht offengelegt.

Das Skript kopiert nur Dokumente mit gleichem Texthash und gleicher Embedding-Konfiguration; die
Dokumentzeilen kommen aus der Korpusdatei. Der anschliessende reguläre Import prüft jedes kopierte
Dokument gegen die Korpusdatei (Text, Metadaten, neu berechnete Chunk-IDs), bettet nur die
übrigen Dokumente (Redwood) ein und gibt den Bestand frei. Die Importzeit in `ingestion_stats`
ist damit keine Messung der Pflegbarkeit.

### 3. Auswerten

```sh
DATABASE_URL=... uv run python scripts/run_evaluation.py data/enterpriserag-full/questions.jsonl --variants v1 v2 bm25
DATABASE_URL=... uv run python scripts/run_evaluation.py ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/questions.jsonl --variants v1 v2 bm25
```

Für jeden Lauf:

```sh
uv run python scripts/evaluate_testkatalog.py runs/<lauf>/retrieval.jsonl \
  annotations/testkatalog ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/testkatalog \
  --out runs/<lauf>/testkatalog.json
```

## B. Vollkorpus (separate Messung)

Fügt Redwood einer fertig importierten Vollkorpus-Datenbank (`wipro`) hinzu, ohne die
Originaldokumente neu einzubetten. Die Läufe in `results/server-runs/` gelten als Messung **ohne**
Erweiterung; die Differenz der alten Fragen mit und ohne Erweiterung zeigt den Einfluss der
zusätzlichen Störer.

```sh
docker compose exec -T db pg_dump -U wipro -d wipro -Fc -f /tmp/wipro-vor-erweiterung.dump
docker compose cp db:/tmp/wipro-vor-erweiterung.dump ./runs/wipro-vor-erweiterung.dump
uv run wipro ingest ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl --extend
uv run wipro init-bm25 --repin
uv run wipro search --variant bm25 "NFC-CRA-2025-0042"   # Treffer müssen wipro_-Dokumente enthalten
```

- Nur die neuen Dokumente werden gechunkt und eingebettet. Eine vorhandene `doc_id` mit anderem Text
  bricht den Import ab.
- Der Datei-Hash wird in `v1_manifest.corpus_extensions` protokolliert. Während des Imports ist
  Retrieval gesperrt; ein abgebrochener Import kann mit demselben Befehl wiederholt werden. Bis dahin
  lehnt die Datenbank jeden anderen Import ab (auch den Basisimport ohne `--extend`), damit eine halb
  importierte Erweiterung nie als `complete` gilt.
- Die Laufzeit steht in `ingestion_stats` (Pflegbarkeit: „neues Dokument importieren“).
- pg_search führt den BM25-Index bei INSERT nach; `--repin` aktualisiert nur den gebundenen Korpusstand.

Danach dieselben Auswertungsbefehle wie unter A.3, ohne `DATABASE_URL` auf `wipro_v3`.

## Hinweise

- `wipro evaluate` rechnet Recall über `relevant_doc_ids` (Muss + Darf), `evaluate_testkatalog.py`
  nur über Muss. Beide Werte getrennt berichten.
- Benchmarkfälle werden über `herkunft` (z. B. `qst_0411`) den Fragen zugeordnet, eigene Fälle über
  ihre `id`. Nur Fälle mit `review_status: present` zählen.
- Die Redwood-Fragen tragen einen Stichtag (`as_of`). V1 und V2 verwenden ihn nicht; er ist für V3 bestimmt.
- Synthetische und originale Fälle sowie Entwicklung und Test getrennt ausweisen.
