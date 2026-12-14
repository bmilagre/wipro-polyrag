# WIPRO PolyRAG

Lokales Retrieval für Business-Dokumente mit PostgreSQL, pgvector, ParadeDB `pg_search`,
Apache AGE und lokalen Modellen über Ollama. Ein Wirtschaftsprojekt an der Hochschule Luzern
von Cyrill Ettlin und Bruno Ricardo Milagre.

## Überblick

Drei Retrievalvarianten laufen auf demselben Bestand mit identischen Chunks und Embeddings
(embeddinggemma) und liefern je fünf Text-Chunks als Kontext:

- **V1:** reine Vektorsuche mit pgvector (exakte Cosine-Suche), Hauptbaseline.
- **V2:** BM25 (ParadeDB `pg_search`) + Vektorsuche mit RRF als ergänzende starke Baseline;
  BM25-only als Kontrolle.
- **V3:** bestätigte Dokumentattribute aus JSONB, Beziehungen in Apache AGE und Vektorsuche;
  ein SLM (`gemma4:e4b`) interpretiert die Anfrage. Untersuchter Ansatz.

Der primäre wissenschaftliche Vergleich ist V1 vs V3; V2 wird ergänzend ausgewertet. Alle drei
Varianten erzeugen auf Wunsch eine Antwort mit derselben eingefrorenen Antwortkonfiguration (E50).

Stand:

- **Extraktion (TF1):** Für Entitäten/Dokumentattribute und Relationen wird gemäss E37 das SLM
  `gemma4:e4b` eingesetzt. GLiNER ist umgesetzt und als TF1-Vergleich ausgewertet, wird aber
  nicht eingesetzt.
- **Hauptmessung (E51):** V1, V2 und V3 auf Redwood (Split 0.5.0: 100 Entwicklungs-, 196
  Testfragen) und den 500 EnterpriseRAG-Fragen gemessen, abgeschlossen am 05.12.2026.
- **Ablation V3-T (E52):** Typfilter mit Vertragsfamilie, Retrieval gemessen am 05.12.2026,
  Antworten auf den Testfragen am 09.12.2026 (E58).
- **Ablation V3-G (E53):** Graph als Kontextquelle, gemessen am 08.12.2026.
- **Antwortbewertung:** Hauptmessung nach E27 abgeschlossen (E56, E57, 09.12.2026), Ablationen
  V3-T und V3-G mit der eingefrorenen Automatik bewertet (E59, 11.12.2026).
- **Latenz (H3):** ausgewertet und beschreibend berichtet, ohne nachträgliche Akzeptanzgrenze (E60):
  Retrieval im Median V1 0.75 s, V3 29.7 s, siehe [Evaluation](docs/evaluation.md#latenz-der-hauptmessung-e29-ausgewertet-14122026).
- **Aufgabenstellung:** mit der v1 abgeglichen (E61), siehe [Projektkontext](docs/projekt.md#abgleich-mit-der-aufgabenstellung-v1).
  Keine offenen technischen Punkte; Grenzen unter [Abnahmekriterien und Grenzen](docs/evaluation.md#abnahmekriterien-und-grenzen).

## Dokumentation

Einrichtung und Ablauf:

- [Reproduktion: von Null zum gemessenen Stand](docs/reproduktion.md)
- [Einrichtung und Schnellstart (V1)](docs/v1-start.md)
- [V2: BM25 + Vektor mit RRF](docs/v2-start.md)
- [V3: Datenbanken `wipro` und `wipro_v3`, Infrastrukturtest](docs/v3-start.md)
- [Benchmark herunterladen und importieren](docs/benchmark.md)
- [Zusatzdatensatz Redwood importieren und auswerten](docs/erweiterung.md)
- [HTTP-API für Such-Agenten (`wipro serve`)](docs/api.md)
- [Abweichende Tokenzahlen beim Import](docs/troubleshooting-token-counts.md)

Konzept und Entscheidungen:

- [Architektur und Entscheidungen](docs/entscheidungen.md)
- [Projektkontext und Quellen](docs/projekt.md)
- [Ingestion und Informationsextraktion](docs/ingestion.md)
- [Retrievalvarianten](docs/baseline.md)
- [Design V3-Retrieval](docs/v3-retrieval.md) und [V3-Entwicklungsdurchläufe](docs/v3-entwicklung.md)
- [Graphen erstellen](docs/graph-erstellung.md)

Evaluation und Betrieb:

- [Evaluation](docs/evaluation.md), darin [Hauptmessung](docs/evaluation.md#hauptmessung-ablauf-02122026),
  [Ablation V3-T](docs/evaluation.md#ablation-v3-t-typfilter-mit-vertragsfamilie-e52-05122026) und
  [Ablation V3-G](docs/evaluation.md#einordnung-gegenüber-der-literatur-und-ablation-v3-g-e53-07122026-gemessen-08122026)
- [Performance der Datenbankzugriffe](docs/performance.md) (E54)
- [Pflege der Datenbank im Betrieb](docs/pflege.md) (E55)

## Installation

Python 3.11+, uv, Docker (Linux-Container) und Ollama werden vorausgesetzt. Die Hauptmessung
lief mit Ollama 0.40.13; Versionen und Modell-Digests stehen in der
[Reproduktionsanleitung](docs/reproduktion.md#1-voraussetzungen).

```sh
uv sync --frozen --extra benchmark --extra dev
cp wipro.example.toml wipro.toml
```

Das Extra `extraction` installiert GLiNER2 und einen CPU-Build von PyTorch. Es wird nur für den
GLiNER-Vergleich (`scripts/extract_documents.py`) benötigt:

```sh
uv sync --frozen --extra benchmark --extra dev --extra extraction
```

## Verwendung

Modell, Tokenizer und Datenbank gemäss [Startanleitung](docs/v1-start.md) einrichten, danach:

```sh
uv run wipro preflight
uv run wipro init-db
uv run wipro ingest examples/corpus.jsonl
uv run wipro search "Wann findet die Wartung statt?"
uv run wipro init-bm25                                   # V2: einmalig nach dem Import
uv run wipro search --variant v2 "Wann findet die Wartung statt?"
```

V3 setzt Attribute, Projektion und Graph voraus (`import-extractions`, `project-attributes`,
`init-graph`, `sync-graph`); der Ablauf steht in der [Reproduktionsanleitung](docs/reproduktion.md).
Danach z. B.:

```sh
uv run wipro search --variant v3 --as-of <JJJJ-MM-TT> "<Frage>"
uv run wipro evaluate --variant v3 --answer <fragen.jsonl> > retrieval.jsonl
```

Evaluationsläufe mit Provenienz in `runs/<variante>-<zeit>/`, siehe
[V2-Anleitung](docs/v2-start.md#suche-und-evaluation):

```sh
uv run python scripts/run_evaluation.py data/enterpriserag-full/questions.jsonl --variants v1 v2 bm25
```

## Tests

```sh
uv run pytest -q
```

Integrationstests brauchen eine separate, entbehrliche Datenbank in
`WIPRO_TEST_DATABASE_URL` und werden sonst übersprungen, siehe [V1 starten](docs/v1-start.md#4-tests).

## Reproduktion

[docs/reproduktion.md](docs/reproduktion.md) führt in der tatsächlichen Reihenfolge von einer
leeren Umgebung bis zur Hauptmessung und ihren Ablationen: Voraussetzungen, Datenbank, Modelle,
Datensätze, Suchkorpus E24-v2, Import, Extraktion, Attribute und Graph, Messskripte
(`scripts/hauptmessung/`) und Auswertung. Laufordner (`runs/`), Extraktionsergebnisse
(`modal-results/`) und Datenexporte (`data/`) liegen nicht im Repo.

## Detaildokumentation

### Erster V1-Benchmark

[Durchführung, Resultate und Berichtseinordnung](docs/v1-baseline.md) auf dem Vollkorpus,
einschliesslich Fragetyp-Auswertung, Datenabgleich und dokumentierten Einschränkungen.

### Baselines auf dem gemeinsamen Suchkorpus (Vorstudie)

[V1, V2 und BM25 auf E24-v2](docs/baseline-e24-v2.md) (11.11.2026): Originalbenchmark,
Redwood 0.4.0 und Testkatalog pro Klasse, getrennt nach Entwicklung und Test. Vorstudie vor
der Hauptmessung: Die Hauptmessung (E51) verwendet den Redwood-Split 0.5.0; die Testergebnisse
beider Splits sind nicht direkt vergleichbar.

### Extraktion (TF1)

- [Annotationsschema 1.0.0](docs/annotationsschema.md): 34 Felder, Belegpflicht und
  Entwicklungs-/Testtrennung; maschinenlesbar über `wipro.extraction_schema`. Der Goldstandard
  (Testkatalog Z1/F und Extraktions-Kernfelder) liegt in [annotations/](annotations/ANLEITUNG.md).
- [SLM-Extraktion mit gemma4:e4b](docs/extraktion-slm-e4b.md): Modellwahl, Ergebnis auf Redwood-Test,
  Fehleranalyse; optional ein [Profil mit 13 Attributen](docs/extraktion-slm-13.md).
- [GLiNER-Extraktion](docs/extraktion-gliner.md) mit [VM-Ergebnissen](docs/extraktion-gliner-optimized-twopass-vm.md)
  und [Fazit GLiNER gegen SLM](docs/extraktion-gliner-massnahmen.md) (Grundlage für E37).
- Extraktion des Suchkorpus: [Modal-Hauptlauf](docs/extraktion-modal.md),
  [mehrere Geräte](docs/extraktion-verteilt.md), [Nacharbeit](docs/extraktion-nacharbeit.md) und
  [Zusammenführung](docs/extraktion-zusammenfuehrung.md).
- [JSONB-Import](docs/extraktion-jsonb-import.md): Extraktionen mit `wipro ingest --extractions`
  oder nachträglich mit `wipro import-extractions` übernehmen.
- Bestätigung und Regeln: [Attribute bestätigen](docs/extraktion-bestaetigung.md),
  [Dokumentform und Fachtyp](docs/extraktion-dokumentform-fachtyp.md),
  [Kunde aus Rechnungen](docs/extraktion-kunde-rechnung.md),
  [Rechnungen und Vertragsfamilien](docs/extraktion-rechnungen-vertragsfamilien.md),
  [Versionskanten](docs/extraktion-versionskanten.md).

```sh
uv run python scripts/annotation_worklist.py <questions.raw.jsonl> <corpus.jsonl>
uv run python scripts/check_annotations.py --write
```

## Lizenz

Nutzung innerhalb der HSLU. Herkunft, Fremdlizenzen (u. a. `pg_search` unter AGPL-3.0),
Modelle und Datensätze: [NOTICE.md](NOTICE.md).
