# WIPRO PolyRAG

Lokales Retrieval für Business-Dokumente mit PostgreSQL, pgvector und
embeddinggemma. Ein Wirtschaftsprojekt an der Hochschule Luzern von Cyrill Ettlin
und Bruno Ricardo Milagre.

Aktuell implementiert: V1 mit Dokumentimport, Vektorsuche und Retrieval-Evaluation.

## Dokumentation

- [Einrichtung und Schnellstart](docs/v1-start.md)
- [Benchmark herunterladen und importieren](docs/benchmark.md)
- [Architektur und Entscheidungen](docs/entscheidungen.md)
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
```

## Tests

```sh
uv run pytest -q
```

## Lizenz

Nutzung innerhalb der HSLU. Siehe [Lizenz und Herkunft](NOTICE.md).
