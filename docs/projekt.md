# Projektkontext und Quellen

Projektteam: Cyrill Ettlin und Bruno Ricardo Milagre

Stand: 20. Oktober 2026 · V1-Import- und Retrievalkern implementiert

## Umsetzung V1

Die erste Implementierung liegt in `src/wipro/`. Sie importiert Originaltexte,
erzeugt 500/100-Chunks, prüft lokale Embeddings und sucht die fünf nächsten
Chunks mit pgvector. Startanleitung: [docs/v1-start.md](v1-start.md).
Tests liegen in `tests/`; Abhängigkeiten sind in `uv.lock` festgeschrieben.
Der EnterpriseRAG-Downloader ist implementiert; Details stehen in der [Benchmark-Anleitung](benchmark.md). Antwortgenerierung und ein echter Benchmarklauf sind noch offen.
Herkunft übernommener Codeteile: [NOTICE.md](../NOTICE.md).

## Zweck

Das Projekt untersucht, wie strukturierte Dokumentinformationen, Vektorsuche und ein Knowledge Graph die Auswahl fachlich und zeitlich gültiger Business-Dokumente unterstützen. Verglichen werden Abfragequalität, Latenz und Pflegbarkeit mit rein vektorbasiertem RAG. Die Verarbeitung erfolgt lokal beziehungsweise On-Premises.

## Dateien

| Datei | Inhalt |
|---|---|
| [docs/entscheidungen.md](entscheidungen.md) | Festlegungen, Begründungen, offene Entscheidungen |
| [docs/baseline.md](baseline.md) | Parameter und Retrievalvarianten V1–V3 |
| [database/schema.sql](../database/schema.sql) | PostgreSQL-Schema für `documents` und `chunks` |
| [docs/ingestion.md](ingestion.md) | Import, Originaltext, Chunking, Embeddings, Extraktion |
| [docs/evaluation.md](evaluation.md) | Vergleichsdesign, Metriken und Abnahmekriterien |

## Quellenstatus

1. Die aktuelle Nutzeranweisung legt embeddinggemma lokal, 500/100 mit `cl100k_base`, Tokenizer-Limitprüfung, pgvector Cosine top-k 5, V1/V2/V3, unveränderten Originaltext, Dokumentidentität und GLiNER-Kandidaten fest.
2. Im referenzierten Gespräch **„Teilgespräch · Teilgespräch · WIPRO starten“**, ID `6ad76cf2-10a4-83ed-8752-3c6624ba3e4a`, war die Nutzerentscheidung zum unveränderten Originaltext lesbar. Mehrere frühere Assistentenantworten waren nur als Inhaltsverweise verfügbar. Ihr vollständiger Wortlaut und ein dort eventuell vorgeschlagenes SQL-Schema konnten nicht rekonstruiert werden.
3. **`Aufgabenstellung_WIPRO_Ettlin Cyrill, Ricardo Milagre Bruno v1.pdf` war nicht zugänglich.** Ersatzweise wurde die lokale **v2.pdf** aus dem Downloads-Verzeichnis gelesen, Seiten 1–2. Sie nennt Dokument- und Graphdatenbank als Kernfokus, Vektorsuche als ergänzenden Baustein, den Vergleich von Extraktionsverfahren sowie Qualität, Latenz und Pflegbarkeit. Die Übereinstimmung mit v1 bleibt zu prüfen.
4. **`Zeitplan.xlsx`**, lokale Kopie im Downloads-Verzeichnis, Blatt `Tabelle1`, wurde gelesen. Die Gleichheit mit dem früheren Upload ist nicht durch einen Upload-Hash nachgewiesen.
5. Der verwandte Chat **„WIPRO-Baseline abgleichen“**, ID `01a159ba-6eef-77b1-840c-828ad5ec9838`, ergänzt nachvollziehbare Angaben zu früherer Architektur und Dokumentidentität. Diese sind Gesprächskontext, keine zusätzliche Primärquelle.

Das Paket ist eine konsolidierte Arbeitsgrundlage. Zusätzliche Konkretisierungen wie Intervallsemantik, technische Constraints und RRF-Startwerte sind als Vorschläge gekennzeichnet. Es behauptet keinen vollständigen Abgleich mit der fehlenden v1. Die Quelldateien selbst sind nicht im ZIP enthalten.

## Verbindlicher Ausgangspunkt

- `embeddinggemma` lokal; Revision/Digest, Laufzeit, Quantisierung und Ausgabedimension vor dem Lauf erfassen.
- Deterministische Fenster: höchstens 500 `cl100k_base`-Tokens, 100 Tokens Überlappung, Schrittweite 400.
- Mit dem tatsächlichen Modelltokenizer jede vollständige Embedding-Eingabe prüfen; kein stilles Abschneiden.
- PostgreSQL mit pgvector, Cosine-Distanz, fünf Chunks als finales Retrieval-Ergebnis.
- V1: Vektor-only. V2: Vektor + BM25 mit RRF. V3: Erweiterung um bestätigte Dokumentattribute und KG.
- Originaltext bleibt unverändert. Die ursprüngliche Benchmark-`doc_id` bleibt dauerhaft erhalten.
- `logical_doc_id` ist zunächst gleich `doc_id`; Zusammenführung nur mit belegter Versionsbeziehung.

## Reihenfolge und Zeitplan

| Schritt | Planquelle | Ergebnis |
|---|---|---|
| Baseline aufbauen/fertigstellen | Tabelle1, D8:D9, KW 41–42 | reproduzierbarer V1-Lauf |
| Datenmodell, Gültigkeit, Experiment und Metriken | D10, KW 43 | eingefrorene Konfiguration und Schema |
| Goldstandard und Extraktion | D11:D12, KW 44–45 | überprüfte Kandidaten und erste Messung |
| Gültigkeit, API, Agent, Deployment | D13:D14, KW 46–47 | integrierte Pipeline |
| KG und Feature Freeze | D15, KW 48 | V3 und eingefrorener Stand |
| Benchmark und Auswertung | D16:D17, KW 49–50 | Vergleich und Limitationen |
| Abgabe | A2 und D19 | 21. Dezember 2026, 12:00 Uhr |

Am Dokumentationsstand ist KW 43. Falls die Baseline noch nicht läuft, besteht gegenüber dem Plan eine Terminabweichung; ein Implementierungsstatus wurde hier nicht verifiziert. Der Zeitplan bezeichnet den KG als optional, die geprüfte Aufgabenstellung v2 hingegen als Kernfokus. Dies muss im Projektumfang geklärt werden; dieses Paket führt V3 einschliesslich KG.

## Schema anwenden

Für die implementierte CLI ist `uv run wipro init-db` der bevorzugte Einstieg;
er ergänzt das Schema um das Experimentmanifest. Der alternative manuelle
Schemaaufruf benötigt `psql`, eine leere Zieldatenbank, eine installierte
pgvector-Erweiterung sowie eine **vorher am lokalen Modell bestätigte** Dimension.
Er allein richtet das zusätzliche CLI-Manifest nicht ein.

```sh
psql "$DATABASE_URL" -v embedding_dim="$CONFIRMED_EMBEDDING_DIM" -f database/schema.sql
```

Ohne die Variable bricht das Skript ab. Es enthält bewusst keine erfundene BM25- oder AGE-Installationssyntax. Ein erneutes Ausführen über bestehende Tabellen ist keine Migration.

Vor dem ersten Import: Dimension und Modellformat prüfen, PostgreSQL-/Erweiterungsversionen festhalten, Unicode-Chunkgrenzen testen und Korpusstand einfrieren. Vor V2 ist die konkrete BM25-Implementierung mit Index- und Abfragesyntax zu bestätigen. Vor V3 sind Gültigkeitsregeln, Prüfprozess und Graphschema zu finalisieren.
