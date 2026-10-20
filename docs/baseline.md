# Baseline und Retrievalvarianten

## Gemeinsame Konfiguration

| Parameter | Festlegung |
|---|---|
| Ausführung | lokal / On-Premises |
| Embedding | `embeddinggemma`, genaue Revision und Dimension noch zu bestätigen |
| Chunking | deterministische Tokenfenster, maximal 500 Tokens |
| Überlappung | 100 Tokens, nominelle Schrittweite 400 |
| Chunking-Tokenizer | `cl100k_base`, Bibliotheksversion festhalten |
| Modell-Limitprüfung | eigener Modelltokenizer, vollständige Eingabe inklusive Zusätzen |
| Vektorsuche | PostgreSQL mit pgvector, Cosine-Distanz |
| Finales Retrieval | top-k = 5 Chunks |
| Quellen | ursprüngliche `doc_id`, `chunk_index`, Textpositionen |

Dies sind projektspezifische Startwerte, keine offiziellen Benchmark-Vorgaben. Modellwechsel und einheitliche Chunkgrössen müssen auch in den übrigen Architekturunterlagen nachgeführt werden.

## V1 – Vektor-only

V1 verwendet ausschliesslich semantische Ähnlichkeit zwischen Query- und Chunk-Embeddings. Die Speicherung zusätzlicher Metadaten ist erlaubt; deren Nutzung zur Auswahl oder Rangfolge ist ausgeschlossen. Keine Gültigkeitsfilter, Dokumentattribute, Graphkanten, BM25-Anteile oder Reranker.

Der erste Referenzlauf verwendet die exakte Suche ohne ANN-Index. Ein Queryvektor muss denselben Modellstand, dieselbe Dimension und die passende Queryformatierung verwenden wie die Dokumentvektoren.

```sql
-- $1 ist ein gebundener Queryvektor, kein interpolierter SQL-Text.
SELECT chunk_id, doc_id, chunk_index, chunk_text,
       1 - (embedding <=> $1::vector) AS cosine_similarity
FROM chunks
ORDER BY embedding <=> $1::vector ASC, chunk_id ASC
LIMIT 5;
```

`<=>` liefert Cosine-Distanz; die Ähnlichkeit ist `1 - Distanz`. Die Chunk-ID löst Ranggleichheit deterministisch auf. Nullvektoren werden bei der Ingestion abgelehnt. Operator und Suchverhalten: [pgvector-Dokumentation](https://github.com/pgvector/pgvector).

## Lexikalische Kontrollbaseline

BM25-only wird zusätzlich separat gemessen, damit der Nutzen der Fusion sichtbar wird. Es verwendet dieselben gespeicherten Chunktexte und IDs, benötigt aber keine Embeddings. `ts_rank`/`ts_rank_cd` werden nicht als BM25 ausgegeben. Eine konkrete BM25-Erweiterung und ihre Syntax sind noch nicht festgelegt.

## V2 – Vektor + BM25 mit RRF

Vektor- und BM25-Suche erzeugen getrennte Ranglisten auf demselben Korpus. Die Vereinigung erfolgt über `chunk_id`, nicht über Textähnlichkeit oder `logical_doc_id`.

```text
RRF(chunk) = Summe über Suchverfahren s von 1 / (c + Rang_s(chunk))
```

Ränge beginnen bei 1. Ein nicht vorhandener Treffer trägt 0 bei. Rohscores der beiden Verfahren werden nicht direkt addiert. Doppelte Chunk-IDs innerhalb einer Rangliste werden vor der Rangvergabe entfernt. Sortierung: RRF absteigend, bei Gleichstand Chunk-ID aufsteigend.

Neuer Startvorschlag: `c = 60`, gleiches Gewicht beider Listen, bis zu 50 Kandidaten pro Liste, nach Fusion fünf Chunks. Kandidatenzahl und Konstante werden auf Entwicklungsdaten geprüft und vor dem Test eingefroren. Top-k 5 ist die finale Ausgabe, nicht zwingend die Kandidatentiefe.

## V3 – Dokumentattribute + Knowledge Graph

V3 erweitert V2 um bestätigte Dokumentattribute und belegte Graphbeziehungen. Die erste Stufe nutzt Dokumentkennung, Version, Gültigkeit und Vorgängerbeziehungen; fachliche Entitäten folgen später.

Vorgeschlagener Ablauf:

1. Queryabsicht und ausdrücklich genanntes Referenzdatum erfassen.
2. Bestätigte Attribute zur Kandidatenauswahl nutzen; unbekannte Gültigkeit als unbekannt behandeln.
3. Vektor- und BM25-Ränge innerhalb der nach dokumentierter Regel zulässigen Kandidaten erzeugen.
4. Kandidaten entlang belegter Graphkanten erweitern. Hop-Limit, Kantenarten und Kandidatenlimit vorab festlegen.
5. Graphkandidaten auf dieselben Chunk-IDs zurückführen. Aufnahme und Rangfolge als eigene V3-Regel versionieren.
6. Höchstens fünf Chunks auswählen und das gemeinsame Antwort-Kontextbudget einhalten.

Die genaue Graphgewichtung ist offen. Bis sie festgelegt ist, ist V3 ein Architekturkonzept, keine vollständig spezifizierte Rankingimplementierung. Ungeprüfte GLiNER-Kandidaten dürfen weder harte Zeitfilter noch bestätigte Graphkanten erzeugen.

Bei ungeklärter Gültigkeit ist ein vorgeschlagener Fallback die ungefilterte Suche mit expliziter Unsicherheitskennzeichnung. Die Wahl und ihr Einfluss auf Fehler-/Abdeckungsraten sind zu protokollieren. Ohne Datum darf nicht stillschweigend das aktuelle Datum eingesetzt werden.

## Reproduzierbarkeit und Kontext

Alle Varianten teilen Korpusstand, Chunks, Evaluationsfragen und Antwortkonfiguration. Die gemeinsamen Vektorkomponenten teilen identische Embeddings. Die lexikalische Analyse darf eine abgeleitete Indexrepräsentation erzeugen; sie verändert den Originaltext nicht.

Das Kontextbudget wird mit dem Tokenizer des Antwortmodells gemessen. Titel, Quellenkennungen, Attribute und Graphfakten zählen mit. Reihenfolge und Kürzungspolitik müssen für alle Varianten feststehen; die tatsächlich übergebenen Texte werden protokolliert.

Ein späterer HNSW- oder IVFFlat-Lauf ist als ANN-Variante auszuweisen. Indexparameter, Suchparameter, Laufzeit und Recall gegenüber der exakten Suche sind zu dokumentieren.
