# V3 starten

Ein PostgreSQL-Container (`db`) enthält zwei Datenbanken auf `127.0.0.1:55432`:

| Datenbank | Zweck |
|---|---|
| `wipro` | Bisheriger vollständiger Dokumentbestand |
| `wipro_v3` | Entwicklungsbestand für V1-/V2-/V3-Vergleiche |

V1, V2 und V3 sind Retrieval-Verfahren. Für einen Vergleich laufen sie
nacheinander auf demselben Bestand in `wipro_v3`, mit identischen Chunks und
derselben Embedding-Konfiguration. Die Kandidatenstufe der automatischen Extraktion ist begonnen
(siehe [Ingestion](ingestion.md#entwicklungsstand-der-automatischen-extraktion-09112026)).
Konservative Feldprüfungen, [JSONB-Import](extraktion-jsonb-import.md) und
[Relationsextraktion mit AGE-Synchronisierung](graph-erstellung.md) sind integriert.
V3-Quellenwahl ([V3-Retrieval](v3-retrieval.md)) und gemeinsame Antwortgenerierung sind
umgesetzt und für die Hauptmessung eingefroren (E50, E51).

## Starten

Docker muss Linux-Container verwenden. `.env` benötigt `POSTGRES_PASSWORD`.
Im Repo-Stamm ausführen:

```sh
docker compose up -d --build --wait
```

V3 nutzt für Anfrageinterpretation und Antworten zusätzlich ein lokales Sprachmodell:

```sh
ollama pull gemma4:e4b
```

Der installierte Digest muss zur eingefrorenen Antwortkonfiguration passen
(`dc35e8d9c606…`, Ollama 0.40.13, E50).

Bei einem leeren Volume wird `wipro_v3` automatisch angelegt. Bei einem
vorhandenen Volume führt PostgreSQL keine Initialisierungsskripte erneut aus.
Vor dem ersten Imagewechsel den bestehenden Bestand sichern:

```sh
uv run python -c "from pathlib import Path; Path('runs').mkdir(exist_ok=True)"
docker compose exec -T db pg_dump -U wipro -d wipro -Fc -f /tmp/wipro-before-age.dump
docker compose cp db:/tmp/wipro-before-age.dump ./runs/wipro-before-age.dump
```

Danach das Image mit dem Startbefehl oben aktualisieren und einmal ausführen:

```sh
docker compose exec -T db psql -U wipro -d wipro -X -f /docker-entrypoint-initdb.d/10-databases.sql
```

Das [Initialisierungsskript](../docker/init/databases.sql) ist wiederholbar und
verändert keine Tabellen in `wipro`. Der Dokumentimport nach `wipro_v3`
erfolgt separat. Für die Anwendung zeigt `DATABASE_URL` auf die gewünschte
Datenbank; Benutzer, Passwort und Port bleiben gleich.

## Infrastruktur prüfen

```sh
docker compose exec -T db psql -U wipro -d wipro_v3 -X -f /checks/database.sql
```

Der [Integrationstest](../tests/integration/database.sql) prüft Vektordistanz,
BM25-Suche, Graphbeziehungen und deren Belegverweise. Er bricht bei Fehlern ab
und rollt seine synthetischen Testdaten am Ende zurück. Das ist ein
Infrastrukturtest, noch kein V3-Qualitätsvergleich. Lokale Ausgaben gehören
nach `runs/`.

## Versionsstand

PostgreSQL 18.4, pgvector 0.8.2, pg_search 0.26.3 und AGE 1.7.0 wurden gemeinsam
auf ARM64 nativ und AMD64 unter Emulation geprüft. Auf dem Projektserver lief mit
dieser Kombination die Hauptmessung (E51). AGE wird aus dem offiziellen
[PostgreSQL-18-Quellpaket](https://archive.apache.org/dist/age/PG18/1.7.0/)
mit festgelegter SHA-512-Prüfsumme für die Zielarchitektur gebaut.
Compiler bleiben in der Buildstufe. Das Image enthält zusätzlich pg_cron 1.6.7 für die
Pflege im Betrieb.

Nach den Ablationsläufen werden Indizes und Speicherung (`database/performance.sql`,
`database/graph-indexes.sql`, optional `database/vector-hnsw.sql`) sowie die Pflege
(`database/maintenance.sql`, `database/maintenance-jobs.sql`) übernommen (E54, E55); Details in
[Performance](performance.md) und [Pflege](pflege.md). Die Messungen davor liefen ohne diese
Änderungen.

## Gemeinsamen Suchkorpus vorbereiten

```sh
.venv/bin/python scripts/prepare_search_corpus.py \
  --redwood ../wipro-rag-datasets/datasets/redwood-contracts-ext/build
```

Der vorhandene EnterpriseRAG-Export und die F-/Z-Annotationen werden verwendet.
Das Skript erzeugt `data/search-corpus-e24/` mit Korpus, vollständiger ID-Auswahl
und Manifest. Es überschreibt keinen vorhandenen Zielbestand. Der am 09.11.2026
erzeugte Export (E24) umfasst genau 50'075 Dokumente und ist historisch. Massgebend für
alle Messungen ist E24-v2 mit allen 281 Redwood-Dokumenten, insgesamt 50'281 (E35):

```sh
.venv/bin/python scripts/prepare_search_corpus.py \
  --redwood ../wipro-rag-datasets/datasets/redwood-contracts-ext/build \
  --redwood-count 281 --format wipro-e24-v2 \
  --output data/search-corpus-e24-v2
```

Der Hash von `corpus.jsonl` muss mit dem Manifest
[search-corpus-e24-v2.json](manifeste/search-corpus-e24-v2.json) übereinstimmen
(Anleitung: [Zusatzdatensatz](erweiterung.md)). Ein Datenbankimport erfolgt separat.
