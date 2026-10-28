# WIPRO PolyRAG

Lokales Retrieval für Business-Dokumente mit PostgreSQL, pgvector und
embeddinggemma. Ein Wirtschaftsprojekt an der Hochschule Luzern von Cyrill Ettlin
und Bruno Ricardo Milagre.

Aktuell implementiert: V1 mit Dokumentimport, Vektorsuche und Retrieval-Evaluation;
V2 mit BM25 (ParadeDB `pg_search`) + Vektorsuche und RRF sowie BM25-only als Kontrolle.

V1: reine Vektorsuche mit pgvector als Hauptbaseline. V2: BM25 + Vektorsuche mit RRF als ergänzende starke Baseline. V3: strukturierte Dokumentattribute aus JSONB + Apache AGE + Vektorsuche als untersuchter Ansatz. Der primäre wissenschaftliche Vergleich ist V1 vs V3; V2 wird ergänzend ausgewertet.

Für V3 sind GLiNER v2.5 beziehungsweise GLiNER2 für Entitäten/Dokumentattribute und GLiREL für Relationen vorgesehen. Ein SLM dient auf einer annotierten Stichprobe als TF1-Vergleich. V3 ist noch zu implementieren.

## Dokumentation

- [Einrichtung und Schnellstart](docs/v1-start.md)
- [V2: BM25 + Vektor mit RRF](docs/v2-start.md)
- [Benchmark herunterladen und importieren](docs/benchmark.md)
- [Architektur und Entscheidungen](docs/entscheidungen.md)
- [Retrievalvarianten](docs/baseline.md) und [Evaluation](docs/evaluation.md)
- [Projektkontext und Quellen](docs/projekt.md)

## Installation

Python 3.11+, uv, Docker und Ollama werden vorausgesetzt.

```sh
uv sync --frozen --extra benchmark --extra dev
cp wipro.example.toml wipro.toml
```

## Verwendung

Modell und Datenbank gemäss [Startanleitung](docs/v1-start.md) einrichten, danach:

```sh
uv run wipro preflight
uv run wipro init-db
uv run wipro ingest examples/corpus.jsonl
uv run wipro search "Wann findet die Wartung statt?"
uv run wipro init-bm25                                   # V2: einmalig nach dem Import
uv run wipro search --variant v2 "Wann findet die Wartung statt?"
```

## Tests

```sh
uv run pytest -q
```

## Lizenz

Nutzung innerhalb der HSLU. Siehe [Lizenz und Herkunft](NOTICE.md).

## Extraktionsschema

Das [Annotationsschema 1.0.0](docs/annotationsschema.md) definiert 34 Felder,
Belegpflicht und Entwicklungs-/Testtrennung. Maschinenlesbare Definitionen liegen
im Python-Paket; Zugriff über `wipro.extraction_schema`. Die GLiNER-Anbindung folgt
separat.

## Erster V1-Benchmark

[Durchführung, Resultate und Berichtseinordnung](docs/v1-baseline.md), einschliesslich
Fragetyp-Auswertung, Datenabgleich und dokumentierten Einschränkungen.
