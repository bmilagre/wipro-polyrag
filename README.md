# PolyRAG

Wirtschaftsprojekt an der Hochschule Luzern von Cyrill Ettlin und Bruno Ricardo Milagre (2026).

RAG-Systeme finden oft den richtigen Vertrag, aber die falsche Version. Dieses Projekt prüft, ob
es hilft, Dokumente vorab aufzubereiten: Ein lokales Sprachmodell extrahiert Angaben wie Kunde,
Version und Gültigkeit, und ein Wissensgraph verknüpft Verträge mit ihren Nachträgen. Alles läuft
lokal in einer PostgreSQL-Datenbank.

## Varianten

- **V1:** Vektorsuche (pgvector)
- **V2:** Vektorsuche und BM25 kombiniert (`pg_search`)
- **V3:** Attribute (JSONB) und Wissensgraph (Apache AGE) grenzen die Dokumente ein, danach
  Vektorsuche

## Ergebnisse in Kürze

- V3 war in der Hauptmessung nicht besser als V1, weil ein zu strenger Filter Nachträge ausschloss.
- Mit gelockertem Filter (V3-T) waren 86 % statt 75 % der Antworten richtig und belegt.
- V3 ist auf der CPU deutlich langsamer (Retrieval rund 30 s statt unter 1 s).

Details: [docs/evaluation.md](docs/evaluation.md). Datensatz:
[Redwood Contracts](https://github.com/cyrillettlin/wipro-rag-datasets).

## Schnellstart

Voraussetzungen: Python 3.11+, [uv](https://docs.astral.sh/uv/), Docker und
[Ollama](https://ollama.com). Datenbank und Modelle einrichten nach
[docs/v1-start.md](docs/v1-start.md), dann:

```sh
uv sync --frozen --extra benchmark --extra dev
cp wipro.example.toml wipro.toml
uv run wipro init-db
uv run wipro ingest examples/corpus.jsonl
uv run wipro search "Wann findet die Wartung statt?"
```

V3 und die vollständige Messung: [docs/reproduktion.md](docs/reproduktion.md).
Tests: `uv run pytest -q`.

## Dokumentation

- [Reproduktion](docs/reproduktion.md)
- [Entscheidungsprotokoll](docs/entscheidungen.md)
- [Evaluation](docs/evaluation.md)
- [HTTP-API](docs/api.md)
