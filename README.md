# WIPRO PolyRAG

Lokales Retrieval für Business-Dokumente mit PostgreSQL, pgvector und
embeddinggemma. Ein Wirtschaftsprojekt an der Hochschule Luzern von Cyrill Ettlin
und Bruno Ricardo Milagre.

Aktuell implementiert: V1 mit Dokumentimport, Vektorsuche und Retrieval-Evaluation;
V2 mit BM25 (ParadeDB `pg_search`) + Vektorsuche und RRF sowie BM25-only als Kontrolle.

V1: reine Vektorsuche mit pgvector als Hauptbaseline. V2: BM25 + Vektorsuche mit RRF als ergänzende starke Baseline. V3: strukturierte Dokumentattribute aus JSONB + Apache AGE + Vektorsuche als untersuchter Ansatz. Der primäre wissenschaftliche Vergleich ist V1 vs V3; V2 wird ergänzend ausgewertet.

Für V3 wird gemäss E37 ein SLM für Entitäten/Dokumentattribute und Relationen eingesetzt. JSONB-Import und AGE-Synchronisierung sind implementiert; V3-Retrieval steht noch aus. GLiNER bleibt als TF1-Vergleich dokumentiert.

## Dokumentation

- [Einrichtung und Schnellstart](docs/v1-start.md)
- [V2: BM25 + Vektor mit RRF](docs/v2-start.md)
- [V3: Entwicklungsumgebung und Infrastrukturtest](docs/v3-start.md)
- [Benchmark herunterladen und importieren](docs/benchmark.md)
- [Architektur und Entscheidungen](docs/entscheidungen.md)
- [Retrievalvarianten](docs/baseline.md) und [Evaluation](docs/evaluation.md)
- [HTTP-API für Such-Agenten (`wipro serve`)](docs/api.md)
- [Zusatzdatensatz importieren und auswerten](docs/erweiterung.md)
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

Der Goldstandard (Testkatalog Z1/F und Extraktions-Kernfelder) liegt in
[annotations/](annotations/ANLEITUNG.md):

```sh
uv run python scripts/annotation_worklist.py <questions.raw.jsonl> <corpus.jsonl>
uv run python scripts/check_annotations.py --write
```

## Evaluationsläufe

Plattformunabhängig mit Provenienz in `runs/<variante>-<zeit>/`, siehe
[V2-Anleitung](docs/v2-start.md#suche-und-evaluation):

```sh
uv run python scripts/run_evaluation.py data/enterpriserag-full/questions.jsonl --variants v1 v2 bm25
```

## Erster V1-Benchmark

[Durchführung, Resultate und Berichtseinordnung](docs/v1-baseline.md), einschliesslich
Fragetyp-Auswertung, Datenabgleich und dokumentierten Einschränkungen.

## Baselines auf dem gemeinsamen Suchkorpus

[V1, V2 und BM25 auf E24-v2](docs/baseline-e24-v2.md) (11.11.2026): Originalbenchmark,
Redwood 0.4.0 und Testkatalog pro Klasse, getrennt nach Entwicklung und Test.

## Extraktion (TF1)

Die SLM-Extraktion unterstützt zusätzlich ein optionales [Profil mit 13 Attributen](docs/extraktion-slm-13.md). Die bisherigen TF1-Profile behalten ihre neun Kernfelder.

[JSONB-Import](docs/extraktion-jsonb-import.md): Extraktionen beim Dokument-/Embedding-Import mit `wipro ingest --extractions` speichern oder mit `wipro import-extractions` nachträglich übernehmen.

[Graphen erstellen](docs/graph-erstellung.md): Relationen separat mit dem SLM extrahieren, prüfen und nach JSONB sowie Apache AGE synchronisieren.

[SLM-Extraktion mit gemma4:e4b](docs/extraktion-slm-e4b.md) (11.11.2026): Modellwahl auf Entwicklung,
Ergebnis auf dem Redwood-Test (Gold 0.4.1), Fehleranalyse; CUAD separat.
[GLiNER-Extraktion](docs/extraktion-gliner.md) (12.11.2026): Checkpoint, Klassifikation von
`document_type`, Schwelle auf Entwicklung; VM-Test `optimized-twopass` Redwood+CUAD abgeschlossen
([VM-Ergebnisse](docs/extraktion-gliner-optimized-twopass-vm.md)).
