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
Die Entitätsauflösung ist auf Entwicklung zu prüfen; V3-Quellenwahl und
Antwortgenerierung stehen noch aus.

## Starten

Docker muss Linux-Container verwenden. `.env` benötigt `POSTGRES_PASSWORD`.
Im Repo-Stamm ausführen:

```sh
docker compose up -d --build --wait
```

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
auf ARM64 nativ und AMD64 unter Emulation geprüft. Native Windows- und
Serverläufe stehen noch aus. AGE wird aus dem offiziellen
[PostgreSQL-18-Quellpaket](https://archive.apache.org/dist/age/PG18/1.7.0/)
mit festgelegter SHA-512-Prüfsumme für die Zielarchitektur gebaut.
Compiler bleiben in der Buildstufe.

## Gemeinsamen Suchkorpus vorbereiten

```sh
.venv/bin/python scripts/prepare_search_corpus.py \
  --redwood ../wipro-rag-datasets/datasets/redwood-contracts-ext/build
```

Der vorhandene EnterpriseRAG-Export und die F-/Z-Annotationen werden verwendet.
Das Skript erzeugt `data/search-corpus-e24/` mit Korpus, vollständiger ID-Auswahl
und Manifest. Es überschreibt keinen vorhandenen Zielbestand. Der am 09.11.2026
erzeugte Export umfasst genau 50'075 Dokumente; ein Datenbankimport erfolgt separat.
