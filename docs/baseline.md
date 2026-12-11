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

V3 nutzt bestätigte Dokumentattribute aus JSONB und belegte Beziehungen in Apache AGE zur Kandidatenauswahl; anschliessend erfolgt die semantische Vektorsuche mit pgvector. Die Bestätigung erfordert Beleg, richtige Bedeutung und Zuordnung sowie Konsistenz gemäss [E18](ingestion.md#bestätigung-extrahierter-attribute). BM25 und RRF gehören ausschliesslich zu V2. Die bestehenden typisierten Versions- und Gültigkeitsfelder in `documents` dienen als konsistent gepflegte Projektionen der geprüften Attribute.

Geplanter Ablauf:

1. Die natürlichsprachliche Frage mit einem lokalen SLM strukturiert interpretieren; Entitäten, gesuchten Sachverhalt, Frageabsicht und zeitliche Rollen anschliessend regelbasiert prüfen und zuordnen (E17).
2. Mit bestätigten JSONB-Attributen fachlich und zeitlich passende Dokumente und Geltungsbereiche auswählen; unbekannte Gültigkeit als unbekannt behandeln. Teiländerungen rechtfertigen keinen pauschalen Ausschluss des gesamten Dokuments (E19).
3. Mit Apache AGE die festgelegten Beziehungen gezielt verfolgen; die Entwicklungskonfiguration begrenzt Wege auf drei Kanten vom jeweiligen Startknoten (E21). Auch über den Graph hinzugefügte Dokumente müssen dieselben anwendbaren fachlichen und zeitlichen Bedingungen erfüllen.
4. Graphbelege über stabile `doc_id` und `chunk_id` auf die gespeicherten Text-Chunks zurückführen und Kandidaten deduplizieren.
5. Innerhalb der zugelassenen Kandidaten mit denselben Embeddings und derselben Cosine-Sortierung wie V1 suchen; Gleichstände über `chunk_id` auflösen.
6. Höchstens fünf Text-Chunks als Kontext liefern und das gemeinsame Kontextbudget einhalten. Graphtripel ersetzen keine Textbelege.

Die technische Entitätsauflösung und die endgültige Suchkonfiguration sind auf Entwicklungsfällen zu prüfen und vor der Hauptmessung festzulegen. Ungeprüfte Extraktionskandidaten dürfen weder harte Zeitfilter noch bestätigte Graphkanten erzeugen. JSONB-Import und AGE-Synchronisierung sind implementiert; das V3-Retrieval steht noch aus.

### Graphsuche und Kandidatenauswahl

Festlegung vom 08.11.2026 (E21): Die Graphsuche beginnt beim konkretesten
eindeutig erkannten Gegenstand, beispielsweise einer Vertragskennung. Andernfalls
verwendet sie bestätigte Zuordnungen zu Kunde, Produkt oder Standort. Eine
gemeinsame Organisation allein rechtfertigt nicht die Übernahme beliebiger
weiterer Verträge; Rollen, Sachbezug und andere anwendbare Einschränkungen
bleiben wirksam.

| Beziehung | Aufgabe bei der Suche |
|---|---|
| `DESCRIBES` | Dokumente zum gesuchten fachlichen Gegenstand finden |
| `HAS_PARTY` | Verträge anhand der gefragten Partei und ihrer belegten Rolle eingrenzen |
| `AMENDS`, `SUPERSEDES` | Zugehörige Änderungen und Ablösungen erschliessen; anschliessend Zeit und Geltungsbereich prüfen |
| `REFERENCES` | Ergänzende Dokumente berücksichtigen, soweit der Verweis für den gesuchten Sachverhalt relevant ist |
| `MENTIONS` | Dokumente mit belegten Erwähnungen der gesuchten Entität erschliessen; daraus keine Vertragsrolle oder Gültigkeit ableiten |
| `HAS_PRODUCT` | Verträge mit einer belegten Zuordnung zum gesuchten Produkt finden |
| `APPLIES_TO` | Dokumente und einzelne Regelungen dem gesuchten Pool, Standort oder Service zuordnen; Bedingungen, Zeit und Geltungsbereich berücksichtigen |

Die drei ergänzten Typen sind in E38 definiert. Die separate
[Relationsextraktion und AGE-Synchronisierung](graph-erstellung.md) unterstützt
alle acht Typen. Die Qualität der Regeln und die Verwendung im Retrieval sind
noch zu prüfen beziehungsweise umzusetzen.

Eine Abfrage darf gespeicherte Kanten in beiden Richtungen verfolgen. Die
fachliche Richtung und Bedeutung der Beziehung bleiben dabei erhalten; eine
rückwärts durchlaufene Ablösung erzeugt keine umgekehrte Ablösungsbehauptung.

Die Entwicklungskonfiguration erlaubt höchstens drei aufeinanderfolgende Kanten
vom jeweiligen Startknoten, beispielsweise Organisation → Vertrag →
Vertragsdokument → Nachtrag. Diese Grenze ist eine Projektentscheidung für die
vorgesehenen flachen Beziehungen, kein nachgewiesenes Optimum. Ihre Eignung wird
auf Entwicklungsfällen geprüft und vor der Hauptmessung endgültig eingefroren.
Erreichte Suchgrenzen werden protokolliert. Nicht erreichte Dokumente gelten
dadurch nicht automatisch als ungültig; das Rückfallverhalten aus E16 bleibt
anwendbar.

Gefundene Dokumente werden dedupliziert und anhand bestätigter fachlicher und
zeitlicher Bedingungen für den jeweiligen Geltungsbereich geprüft. Innerhalb
der weiterhin zulässigen Kandidaten rankt dieselbe Cosine-Suche wie bei V1
höchstens fünf finale Chunks. Der Graph erschliesst Zusammenhänge und Quellen;
er ersetzt die Vektorrangfolge nicht.

Zunächst gibt es keine zusätzliche Begrenzung der Dokumentanzahl. Sollte sie
aufgrund der Entwicklungsfälle technisch erforderlich sein, werden Auswahlregel
und Grenze vor der Hauptmessung festgelegt und dokumentiert. Die zugehörigen
Laufzeitkosten gehören zur V3-Messung.

### Gemischte Chunks und Teiländerungen

Festlegung vom 08.11.2026 (E22): Ein Chunk kann weiterhin gültige und bereits
abgelöste Aussagen enthalten. Seine Verwendung richtet sich nach dem gefragten
Sachverhalt und dem belegten Geltungsbereich der Änderung.

Beispiel: Ein ursprünglicher Chunk nennt einen Preis von CHF 100 pro GPU und
eine Kapazität von 128 GPUs. Ein Nachtrag erhöht ausschliesslich die Kapazität
auf 256 GPUs; der Preis bleibt unverändert.

| Frage | Verwendung der ursprünglichen Quelle |
|---|---|
| Welcher Preis gilt? | Als Beleg für die unveränderte Preisregelung weiterhin zulässig |
| Welche Kapazität gilt nach der Änderung? | Die alte Kapazitätsangabe stützt den aktuellen Wert nicht; die neue Regelung ist massgeblich |
| Welcher Preis und welche Kapazität gelten? | Ursprünglicher Vertrag und Nachtrag können gemeinsam benötigt werden |

Die gespeicherten Chunks bleiben unverändert. V3 schreibt keine Aussagen um
und entfernt keine einzelnen abgelösten Sätze. Eine abgelöste Aussage macht
andere Aussagen im selben Chunk nicht automatisch ungültig. Gemeinsame Regeln
für Kontextbudget und eine gegebenenfalls nötige Kürzung gelten weiterhin
identisch für alle Varianten; es gibt keine V3-spezifische Textbereinigung.

Benötigte Dokumente gelangen in die Kandidatenauswahl. Die finale Auswahl bleibt
bei höchstens fünf Chunks nach der festgelegten Cosine-Rangfolge. Es ist damit
nicht garantiert, dass alle für eine zusammengesetzte Frage benötigten Belege
im finalen Kontext liegen. Fehlt ein notwendiger Textbeleg, dürfen interne
Graphinformationen ihn nicht als zusätzliche Antwortfakten ersetzen; es gelten
die gemeinsamen Antwortvorgaben aus E16.

Die projektspezifische Bewertung berücksichtigt den Geltungsbereich und die
Stützung des gefragten Werts durch den zitierten Beleg. Ein Dokument wird nicht
pauschal für sämtliche Aussagen als gültig oder ungültig behandelt. Die genaue
Bewertungsregel wird vor der Hauptmessung festgelegt; die ursprünglichen
Benchmark-Relevanzlabels werden dadurch nicht verändert.

### Anfrageinterpretation

Festlegung vom 08.11.2026 (E17): V3 verarbeitet eine natürlichsprachliche Frage
mit einem einzelnen lokalen SLM-Aufruf und festem, eigenem Interpretationsprompt.
Verwendet wird dasselbe generative lokale Sprachmodell wie bei der späteren
Antwortgenerierung. Gemma 4 ist seit dem 09.11.2026 als Modellfamilie vorläufig
vorgesehen; Variante, Revision, Quantisierung und Runtime werden später
gemeinsam mit der Messumgebung festgelegt.
GLiNER/GLiREL bleiben für die Dokumentaufbereitung vorgesehen. Die
Anfrageinterpretation gewinnt Suchbedingungen, keine fachliche Antwort.

Das SLM erhält ausschliesslich den ursprünglichen Fragetext, das gemeinsam
verfügbare Referenzdatum und die Beschreibung der erlaubten Ausgabefelder:

| Angabe | Bedeutung |
|---|---|
| Entitätsnennungen | Namen oder Kennungen der betroffenen Kunden, Verträge, Produkte oder anderen Business Entities |
| Fachliche Eingrenzung | Genannter Standort, Produktbezug oder sonstiger Geltungsbereich |
| Gesuchter Sachverhalt | Beispielsweise Kapazität, Preis oder Vertragslaufzeit |
| Frageabsicht | Beispielsweise Fakt, gültiger Wert oder Widerspruch; nicht eindeutig bestimmbare Absicht bleibt unklar |
| Zeitbezug | Genannte Zeitangaben mit ihrer Rolle und Genauigkeit |
| Mehrdeutigkeit | Fehlende oder nicht eindeutig interpretierbare Angaben |

Nicht erkennbare Angaben bleiben leer beziehungsweise als unklar gekennzeichnet.
Das SLM bekommt keine Referenzantworten, Gold-Dokumentkennungen oder
Muss-/Darf-nicht-Labels. Es erzeugt keine ausführbaren SQL- oder Cypher-Abfragen.

Vor der Verwendung werden die Ergebnisse regelbasiert geprüft:

1. Namen, Kennungen und ausdrückliche Zeitangaben müssen auf den Fragetext
   zurückführbar sein. Ein aus dem Laufkontext übernommenes Referenzdatum wird
   mit dieser gesonderten Herkunft protokolliert.
2. Datumsangaben werden unter Erhalt ihrer Genauigkeit normalisiert. Eine
   Monatsangabe darf nicht stillschweigend als exakter einzelner Tag gelten.
3. Entitätsnennungen werden gegen gespeicherte Kennungen, Namen und belegte
   Schreibvarianten aufgelöst. Mehrdeutige Zuordnungen bleiben erhalten; blosse
   Namensähnlichkeit rechtfertigt keinen harten Ausschluss anderer Dokumente.
4. Unvollständige oder ungültige Ausgaben aktivieren das festgelegte
   Rückfallverhalten (E16). Nur geprüfte Suchbedingungen dürfen Filter auslösen.
   Technische Ausfälle bleiben separat als Fehler ausgewiesen.

Bei zeitlichen Fragen werden Beurteilungszeitpunkt und gesuchter
Gültigkeitszeitpunkt unterschieden. Bei «Welche Kapazität ist am 1. Juni bereits
für August vereinbart?» begrenzt der erste Zeitpunkt die damals bekannten
beziehungsweise abgeschlossenen Vereinbarungen; August bezeichnet den
gesuchten Gültigkeitszeitraum. Bei einer historischen Frage können die
Zeitpunkte zusammenfallen. Fehlende Rollen werden nicht als belegt erfunden.

V1 und V2 erhalten die ursprüngliche Frage und dieselbe verfügbare
Referenzdatumsinformation. Die strukturierte Interpretation wird ausschliesslich
von V3 verwendet. Laufzeit, strukturierte Ausgabe, Prüfung, Entitätszuordnung
und mögliche Rückfallauslöser werden protokolliert. Modellrevision, Prompt,
Ausgabeschema und Generierungsparameter werden vor der Hauptmessung festgelegt.
Umgesetzt mit `gemma4:e4b` (dasselbe Modell wie für die Antworten, E17, E50); Prompt,
Ausgabeschema und Zuordnungsregeln stehen in [V3-Retrieval](v3-retrieval.md#1-anfrageinterpretation-e17)
und sind mit der Hauptmessung eingefroren (E51).

### Unsicherheit, Widersprüche und Rückfallverhalten

Festlegung vom 08.11.2026 (E16): Ein harter Ausschluss benötigt bestätigte,
für den gefragten Sachverhalt relevante Angaben. Fehlende oder ungeklärte
Attribute gelten als unbekannt und rechtfertigen keinen Ausschluss.

Reichen Attribute oder Graphbeziehungen nicht für eine verlässliche Eingrenzung,
wird die Vektorsuche auf den weiterhin zulässigen Dokumenten verwendet.
Bereits belegte fachliche oder zeitliche Ausschlüsse bleiben dabei wirksam.
Auch ein leeres Ergebnis hebt diese Ausschlüsse nicht auf. Ungeprüfte
Extraktionskandidaten bleiben ausserhalb harter Filter und bestätigter Kanten.

Bei mehrdeutiger Entität oder Zeitangabe wird keine eindeutige Zuordnung
erzwungen. Plausible Kandidaten bleiben erhalten; ist die Mehrdeutigkeit für
die Antwort entscheidend, sind Rückfrage beziehungsweise begründete Enthaltung
vorgesehen. Ohne Datum darf nicht stillschweigend das Ausführungsdatum gelten.
Ein festgelegtes Referenzdatum muss für alle Varianten gleich verfügbar sein.

Widersprüche werden nur durch belegte Vorrang- oder Ablösungsregeln aufgelöst.
Ein neueres Datum genügt nicht. Der Ausschluss bezieht sich auf die Frage und
den betroffenen Geltungsbereich: Eine fehlerhafte Rechnung kann als Beleg für
eine Konfliktfrage benötigt werden, obwohl sie keinen gültigen Vertragspreis
stützt.

Die Antwort kann belegt, mit ausdrücklich benannter Unsicherheit oder als
begründete Enthaltung erfolgen. Reicht der Textkontext nicht aus, darf keine
fachliche Antwort behauptet werden. Die entsprechende Antwortanweisung und
Kontextzusammenstellung gelten identisch für V1, V2 und V3. Interne Attribute
oder Prüfstatus werden nicht als zusätzliche V3-Antwortfakten übergeben.

V3 protokolliert Auswahl, Ausschlussgründe, Belege und Rückfallauslöser.
Technische Ausfälle werden separat erfasst und gelten nicht als fachlich
unbeantwortbare Fragen. Die Bewertung von Abdeckung, Fehlern und berechtigten
Enthaltungen wird im Evaluationsdesign festgelegt.

## Reproduzierbarkeit und Kontext

Alle Varianten teilen Korpusstand, Chunks, Evaluationsfragen und Antwortkonfiguration. Die gemeinsamen Vektorkomponenten teilen identische Embeddings. Die lexikalische Analyse darf eine abgeleitete Indexrepräsentation erzeugen; sie verändert den Originaltext nicht.

Das Kontextbudget wird mit dem Tokenizer des Antwortmodells gemessen. Alle Varianten liefern Text-Chunks mit Quellenkennungen. Titel und Quellenkennungen zählen zum Budget; zusätzliche Attribute oder Graphtripel werden nicht als exklusiver Antwortkontext für V3 angehängt. Reihenfolge und Kürzungspolitik müssen für alle Varianten feststehen; die tatsächlich übergebenen Texte werden protokolliert.

Ein späterer HNSW- oder IVFFlat-Lauf ist als ANN-Variante auszuweisen. Indexparameter, Suchparameter, Laufzeit und Recall gegenüber der exakten Suche sind zu dokumentieren.
