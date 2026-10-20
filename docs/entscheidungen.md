# Entscheidungen und offene Punkte

Stand: 20. Oktober 2026. Quellenlage und Einschränkung zum fehlenden PDF v1: [Projektkontext](projekt.md#quellenstatus).

## Festlegungen aus Nutzerauftrag und lesbarem Gespräch

| ID | Entscheidung | Konsequenz |
|---|---|---|
| E01 | `embeddinggemma` lokal | Einheitlicher Embedding-Raum für alle Vektorkomponenten; Modellidentität protokollieren |
| E02 | 500 Tokens, 100 Überlappung, `cl100k_base` | Einheitlicher Startwert für alle Dokumenttypen; deterministische Chunkfolge |
| E03 | Eingabelimit mit Modelltokenizer prüfen | Chunking-Tokenzahl ersetzt keine Modell-Limitprüfung; keine stille Trunkierung |
| E04 | PostgreSQL/pgvector, Cosine, top-k 5 | Top-k meint fünf Chunks; Distanz aufsteigend sortieren |
| E05 | V1 Vektor-only | Keine extrahierten Attribute, Zeitfilter, Graphbeziehungen oder Reranker |
| E06 | V2 Vektor + BM25, RRF | Ranglistenfusion über dieselben Chunk-IDs |
| E07 | V3 Dokumentattribute + KG | Bestätigte strukturierte Informationen ergänzen V2; Details und Ablationen dokumentieren |
| E08 | Originaltext unverändert speichern | Keine Bereinigung, Metadatenpräfixe oder Extraktionsresultate im gespeicherten Quelltext |
| E09 | `doc_id` = ursprüngliche Benchmark-ID | Dauerhaft stabil; Referenz für Ground Truth und Quellen |
| E10 | `logical_doc_id` zunächst = `doc_id` | Nur belegte Versionsbeziehungen rechtfertigen spätere Gruppierung |
| E11 | GLiNER-Ergebnisse als Kandidaten | Keine automatische Gleichsetzung eines Trefferwerts mit einer gesicherten Tatsache |

## Ergänzungen aus dem bisherigen Kontext

Die frühere Architektur nannte `bge-small-en-v1.5`. Der Wechsel zu embeddinggemma ist ein dokumentierter Technologieentscheid. Bestehende BGE-Embeddings sind neu zu berechnen; auch gleiche Dimensionen machen unterschiedliche Modelle nicht kompatibel.

PostgreSQL 18 mit JSONB, pgvector und Apache AGE ist die geplante Zielarchitektur. Das ist keine Zusage, dass beliebige Erweiterungsversionen zusammen funktionieren. Der frühere Abgleich berichtete einen PostgreSQL-16-Prototyp. Vor Umsetzung ist deshalb eine konkrete, getestete Versionskombination festzuschreiben.

Titel werden aus vorhandenen Benchmarkdaten übernommen. Die erste Extraktion konzentriert sich auf Dokumentkennung, Version, Gültigkeitsbeginn/-ende und Vorgängerverweise. Eine im Text genannte fremde Kennung identifiziert nicht automatisch das aktuelle Dokument. Personen, Organisationen, Produkte und Systeme folgen bei der fachlichen KG-Modellierung.

Ein vorhandener Loader mit internen UUIDs darf diese behalten, sofern eine explizite Zuordnung zur Benchmark-ID erhalten bleibt. Das vorgeschlagene neue Schema verwendet direkt die Benchmark-ID und setzt einen eingefrorenen, innerhalb dieses Imports eindeutig identifizierten Korpus voraus.

## Neue technische Konkretisierungen dieses Pakets

Diese Punkte machen die Dateien umsetzbar, sind aber keine behaupteten historischen Beschlüsse:

- Ein Korpusstand und eine Embedding-/Chunking-Konfiguration pro Datenbankinstanz beziehungsweise isoliertem Experimentbestand.
- Exakte Vektorsuche als erster Referenzlauf; ein ANN-Index wird später separat evaluiert.
- V3 wird als Erweiterung von V2 verglichen. Zusätzliche Ablationen isolieren Attribute und Graph.
- Zeichenpositionen sind nullbasiert, das Ende ist exklusiv; sie zählen Unicode-Codepoints.
- Gültigkeitsintervalle sind nach Normalisierung halboffen `[valid_from, valid_to)`. Ein im Original einschliessliches Enddatum wird nachvollziehbar auf den Folgetag umgerechnet.
- `NULL` bedeutet zunächst unbekannt, nicht automatisch unbegrenzt gültig. Ein gesonderter Status unterscheidet geprüfte offene Intervalle von ungeklärten Angaben.
- RRF-Startvorschlag: je 50 Kandidaten aus Vektor und BM25, gleiche Gewichte, Konstante 60, finale fünf Chunks. Vor Testauswertung festlegen.
- Das Schema schützt Quelltext und Quellenidentität gegen Updates und prüft, dass Chunktext exakt zur gespeicherten Quelltextspanne passt.

## Offene technische Punkte

| Punkt | Nötige Prüfung / Entscheidung | Vor |
|---|---|---|
| Embedding-Dimension | Tatsächliche lokale Ausgabe für Dokument und Query messen; gewählte Dimension festschreiben | Schema/Import |
| Modellidentität | Revision/Digest, Quantisierung, Laufzeit und Formatierung ermitteln | Embedding |
| Modelltokenizer und Limit | Dokument- und Queryeingaben inkl. Spezialtokens/Präfixe validieren; Trunkierung ausschliessen | Vollimport |
| Unicode-Fenstergrenzen | Exakte Rückabbildung von Tokenbytes zu Originalzeichen testen | Chunking |
| PostgreSQL/Erweiterungen | PostgreSQL 18, pgvector, BM25-Erweiterung und AGE gemeinsam testen | Deployment |
| BM25-Indexsyntax | Erweiterung und Version wählen; Schlüsselspalte, Textfelder, Index-DDL, Abfrage und Score-Richtung testen | V2 |
| BM25-Analyse | Tokenisierung, Sprache, Stemming, Stopwörter und Parameter protokollieren | V2 |
| AGE/Graphschema | Knoten, gerichtete Kanten, Provenienz, Synchronisierung und Abfrageform festlegen | V3 |
| Gültigkeitssemantik | Datumspräzision, offene Intervalle, Widersprüche, Referenzdatum und Fallback prüfen | V3 |
| GLiNER | Konkretes GLiNER-/GLiNER2-Modell, Labels, Revision und Schwellen auf Entwicklungsdaten wählen | Extraktion |
| Antwortmodell | Lokales Modell, Version, Prompt, Decoderparameter und Tokenbudget festlegen | Evaluation |
| Benchmark | Datensatz, Revision, Subset und belegbare Versions-/Gültigkeitsfälle bestimmen | Goldstandard |
| Aufgabenstellung v1 | Fehlende Datei beschaffen und Unterschiede zu v2 abgleichen | Abschluss der Quellenprüfung |
| Projektumfang KG | „Optional“ im Zeitplan versus Kernfokus in v2 abstimmen | Umfangsfreigabe |

Änderungen an Parametern erzeugen eine neue Konfigurationskennung und einen neuen Experimentstand. Testergebnisse dürfen keine nachträgliche Parameterauswahl steuern.
