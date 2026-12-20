# Projektkontext und Quellen

Projektteam: Cyrill Ettlin und Bruno Ricardo Milagre

Stand: 14. Dezember 2026 · V1, V2 und V3 implementiert, Hauptmessung durchgeführt (E51), Ablationen V3-T (E52, E58) und V3-G (E53) gemessen, Antwortbewertung der Hauptmessung (E57) und der Ablationen (E59) abgeschlossen; Latenz beschreibend ausgewertet (E60), Abgleich mit der Aufgabenstellung v1 (E61)

## Umsetzung V1

Die erste Implementierung liegt in `src/wipro/`. Sie importiert Originaltexte,
erzeugt 500/100-Chunks, prüft lokale Embeddings und sucht die fünf nächsten
Chunks mit pgvector. Startanleitung: [docs/v1-start.md](v1-start.md).
Tests liegen in `tests/`; Abhängigkeiten sind in `uv.lock` festgeschrieben.
Der EnterpriseRAG-Downloader ist implementiert; Details stehen in der [Benchmark-Anleitung](benchmark.md). Die gemeinsame Antwortgenerierung für alle Varianten ist implementiert (`src/wipro/answer_generation.py`, E26) und auf den Redwood-Entwicklungsfragen gelaufen ([V3-Entwicklung](v3-entwicklung.md)); die Hauptmessung ist durchgeführt (E51, [Ablauf](evaluation.md#hauptmessung-ablauf-02122026)).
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
3. **Aufgabenstellung.** Bis 14.12.2026 war `Aufgabenstellung_WIPRO_Ettlin Cyrill, Ricardo Milagre Bruno v1.pdf` nicht zugänglich; gelesen war nur eine als „v2“ geführte Fassung (2 Seiten: Dokument- und Graphdatenbank als Kernfokus, Vektorsuche ergänzend, Vergleich der Extraktionsverfahren, Qualität, Latenz und Pflegbarkeit). Laut Arbeitsjournal ist diese Fassung der am 20.09.2026 finalisierte und am 24.09. abgegebene Entwurf (`Aufgabenstellung.pdf` im WIPRO-Ordner). Die v1 (3 Seiten, Datei vom 30.09.2026) ist die danach erhaltene, ausführlichere Aufgabenstellung und seit E61 die Grundlage; Abgleich siehe [unten](#abgleich-mit-der-aufgabenstellung-v1).
4. **`Zeitplan.xlsx`**, Blatt `Tabelle1`, wurde gelesen; die Kopie im WIPRO-Ordner ist massgebend und seit 14.12.2026 um die Spalte „Ist-Stand“ ergänzt.
5. Der verwandte Chat **„WIPRO-Baseline abgleichen“**, ID `01a159ba-6eef-77b1-840c-828ad5ec9838`, ergänzt nachvollziehbare Angaben zu früherer Architektur und Dokumentidentität. Diese sind Gesprächskontext, keine zusätzliche Primärquelle.

Die Konzeptaktualisierung vom 21. Oktober 2026 folgt der ausdrücklichen Nutzerfestlegung und dem nun gelesenen letzten Gesprächsstand. Die früheren Quellenprüfungen oben bleiben als Herkunftsnachweis erhalten.

Der Bericht wird ausserhalb dieses Codeordners gepflegt; eine lokale LaTeX-Vorlage ist nicht erforderlich.

Das Paket ist eine konsolidierte Arbeitsgrundlage. Zusätzliche Konkretisierungen wie Intervallsemantik, technische Constraints und RRF-Startwerte sind als Vorschläge gekennzeichnet. Es behauptet keinen vollständigen Abgleich mit der fehlenden v1. Die Quelldateien selbst sind nicht im ZIP enthalten.

## Abgleich mit der Aufgabenstellung v1

Abgleich vom 14.12.2026 (E61). Belegt heisst: im Repository, in den E-Einträgen, im Arbeitsjournal oder im
Bericht (Stand 14.12.2026, ausserhalb dieses Ordners; Kapitelnummern des Berichts in Klammern) nachweisbar.
Der Bericht prüft die eigenen 23 Anforderungen in Abschnitt 5.12; diese Tabelle prüft die Aufgabenstellung selbst.

| Anforderung der v1 | Stand | Beleg |
|---|---|---|
| Forschungsfrage: Auswahl fachlich und zeitlich gültiger Dokumente und quellenbasierte Antworten, V3 gegen rein vektorbasiertes RAG unter gleichen On-Premises-Bedingungen | erfüllt | Hauptmessung V1/V2/V3 mit gleicher Antwortkonfiguration (E26, E50, E51), Antwortbewertung (E57) |
| Dokumentdatenbank (Prio 1), Business Documents als JSON, automatisierte Extraktion möglichst vieler Properties | erfüllt | JSONB in PostgreSQL mit bestätigten Attributen (E19, E41), Extraktion des Gesamtkorpus (E39, E40) |
| Einfache API für einen Such-Agenten | erfüllt | `wipro serve` ([API](api.md)) |
| Graphdatenbank (Prio 2), Business Entities mit Documents verknüpft, Gültigkeit und Aktualität von Versionen | erfüllt | Apache AGE (E13, E20, E38), Versionskanten und Geltungsbereich (E44, E45, E48), Vertragsfamilien (E47) |
| Vektordatenbank (Prio 3) als Baseline zusammen mit BM25 | erfüllt | V1 Vektor, V2 Vektor + BM25 mit RRF (E05, E06, E14) |
| Idealerweise eine einzelne, erweiterbare Datenbankplattform | erfüllt | Ein PostgreSQL-18-Container mit pgvector, pg_search, AGE, pg_cron (E15, E55) |
| Unstrukturierte Quellen wie Dokumente, E-Mails und weitere Daten | erfüllt | EnterpriseRAG-Korpus mit Verträgen, Mails, Chats, Tickets, Meetings, Wiki, CRM (E24, E39) |
| Auswirkung der Verknüpfung auf Antwortqualität | erfüllt | Antwortbewertung der Hauptmessung (E57) und der Ablationen V3-T/V3-G (E59) |
| Auswirkung auf den Pflegeaufwand | teilweise | Bericht 6.6: Aufwand je Szenario (neues Dokument, neue Version, Attributkorrektur, neues Embedding- oder Extraktionsmodell) aus dem Aufbau des Bestands und Prüfläufen an einer Kopie; Pflege im Betrieb automatisiert ([Pflege](pflege.md), E55). Eine eigene Messung menschlicher Arbeitszeit nach E27 gibt es nicht, weil der Bestand nicht wächst |
| Resultat Datenmodell und begründete Architekturspezifikation | erfüllt | Bericht 3.2–3.4 (Architekturvarianten, Datenfluss, Datenmodell), 5.2–5.3 (Systemarchitektur, umgesetztes Datenmodell), Anhang 8.4; E19/E20/E38 |
| Resultat reproduzierbare End-to-End-Pipeline | erfüllt | [Reproduktion](reproduktion.md), eingefrorene Konfigurationen (E50, E51) |
| Resultat quantitativer Performance-Vergleich mit der Vektor-Baseline | erfüllt | [Evaluation](evaluation.md), Latenz beschreibend (E60) |
| Vorgehen 1: Anforderungskatalog | erfüllt | Bericht 5.1 (23 Anforderungen), Abgleich in 5.12 |
| Vorgehen 2: State of the Art, NER gegen LLM/SLM | erfüllt | Bericht Kapitel 2 mit Gap-Analyse (2.7); TF1-Vergleich GLiNER gegen Gemma 4 E4B und Qwen3 4B (Bericht 6.1, E36, E37) |
| Vorgehen 3: automatisierte Strukturierung, JSON, Knowledge Graph mit Gültigkeitsprüfung | erfüllt | E19–E22, E41–E48 |
| Vorgehen 4: öffentlicher Enterprise-RAG-Benchmark, Abfragequalität, Latenz, Pflegbarkeit | erfüllt, Pflegbarkeit qualitativ (siehe oben) | EnterpriseRAG-Bench ([Benchmark](benchmark.md), Phase `erag` in E51) |
| Empfehlung DocumentDB für Business Documents | abweichend | Umgesetzt mit JSONB direkt in PostgreSQL (E07, E19). Eine Begründung gegen DocumentDB steht weder im Repository noch im Bericht; im Bericht ergänzen (naheliegend in 3.2 „Multi-Model in PostgreSQL“) |
| Empfehlung Apache AGE | erfüllt | E13 |
| Empfehlung GLiNER2 | erfüllt | TF1-Vergleich (E36, E37) |
| Empfehlung Granite 3B/8B als SLM | abweichend | Eingesetzt `gemma4:e4b` (E30, E37, E50), als zweites SLM Qwen3-4B im Extraktionsvergleich. Granite wurde nicht geprüft und im Bericht nicht erwähnt; die Begründung der Modellwahl ist dort zu ergänzen (3.5 oder 4.3) |
| Empfehlung EnterpriseRAG-Bench | erfüllt | E24, [Benchmark](benchmark.md) |

Gegenüber dem Entwurf vom 20.09. neu in der v1: die Prioritäten, die ausformulierte Forschungsfrage,
die API für einen Such-Agenten, BM25 als Teil der Baseline, die erwarteten Resultate, der
Anforderungskatalog und die empfohlenen Ressourcen. Der Entwurf liess offen, ob eine oder mehrere
Plattformen; die v1 nennt eine einzelne, erweiterbare Plattform als Ideal. Keine Anforderung der v1
widerspricht dem umgesetzten Stand.

## Verbindlicher Ausgangspunkt

- `embeddinggemma` lokal; Revision/Digest, Laufzeit, Quantisierung und Ausgabedimension vor dem Lauf erfassen.
- Deterministische Fenster: höchstens 500 `cl100k_base`-Tokens, 100 Tokens Überlappung, Schrittweite 400.
- Mit dem tatsächlichen Modelltokenizer jede vollständige Embedding-Eingabe prüfen; kein stilles Abschneiden.
- PostgreSQL mit pgvector, Cosine-Distanz, fünf Chunks als finales Retrieval-Ergebnis.
- V1: reine Vektorsuche mit pgvector als Hauptbaseline. V2: BM25 + Vektorsuche mit RRF als ergänzende starke Baseline. V3: strukturierte Dokumentattribute aus JSONB + Apache AGE + Vektorsuche als untersuchter Ansatz. Der primäre wissenschaftliche Vergleich ist V1 vs V3; V2 wird ergänzend ausgewertet.
- ~~GLiNER v2.5 beziehungsweise GLiNER2 extrahiert Entitäten/Dokumentattribute; GLiREL extrahiert Relationen. SLM ist der TF1-Vergleich auf einer geeigneten manuell annotierten Stichprobe.~~ Abgelöst durch E37: Nach dem TF1-Vergleich extrahiert das SLM `gemma4:e4b` Entitäten, Attribute und Relationen; GLiNER bleibt als Vergleich dokumentiert.
- Apache AGE ist der physische Knowledge-Graph-Speicher; keine zusätzlichen relationalen Knoten-/Kantentabellen als Zielarchitektur.
- Alle Varianten liefern Text-Chunks mit stabilen `doc_id`/`chunk_id` als Kontext.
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

Planstand vom 21. Oktober 2026 (KW 43), historisch belassen; aktueller Stand oben und in den [Entscheidungen](entscheidungen.md). Der V1-Kern ist implementiert; ein echter Modell- und Benchmarklauf bleibt nachzuweisen. Apache AGE ist für V3 verbindlich. Die ältere Kennzeichnung des KG als optional im Zeitplan ist überholt und in der Zeitplandatei nachzuführen. In KW 44–45 sind GLiNER v2.5 beziehungsweise GLiNER2 und GLiREL sowie der SLM-Vergleich für TF1 auf einer geeigneten annotierten Stichprobe vorgesehen. In KW 49–50 erfolgt primär V1 vs V3; V2 wird ergänzend ausgewertet.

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

Vor dem ersten Import: Dimension und Modellformat prüfen, PostgreSQL-/Erweiterungsversionen festhalten, Unicode-Chunkgrenzen testen und Korpusstand einfrieren. Die BM25-Implementierung für V2 ist mit `pg_search` 0.26.3 festgelegt und getestet ([V2 starten](v2-start.md)). Vor V3 sind Gültigkeitsregeln, Prüfprozess und Graphschema zu finalisieren.
