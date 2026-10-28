# Baseline und Retrievalvarianten

V1: reine Vektorsuche mit pgvector als Hauptbaseline. V2: BM25 + Vektorsuche mit RRF als ergänzende starke Baseline. V3: strukturierte Dokumentattribute aus JSONB + Apache AGE + Vektorsuche als untersuchter Ansatz. Der primäre wissenschaftliche Vergleich ist V1 vs V3; V2 wird ergänzend ausgewertet.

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

## V1 – Reine Vektorsuche als Hauptbaseline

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

BM25-only kann optional zusätzlich separat gemessen werden, damit der Nutzen der Fusion sichtbar wird. Es verwendet dieselben gespeicherten Chunktexte und IDs, benötigt aber keine Embeddings. `ts_rank`/`ts_rank_cd` werden nicht als BM25 ausgegeben. Implementiert als `wipro evaluate --variant bm25` mit ParadeDB `pg_search` 0.26.3; Analyse und Syntax: [V2 starten](v2-start.md).

## V2 – Vektor + BM25 mit RRF als ergänzende starke Baseline

Vektor- und BM25-Suche erzeugen getrennte Ranglisten auf demselben Korpus. Die Vereinigung erfolgt über `chunk_id`, nicht über Textähnlichkeit oder `logical_doc_id`.

```text
RRF(chunk) = Summe über Suchverfahren s von 1 / (c + Rang_s(chunk))
```

Ränge beginnen bei 1. Ein nicht vorhandener Treffer trägt 0 bei. Rohscores der beiden Verfahren werden nicht direkt addiert. Doppelte Chunk-IDs innerhalb einer Rangliste werden vor der Rangvergabe entfernt. Sortierung: RRF absteigend, bei Gleichstand Chunk-ID aufsteigend.

Festgelegt und implementiert (28.10.2026): `c = 60`, gleiches Gewicht beider Listen, je 50 Kandidaten, nach Fusion fünf Chunks. Die Vektorliste ist die exakte V1-Cosine-Suche, die BM25-Liste stammt aus `pg_search` (englische Analyse, k1 = 1.2, b = 0.75). Die Werte wurden nicht auf Testfragen optimiert; ein späteres Tuning nur auf separaten Entwicklungsfragen und mit neuer Konfigurationskennung. Top-k 5 ist die finale Ausgabe, nicht die Kandidatentiefe. Details, Ausgabeformat und Grenzen: [V2 starten](v2-start.md).

```sql
-- BM25-Kandidaten; $1 ist der gebundene Fragetext.
SELECT chunk_id, doc_id, pdb.score(chunk_id) AS bm25_score
FROM chunks
WHERE chunk_text ||| $1
ORDER BY pdb.score(chunk_id) DESC, chunk_id COLLATE "C"
LIMIT 50;
```

## V3 – JSONB + Apache AGE + Vektorsuche

V3 nutzt bestätigte Dokumentattribute aus JSONB und belegte Beziehungen in Apache AGE zur Kandidatenauswahl; anschliessend erfolgt die semantische Vektorsuche mit pgvector. BM25 und RRF gehören ausschliesslich zu V2. Die bestehenden typisierten Versions- und Gültigkeitsfelder in `documents` dienen als konsistent gepflegte Projektionen der geprüften Attribute.

Geplanter Ablauf:

1. Queryabsicht, relevante Entitäten, fachliche Einschränkungen und ein ausdrücklich genanntes Referenzdatum bestimmen.
2. Mit bestätigten JSONB-Attributen fachlich und zeitlich geeignete Dokumentversionen auswählen; unbekannte Gültigkeit als unbekannt behandeln.
3. Mit Apache AGE belegte Beziehungen zwischen Dokumenten und Business Entities verfolgen. Hop-Limit, Kantenarten und Kandidatenlimit vor dem Test festlegen. Auch über den Graph hinzugefügte Dokumente müssen dieselben fachlichen und zeitlichen Bedingungen erfüllen.
4. Graphbelege über stabile `doc_id` und `chunk_id` auf die gespeicherten Text-Chunks zurückführen und Kandidaten deduplizieren.
5. Innerhalb der zugelassenen Kandidaten mit denselben Embeddings und derselben Cosine-Sortierung wie V1 suchen; Gleichstände über `chunk_id` auflösen.
6. Höchstens fünf Text-Chunks als Kontext liefern und das gemeinsame Kontextbudget einhalten. Graphtripel ersetzen keine Textbelege.

Die Regeln zur Kandidatenbildung, Entity-Zuordnung und zum Fallback sind vor dem Test zu spezifizieren. Ungeprüfte GLiNER-/GLiREL-Kandidaten dürfen weder harte Zeitfilter noch bestätigte Graphkanten erzeugen. V3 ist geplant, noch nicht implementiert.

Bei ungeklärter Gültigkeit ist ein vorgeschlagener Fallback die ungefilterte Vektorsuche mit expliziter Unsicherheitskennzeichnung im Laufprotokoll. Auslöser und Einfluss auf Fehler-/Abdeckungsraten sind zu protokollieren. Ohne Datum darf nicht stillschweigend das aktuelle Datum eingesetzt werden; gegebenenfalls ist ein vorab festgelegtes Referenzdatum des Testfalls zu verwenden.

## Reproduzierbarkeit und Kontext

Alle Varianten teilen Korpusstand, Chunks, Evaluationsfragen und Antwortkonfiguration. Die gemeinsamen Vektorkomponenten teilen identische Embeddings. Die lexikalische Analyse darf eine abgeleitete Indexrepräsentation erzeugen; sie verändert den Originaltext nicht.

Das Kontextbudget wird mit dem Tokenizer des Antwortmodells gemessen. Alle Varianten liefern Text-Chunks mit Quellenkennungen. Titel und Quellenkennungen zählen zum Budget; zusätzliche Attribute oder Graphtripel werden nicht als exklusiver Antwortkontext für V3 angehängt. Reihenfolge und Kürzungspolitik müssen für alle Varianten feststehen; die tatsächlich übergebenen Texte werden protokolliert.

Ein späterer HNSW- oder IVFFlat-Lauf ist als ANN-Variante auszuweisen. Indexparameter, Suchparameter, Laufzeit und Recall gegenüber der exakten Suche sind zu dokumentieren.
