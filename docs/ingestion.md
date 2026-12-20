# Ingestion und Informationsextraktion

## 1. Korpus und Provenienz

Datensatzname, Release/Revision, Subset, Quelldatei-Hashes und Importcodeversion vor dem Import festhalten. Eine Datenbankinstanz enthält im vorliegenden Schema einen eingefrorenen Korpus- und Konfigurationsstand.

`doc_id` ist die ursprüngliche Benchmark-ID. Sie wird nicht durch eine extrahierte Vertragsnummer ersetzt. `logical_doc_id` wird beim Erstimport identisch gesetzt. Nur dokumentierte Versionsbeziehungen erlauben eine spätere Gruppierung; Evaluation und Quellenangaben verwenden weiterhin `doc_id`.

Bei identischer ID und identischem Text ist ein Wiederholungsimport idempotent zu behandeln. Bei gleicher ID und anderem Text bricht der Import ab. Ein veränderter Korpus wird in einem neuen Experimentbestand abgelegt. Bei mehreren Datensätzen mit kollidierenden IDs ist eine Schemaerweiterung mit separatem Dataset-Schlüssel nötig.

## 2. Unveränderter Originaltext

`documents.original_text` enthält exakt den vom Benchmark gelieferten Text: keine Normalisierung von Unicode, Leerzeichen oder Zeilenumbrüchen; kein Entfernen von Kopfzeilen; kein Anfügen von Titel, IDs oder extrahierten Attributen.

Falls Rohdateien zuerst OCR/Text-Extraktion benötigen, sind Rohdatei und Hash separat zu erhalten. Der extrahierte Text wird einmal als feste Ausgangsrepräsentation definiert; Extraktor und Version werden dokumentiert. „Unverändert“ bezieht sich dann auf diese gespeicherte Repräsentation und bedeutet nicht, dass PDF-Bytes ein Textstring sind.

SHA-256 wird über UTF-8 des gespeicherten Originaltexts berechnet. Der Import prüft den Hash selbst; das SQL-Schema prüft nur sein Format. PostgreSQL-Text kann unter anderem kein NUL-Zeichen speichern. Solche Fälle werden mit Fehlerbericht zurückgewiesen, nicht still verändert.

Das unveränderte Quellarchiv bewahrt die ursprünglichen Metadaten. Der gemeinsame
E24-Pipeline-Export übernimmt aus `source_metadata` nur `source_type` und
technische Provenienz (Datensatz, Revision/Version, synthetischer Ursprung und
Generator). Redwood-Generatorangaben zu Familie, Dokumentart, Schlüssel und
Ausstellungsdatum werden nicht als Pipeline-Eingaben übernommen. Abgeleitete Attribute und prüfpflichtige Extraktionen gehören nach `attributes` beziehungsweise `extraction_candidates`; bestätigte Graphbeziehungen werden in Apache AGE gespeichert. Originale Rohdateien bleiben ausserhalb dieses Schemas erhalten.

## 3. Deterministisches Chunking

1. Gesamten Originaltext mit `cl100k_base` tokenisieren; Version und Behandlung von Zeichenfolgen, die Spezialtokens ähneln, festhalten. Quelltext soll als gewöhnlicher Text behandelt werden.
2. Fenster auf Dokumenttokenpositionen `[0,500)`, `[400,900)`, usw. bilden. Sobald das Fenster das Dokumentende erreicht, stoppen; kein zusätzliches vollständig enthaltenes Restfenster erzeugen.
3. Tokenbytepositionen auf UTF-8- und Unicode-Codepoint-Grenzen abbilden. Ein Tokenfenster kann mitten in einem Mehrbytezeichen beginnen oder enden. Solche Grenzen nicht mit Ersatzzeichen dekodieren.
4. Implementierungsvorschlag: Grenze deterministisch nach innen auf die nächste gültige Zeichengrenze verschieben. Dadurch können tatsächliche Grösse und Überlappung leicht abweichen; Abweichungen speichern und prüfen, dass keine Textlücke entsteht. Bei einer Lücke den Import stoppen.
5. Chunktext ausschliesslich als Slice des Originaltexts gewinnen. `char_start` ist inklusiv, `char_end` exklusiv, beide zählen Unicode-Codepoints, keine Bytes oder UTF-16-Codeunits.
6. Den resultierenden Chunk separat mit `cl100k_base` nachzählen. Wenn er über 500 Tokens liegt, den Lauf stoppen und die Regel vor dem Vergleich versioniert korrigieren.

`token_start`/`token_end` bezeichnen das nominelle Fenster in der Gesamttokenisierung. `chunk_token_count` misst den tatsächlichen Chunk bei erneuter Tokenisierung. Die Differenz ist bei angepassten Grenzen zulässig. `chunk_index` beginnt bei 0.

Die implementierte stabile `chunk_id` entsteht als SHA-256 einer kanonisch serialisierten Liste aus `doc_id`, Originaltext-Hash, Chunking-Konfigurationskennung, Chunk-Index und Zeichenpositionen. Keine mehrdeutige Stringverkettung verwenden. Das SQL-Schema prüft Eindeutigkeit, aber erzeugt diese ID nicht.

## 4. Embedding und Tokenizer-Limitprüfung

`cl100k_base` dient dem Chunking. Er ist nicht automatisch der Tokenizer von embeddinggemma.

Vor dem Vollimport einen Probelauf durchführen, danach **jede** vollständige Dokument- und Queryeingabe validieren:

- Tatsächliche Modellrevision, Runtime, Quantisierung, Tokenizer und Eingabelimit feststellen.
- Dokument-/Queryformatierung der gewählten Laufzeit prüfen. Präfixe nicht doppelt hinzufügen, falls sie bereits von der Laufzeit gesetzt werden.
- Titel, Präfixe und Spezialtokens bei der Tokenzählung berücksichtigen.
- Stille Trunkierung deaktivieren. Bei Ollama `/api/embed` unterstützt `truncate: false` das Zurückweisen zu langer Eingaben; dies ersetzt die Modelltokenizerprüfung nicht.
- Überlänge als Fehler behandeln. Chunkgrösse nicht pro Variante nachträglich ändern. Falls nötig eine neue gemeinsame Chunking-Konfiguration erstellen und alle Vergleichsbestände neu berechnen.
- Vektorlänge für Queries und Dokumente messen, auf Gleichheit prüfen und als bestätigte Dimension festschreiben.
- Nur endliche, nichtleere Vektoren mit Norm grösser als null akzeptieren.

Die V1-Implementierung bereitet bis zu 64 Dokumente gemeinsam vor. Bereits
vollständig gespeicherte Dokumente werden vor dem Embedding anhand von Originaltext,
Metadaten und Chunk-IDs geprüft und ausgelassen. Die Chunks der neuen Dokumente
werden in stabiler Reihenfolge zu Anfragen mit bis zu 32 Eingaben zusammengeführt.
`ingest --batch-size` begrenzt die Eingaben pro Anfrage,
`--document-batch-size` die Dokumente pro vorbereiteter Gruppe. Vor der ersten
Anfrage werden sämtliche neuen Eingaben dieser Gruppe auf das Modelllimit geprüft.
`truncate: false` bleibt für jeden Batch gesetzt. Ollamas `prompt_eval_count`
wird mit der Summe der lokal gezählten Tokens des jeweiligen Batches abgeglichen.
Die pro Chunk gespeicherte `model_token_count` ist weiterhin die lokale
Tokenzählung der vollständigen Eingabe. Einzelergebnisse werden in Eingabereihenfolge
zugeordnet und auf Anzahl, Dimension und Werte geprüft. Bei einem Fehler in
einem späteren Batch wird das Dokument nicht teilweise gespeichert.

Offizielle technische Referenzen, gelesen am 20. Oktober 2026: [EmbeddingGemma-Modellkarte](https://ai.google.dev/gemma/docs/embeddinggemma/model_card), [Ollama Embed API](https://docs.ollama.com/api/embed). Die lokal effektive Dimension bleibt trotz Modellkarte prüfpflichtig.

`model_token_count` speichert die geprüfte vollständige Dokumenteingabe. `embedding_model` enthält Modell plus Revision/Digest, `embedding_config_id` referenziert die vollständige Laufkonfiguration. `embedding_input_sha256` identifiziert die tatsächlich eingebettete Eingabe einschliesslich Zusätzen. Diese Konfiguration gehört in den Experimentnachweis; V1 bindet sie bereits über das Datenbankmanifest.

## 5. SLM für Entitäten, Attribute und Relationen

Titel aus dem Benchmark direkt übernehmen. Gemäss E37 wird `gemma4:e4b` für Entitäten/Dokumentattribute und separat für Relationen eingesetzt. Das optionale [13-Felder-Profil](extraktion-slm-13.md) erweitert die neun TF1-Kernfelder. Die [Relationsextraktion](graph-erstellung.md) prüft Belege und eindeutige Ziele vor der AGE-Synchronisierung. Modellrevision und Extraktionskonfiguration werden im jeweiligen Run festgehalten. GLiNER bleibt als TF1-Vergleich dokumentiert. Davon getrennt verwendet V3 ein SLM zur [Anfrageinterpretation](baseline.md#anfrageinterpretation) (E17).

Beispielstruktur eines Kandidaten (Werte sind illustrativ):

```json
{
  "field": "document_version",
  "value": "2.0",
  "evidence_text": "Version 2.0",
  "char_start": 120,
  "char_end": 131,
  "score": 0.91,
  "extractor": "GLiNER-Modell und Revision eintragen",
  "status": "candidate",
  "review": null
}
```

Scores sind Modellwerte, keine kalibrierten Wahrheitswahrscheinlichkeiten. Evidenztext und Offsets müssen gegen den Originaltext geprüft werden. Bei Extraktion aus Chunks lokale Offsets in Dokumentoffsets umrechnen und überlappungsbedingte Dubletten zusammenführen, ohne Evidenz zu verlieren.

Zulässige Statusvorschläge: `candidate`, `confirmed`, `rejected`, `conflict`. Bestätigung benötigt Regel oder prüfende Person, Zeitpunkt und Begründung. Nur bestätigte Werte gelangen in die wirksamen Dokumentfelder. Änderungen und alte Kandidaten werden nachvollziehbar erhalten.

Ein Datum kann Unterschrifts-, Publikations-, Ereignis- oder Gültigkeitsdatum sein. Die Bedeutung muss aus dem Kontext folgen. Ebenso ist ein Verweis auf eine ältere Kennung zunächst nur ein Kandidat für eine Vorgängerbeziehung.

### Bestätigung extrahierter Attribute

Festlegung vom 08.11.2026 (E18): Ein Kandidat darf nur dann als `confirmed`
übernommen werden, wenn alle vier Voraussetzungen erfüllt sind:

| Voraussetzung | Erforderliche Prüfung |
|---|---|
| Beleg | Der Wert ist auf den unveränderten Quelltext zurückführbar; Belegtext und Zeichenpositionen stimmen überein. Bei einer zulässigen Übernahme aus Quellmetadaten ist stattdessen deren Herkunft anzugeben. |
| Bedeutung | Der Kontext stützt das richtige Zielfeld. Ein gefundenes Datum oder eine Versionsnummer allein genügt nicht. |
| Zuordnung | Die Angabe betrifft das richtige Dokument, den Vertrag oder den relevanten Geltungsbereich. Angaben zu anderen Gegenständen werden nicht als eigene Attribute übernommen. |
| Konsistenz | Der normalisierte Wert ist formal gültig. Inhaltliche Widersprüche werden geprüft; ungeklärte Widersprüche für denselben Bezugsgegenstand und Geltungsbereich verhindern die Bestätigung. |

Beispiel: «Unterzeichnet am 10. Juni 2025. Die neue Kapazität gilt ab 1. Juli
2025.» Beide Daten sind im Text belegt. Für den Gültigkeitsbeginn der
Kapazitätsänderung darf nur der 1. Juli übernommen werden. Das Unterschriftsdatum
ist kein Ersatz für einen fehlenden Wirksamkeitsbeginn und belegt nicht die
Gültigkeit sämtlicher Aussagen des Dokuments.

Modellkonfidenz allein genügt nicht zur Bestätigung. Sind die Voraussetzungen
nicht vollständig erfüllt, bleibt der Wert ungeklärt als `candidate`; bei
einem ungeklärten Widerspruch wird er als `conflict` markiert. Nachweislich
falsche Zuordnungen können als `rejected` erhalten bleiben. Diese Werte dürfen
weder harte Filter noch bestätigte Graphbeziehungen erzeugen (E16).

Die bestätigende Regel beziehungsweise prüfende Person, Zeitpunkt, Begründung,
Beleg und Normalisierung bleiben nachvollziehbar gespeichert. `confirmed`
bezeichnet das Bestehen der festgelegten Prüfungen, keine garantierte
Fehlerfreiheit. Die konkreten Prüfregeln für Kennungen/Versionen, Datumsangaben,
Entitäten und Dokumentverweise werden vor der Implementierung und Messung
ausgearbeitet; die Grundregel allein ersetzt diese Feldregeln noch nicht.

#### Dokumentkennungen und Versionen

Festlegung vom 08.11.2026 zur Konkretisierung von E18:

- `document_identifier` wird nur bestätigt, wenn die Kennung eindeutig dem
  vorliegenden Dokument zugeordnet ist. Eine erwähnte Vertrags-, Vorgänger-
  oder Fremdkennung wird nicht allein deshalb zur eigenen Dokumentkennung.
- `document_version` benötigt eine ausdrückliche Zuordnung zum vorliegenden
  Dokument. Produkt-, Software- und Vertragsversionen werden getrennt behandelt.
- Fehlende Angaben bleiben unbekannt. Es werden weder Kennungen erfunden noch
  Standardversionen wie `1.0` ergänzt.
- Mehrere Angaben werden anhand ihres Bezugsgegenstands unterschieden.
  Konkurrierende Angaben zur selben Eigenschaft desselben Dokuments bleiben
  bei fehlender Auflösung als Widerspruch erhalten.
- Originalwert, Beleg und Normalisierung bleiben nachvollziehbar gespeichert.
  Eindeutig abtrennbare Beschriftungen dürfen entfernt werden; möglicherweise
  bedeutende Bestandteile der Kennung bleiben erhalten.
- Eine höhere Versionsnummer allein belegt keine Ablösung. Dafür sind eine
  belegte Beziehung und der passende Geltungsbereich erforderlich.

Beispiel: Ein Nachtrag mit «Amendment no.: CTR-2025-042-A1», «To contract
CTR-2025-042», «Document version: 1.0» und «Supported database: PostgreSQL 18»
hat die eigene Kennung `CTR-2025-042-A1` und die Dokumentversion `1.0`.
`CTR-2025-042` ist der referenzierte Vertrag; `18` ist eine Softwareversion.

Die ursprüngliche `doc_id` bleibt die unabhängige Quellenidentität.
Fachliche Kennungen dürfen über mehrere Dokumentversionen hinweg vorkommen
und ersetzen keine Quellen-ID. Die konkrete Mustererkennung wird anhand
der Entwicklungsdokumente festgelegt.

#### Datumsangaben

Festlegung vom 08.11.2026 zur Konkretisierung von E18:

- Unterschrifts-, Veröffentlichungs- und Wirksamkeitsdatum sowie Vertragsende
  werden nach ihrer im Text belegten Bedeutung unterschieden. Das
  Unterschriftsdatum ersetzt keinen fehlenden Wirksamkeitsbeginn.
- Jede Datumsangabe wird dem betroffenen Gegenstand und Geltungsbereich
  zugeordnet. Der Wirksamkeitsbeginn einer Kapazitätsänderung beschreibt nicht
  automatisch die Gültigkeit sämtlicher Aussagen des Quelldokuments.
- Die Genauigkeit bleibt erhalten: «Juli 2025» wird nicht stillschweigend zum
  1. Juli. Fehlende Bestandteile werden nicht erfunden.
- Fehlende Grenzen bleiben unbekannt. Ein fehlendes Enddatum bedeutet nur bei
  entsprechender Quellenstützung eine ausdrücklich offene Gültigkeit.
- Nicht auflösbare, konkurrierende Angaben für denselben Gegenstand und Zeitraum
  werden als Konflikt markiert. Sie erzeugen keinen harten Zeitfilter.
- Eine bereits unterschriebene, erst künftig wirksame Änderung kann als Beleg
  für eine Frage nach der Zukunft dienen. Unterzeichnung, Wirksamkeit und die
  zeitliche Absicht der Frage werden deshalb getrennt berücksichtigt (E17).

Beispiel: Ein am 10. Juni unterzeichneter Nachtrag erhöht die Kapazität von
128 auf 256 GPUs mit Wirkung ab dem 1. Juli. Die Kapazitätsänderung gilt erst
ab dem 1. Juli; der Nachtrag kann sie bereits vorher als vereinbarte künftige
Änderung belegen. Eine pauschale Aussage, das ganze Dokument sei bis Juli
«nicht wirksam», wird daraus nicht abgeleitet.

| Frage | Erwarteter Sachverhalt im Beispiel |
|---|---|
| Welche Kapazität gilt am 20. Juni? | 128 GPUs |
| Welche Kapazität gilt am 5. Juli? | 256 GPUs |
| Welche Kapazität ist am 20. Juni bereits für Juli vereinbart? | 256 GPUs ab dem 1. Juli |

#### Entitäten und Rollen

Festlegung vom 08.11.2026 zur Konkretisierung von E18:

- Ein erkannter Name allein genügt nicht. Die Übernahme als Kunde, Lieferant
  oder andere fachliche Rolle benötigt einen Textbeleg für diese Rolle.
- Die Rolle wird dem betreffenden Vertrag oder Sachverhalt zugeordnet. Eine
  Erwähnung als anderer Kunde, Vergleichsprodukt oder Referenz macht die Entität
  nicht automatisch zur Vertragspartei oder zum Vertragsgegenstand.
- Entitäten dürfen über eindeutige Kennungen oder belegte Namensvarianten
  zusammengeführt werden. Blosse Namensähnlichkeit genügt nicht.
- Mehrere plausible Identitäts- oder Rollenzuordnungen bleiben mehrdeutig;
  eine eindeutige Bestätigung wird nicht erzwungen.
- Rollen werden im jeweiligen Beziehungskontext festgehalten. Dieselbe
  Organisation kann in unterschiedlichen Verträgen unterschiedliche Rollen
  einnehmen; «Kunde» ist keine unveränderliche Eigenschaft der Organisation.

Beispiel: «Supplier: Nimbusforge Compute, Inc.», «Customer: Redwood Inference,
Inc.» und «Reference customer: Halvorsen Freight AS» belegen Nimbusforge als
Lieferant und Redwood als Kunde des betreffenden Vertrags. Halvorsen ist eine
erwähnte Referenz, dadurch aber keine Vertragspartei. Ein analoger
Produktvergleich belegt nicht automatisch einen weiteren Vertragsgegenstand.

Fachliche Einschränkungen im Retrieval benötigen eine bestätigte Identität und
den passenden Rollen- beziehungsweise Sachbezug. Bei ungeklärter Zuordnung
gilt das Rückfallverhalten aus E16. Die konkrete Repräsentation der Rollen im
Datenmodell und die technischen Zuordnungsregeln werden daraus abgeleitet.

#### Dokumentverweise

Festlegung vom 08.11.2026 zur Konkretisierung von E18:

- Eine blosse Erwähnung, eine Ergänzung und eine Ablösung sind unterschiedliche
  Beziehungen. Ein Verweis allein bestätigt keine Ablösung.
- Eine bestätigte Graphkante benötigt die eindeutige Auflösung auf das gemeinte
  vorhandene Dokument. Bei fehlendem oder mehrdeutigem Ziel bleibt der belegte
  Verweis gespeichert, ohne eine bestätigte Kante zu erzeugen.
- Die Richtung wird aus dem Text belegt: Es muss feststehen, welches Dokument
  das andere ergänzt oder ablöst.
- Der belegte Geltungsbereich bleibt erhalten. Eine Änderung der Kapazität
  bedeutet keine vollständige Ablösung des zugrunde liegenden Vertrags.
- Der zeitliche Bezug wird getrennt geprüft. Eine Beziehung kann bereits
  vereinbart sein, während die betroffene Änderung erst später gilt.

Beispiel: «Dieser Nachtrag ersetzt ab dem 1. Juli die Kapazitätsregelung in
Vertrag A. Die übrigen Bestimmungen bleiben unverändert.» Daraus folgt eine
Ablösung der Kapazitätsregelung ab dem 1. Juli. Vertrag A bleibt als Quelle für
die unveränderten Bestimmungen relevant.

Die Bestätigung des im Text genannten Verweises und die Auflösung seines Ziels
werden getrennt nachvollziehbar gespeichert. Fehlende Zielauflösung macht einen
belegten Verweistext nicht falsch; sie verhindert seine Übernahme als bestätigte
Graphkante. Die Beziehung wird als AGE-Kante mit Geltungsbereich und Zeitbezug
gespeichert; Typen und Pflichtangaben stehen im [Datenmodell](#datenmodell).

## 6. Gültigkeit und Gruppierung

### Datenmodell

Festlegung vom 08.11.2026 (E19): Das Modell erweitert die bestehenden
Dokumente und Chunks um strukturierte Angaben in JSONB und bestätigte
Graphbeziehungen in Apache AGE.

| Ebene | Inhalt und Aufgabe |
|---|---|
| Dokumente und Chunks | Unveränderte Quelltexte, Quellenkennungen, Textpositionen und Embeddings |
| JSONB | Extrahierte Angaben mit Bedeutung, Bezugsgegenstand, Geltungsbereich, Zeitbezug, Belegen und Prüfung |
| Apache AGE | Dokumente und Business Entities als Knoten sowie bestätigte Beziehungen mit Rolle, Geltungsbereich, Zeitbezug und Belegverweisen |

#### Quellenidentität

`doc_id` bleibt die ursprüngliche Quellen-ID. Fachliche Eigenkennung und
ausdrückliche Dokumentversion werden separat als `document_identifier` und
`document_version` gespeichert. `logical_doc_id` gruppiert nur geprüft
zusammengehörige Dokumentversionen. Vertrag und Nachtrag behalten jeweils
eigene Dokumente und Chunks; Gruppierung ersetzt weder Quellenidentität noch
die Prüfung einer vollständigen oder teilweisen Ablösung.

#### Strukturierte Angaben

Jede Angabe enthält Feld, Originalwert und gegebenenfalls normalisierten Wert,
den Bezugsgegenstand und Geltungsbereich, relevante Zeitangaben mit Bedeutung
und Genauigkeit sowie Belegtext und Zeichenpositionen. Die zugehörigen
Chunkkennungen führen auf die unveränderten Textstellen zurück. Prüfstatus,
Prüfregel, Begründung und Zeitpunkt sowie Extraktionsverfahren und Modellrevision
bleiben nachvollziehbar.

Ungeprüfte Angaben bleiben in `extraction_candidates`. Nur bestätigte Angaben
werden in `attributes` übernommen; ihre Belege und Zuordnungen bleiben dabei
erhalten. Der [JSONB-Import](extraktion-jsonb-import.md) implementiert das Format
`extraction-jsonb-v1` mit Modellherkunft, Belegprüfung und Chunkreferenzen.
Er ist zusammen mit dem Dokument-/Embedding-Import und separat für bereits
gespeicherte Dokumente verfügbar. Bestehende Referenzannotationen und
Feldbedeutungen werden dabei nicht umgedeutet. Typisierte Filterspalten füllt
der separate Schritt `wipro project-attributes` ([Bestätigung und Projektion](extraktion-bestaetigung.md)). `document_form` ist die Form des Artefakts aus dem Quellsystem, `document_type` der bestätigte Fachtyp oder `NULL` ([Dokumentform und Fachtyp](extraktion-dokumentform-fachtyp.md), E42). Die [AGE-Synchronisierung](graph-erstellung.md)
verwendet einen eigenen Relationslauf.

Die Datumsfelder `documents.valid_from`, `valid_to` und `validity_status`
repräsentieren ausschliesslich belegte dokumentweite Gültigkeit. Ein Datum,
das nur eine Kapazitätsänderung betrifft, wird mit diesem Geltungsbereich in
JSONB beziehungsweise an der entsprechenden Beziehung gespeichert. Es wird
nicht in eine pauschale Dokumentgültigkeit umgedeutet.

#### Graphknoten und Beziehungen

Der Graph enthält Dokumentknoten mit Referenz auf `doc_id` und Business Entities,
beispielsweise Organisation, Vertrag, Produkt oder Standort. Ein Vertrag als
fachlicher Gegenstand wird von den Dokumenten unterschieden, die ihn beschreiben.
Entitätsidentitäten werden nach den Regeln aus E18 aufgelöst.

Die Beziehungen halten Beziehungstyp beziehungsweise Rolle, Kontext und
Geltungsbereich, gegebenenfalls Wirksamkeitszeitraum und Belegverweise fest.
Damit sind Kunden- und Lieferantenrollen im betreffenden Vertragskontext
abbildbar. Dokumentverweise unterscheiden Erwähnung, Ergänzung und Ablösung;
bestätigte Kanten benötigen eindeutige Ziele und eine belegte Richtung.
Die konkreten Beziehungstypen und ihre Pflichtangaben sind in E20 und E38 festgelegt.

#### Beziehungstypen und Pflichtangaben

E20, ergänzt am 17.11.2026 durch E38: Für den Graph sind acht Beziehungstypen vorgesehen:

| Typ | Richtung | Bedeutung |
|---|---|---|
| `DESCRIBES` | Dokument → Business Entity | Belegter fachlicher Gegenstand des Dokuments, etwa Vertrag, Produkt oder Projekt; eine blosse Erwähnung genügt nicht |
| `HAS_PARTY` | Vertrag → Organisation oder Person | Belegte Vertragspartei mit Rolle im betreffenden Vertragskontext |
| `REFERENCES` | Dokument → Dokument | Expliziter Verweis ohne automatische Aussage über Änderung oder Ablösung |
| `AMENDS` | Dokument → Dokument | Änderung oder Ergänzung im belegten Geltungsbereich |
| `SUPERSEDES` | Dokument → Dokument | Ausdrückliche vollständige oder auf eine bestimmte Regelung begrenzte Ersetzung |
| `MENTIONS` | Dokument → Business Entity | Belegte Erwähnung einer Organisation, Person, eines Vertrags, Produkts oder anderen identifizierten Gegenstands |
| `HAS_PRODUCT` | Vertrag → Produkt | Explizit belegte Zuordnung eines Produkts zum betreffenden Vertrag |
| `APPLIES_TO` | Dokument → Geltungsobjekt | Explizite Anwendung des Dokuments oder einer darin belegten Regelung auf einen identifizierten Pool, Standort, Service oder anderen Gegenstand |

Die [separate SLM-Relationsextraktion](graph-erstellung.md) unterstützt alle acht
Typen mit Belegen, konservativer Zielauflösung und Regelprüfung. Sie speichert
Kandidaten in `documents.relation_candidates` und bestätigte Kanten in AGE.
Die 13-Felder-Attributextraktion allein erzeugt keine Graphkanten.

Eine Ergänzung belegt keine Ersetzung. Vollständige Ablösung wird nur übernommen,
wenn der Text sie ausdrücklich stützt. Bei Teilablösung bleibt das ursprüngliche
Dokument für unveränderte Bestimmungen relevant.

Jede bestätigte Beziehung benötigt eindeutig zugeordnete Quelle und Ziel,
Beziehungstyp und stabile Beziehungskennung. Die Kennung stellt sicher, dass
erneute Verarbeitung dieselbe Zuordnung liefert statt zusätzliche Dubletten.
Quelldokument, genaue Belegspanne und zugehörige Chunkkennungen sowie Prüfregel,
Begründung und Prüfzeitpunkt müssen nachvollziehbar sein.

Abhängig vom Typ kommen folgende Angaben hinzu:

- `HAS_PARTY` benötigt eine belegte Rolle, beispielsweise Kunde oder Lieferant.
- `MENTIONS` benötigt einen belegten Namen und ein eindeutig aufgelöstes Ziel.
  Die Erwähnung begründet keine Vertragsrolle, Produktzuordnung oder Gültigkeit.
  `DESCRIBES` setzt zusätzlich voraus, dass die Entität ein fachlicher Gegenstand
  des Dokuments ist. Dokumentverweise bleiben bei `REFERENCES`.
- `HAS_PRODUCT` benötigt einen Beleg, der den konkreten Vertrag mit dem konkreten
  Produkt verbindet. Zwei Namen im selben Dokument reichen dafür nicht aus.
- `APPLIES_TO` benötigt einen ausdrücklichen Geltungshinweis sowie das eindeutige
  Geltungsobjekt. Betrifft die Aussage nur eine Regelung, werden deren Belegspanne
  und Geltungsbereich an der Kante gespeichert; ein eigener Regelungsknoten ist
  dafür nicht erforderlich. Bedingungen und Zeitgrenzen bleiben erhalten;
  unbekannte Angaben werden nicht ergänzt.
- Änderungen und Ablösungen benötigen den belegten Geltungsbereich. Ein
  unbekannter Geltungsbereich wird nicht als vollständige Dokumentänderung
  ausgelegt und rechtfertigt keinen pauschalen Ausschluss des Zieldokuments.
- Zeitangaben werden soweit belegt mit ihrer Bedeutung gespeichert. Fehlende
  Grenzen bleiben unbekannt; Unterzeichnung und Wirksamkeit werden nicht
  gleichgesetzt.

Beispiel: Ein Nachtrag kann die Kapazitätsregelung des ursprünglichen
Vertragsdokuments ab dem 1. Juli durch `SUPERSEDES` ablösen. Beide Dokumente
verweisen über `DESCRIBES` auf denselben fachlichen Vertrag. Dessen Beziehungen
zu Redwood und Nimbusforge tragen über `HAS_PARTY` die Rollen Kunde und
Lieferant. Die Ablösung der Kapazitätsregelung entfernt keine anderen
Bestimmungen aus dem ursprünglichen Dokument.

Weitere Beispiele: Ein Vertrag über Hosted API erhält `HAS_PRODUCT` zum
aufgelösten Produkt. Ein Nachtrag mit einer ausdrücklich nur für Pool ZRH-01
geltenden Kapazitätsregelung erhält `APPLIES_TO` zu diesem Pool, mit der
betroffenen Textstelle als Geltungsbereich. Eine Organisation, die lediglich
als Referenzkunde erwähnt wird, kann über `MENTIONS` verbunden werden.

Unaufgelöste oder ungeprüfte Beziehungen bleiben als Kandidaten in JSONB.
Erst nach erfolgreicher Prüfung und eindeutiger Zielauflösung werden bestätigte
Kanten in AGE übernommen. Belegverweise müssen auf die ursprünglichen Dokumente
und Textstellen auflösbar bleiben. Das konkrete Format der Beziehungskennung
und die technische Konsistenzprüfung sind bei der Umsetzung festzulegen.

#### Teiländerungen und Textbelege

Eine Kapazitätsänderung durch einen Nachtrag betrifft nur die belegte Regelung.
Das ursprüngliche Vertragsdokument bleibt für unveränderte Bestimmungen relevant.
Geltungsbereiche werden zunächst an Angaben und Beziehungen gespeichert;
eigene Knoten für einzelne Bestimmungen sind nicht als Voraussetzung festgelegt.

Ein Chunk kann zugleich weiterhin gültige und abgelöste Aussagen enthalten.
Deshalb bleiben die genauen Belegspannen und ihre Geltungsbereiche erhalten.
Die spätere Quellenwahl muss diese Mischung berücksichtigen; sie darf nicht
allein wegen einer Teiländerung das gesamte Dokument ausschliessen. Das konkrete
Verfahren für solche gemischten Chunks ist in [E22](baseline.md#gemischte-chunks-und-teiländerungen)
festgelegt: unveränderte Chunks, fragebezogene Gültigkeit und gegebenenfalls
gemeinsame Verwendung ursprünglicher und ändernder Quellen.

### Intervallsemantik und logische Gruppierung

Normalisierte Intervalle verwenden `[valid_from, valid_to)`. Ein ausdrücklich einschliessliches tagesgenaues Enddatum wird auf den Folgetag umgerechnet. Originale Datumsstrings, Präzision, Bedeutung und Normalisierung bleiben in den Attributen nachvollziehbar. `confirmed` mit fehlender Grenze bedeutet nur dann ein offenes Intervall, wenn genau dies geprüft wurde. `unknown` oder `conflict` darf keinen harten Ausschluss auslösen.

Bei bestätigtem Zustand lautet die Intervallprüfung für den jeweils belegten
Bezugsgegenstand und Geltungsbereich zu einem Referenzdatum `t`:

```text
(valid_from fehlt oder valid_from <= t)
und (valid_to fehlt oder t < valid_to)
```

Gültigkeit ist nicht mit Importzeit oder „höchste Versionsnummer“ gleichzusetzen. Mehrere gleichzeitig gültige Versionen und widersprüchliche Nachfolgeverweise sind gesonderte Prüffälle.

Eine Zusammenführung über `logical_doc_id` erfordert identische fachliche Dokumentfamilie und belegte Versionsbeziehung. Keine automatische Gruppierung allein wegen ähnlichem Titel. Änderung mit alter/neuer Gruppe und Evidenz in `attributes` protokollieren. Apache AGE übernimmt nur bestätigte Beziehungen mit Quellenreferenz. Eine neue Dokumentversion erhält eine eigene `doc_id` und eigene Chunks; vorhandene Texte/IDs werden nicht überschrieben. Die Familienzuordnung über `logical_doc_id` ersetzt weder Versionsidentität noch Ground Truth.

`documents` und `chunks` bleiben erhalten. JSONB hält strukturierte Attribute und deren Evidenz/Normalisierung; die typisierten Felder in `documents` sind konsistent gepflegte Projektionen der passenden dokumentbezogenen Angaben. Geltungsbereiche einzelner Regelungen werden nicht pauschal auf diese Dokumentfelder projiziert. Die bestehende DDL erzwingt diese fachliche Übereinstimmung noch nicht.

Apache AGE ist der physische Speicher für Dokument-/Entitätsknoten und deren Beziehungen. Es sind keine parallelen relationalen Knoten-/Kantentabellen vorgesehen. Beziehungen speichern Belegverweise auf `doc_id` und `chunk_id`, Extraktionsverfahren und Prüfstatus. Vor Freigabe müssen diese Verweise auf vorhandene Text-Chunks auflösbar sein; AGE-interne IDs ersetzen die Quellen-IDs nicht.

Gemäss E37 extrahiert ein separater SLM-Schritt Relationen. `wipro sync-graph` prüft Quelle, Ziele und Chunkreferenzen und aktualisiert Relations-JSONB und AGE in einer Transaktion. Der Attributimport bleibt separat. Die [Graph-Anleitung](graph-erstellung.md) beschreibt Auflösung, Wiederholungen und Grenzen der Regeln.

## 7. Transaktion und Abnahme

Alle neuen Embeddings einer vorbereiteten Dokumentgruppe zunächst berechnen und
validieren. Während dieser Modellaufrufe wird keine Schreibtransaktion offengehalten.
Anschliessend jedes Dokument und seine Chunks in einer eigenen Transaktion
speichern. Dabei Konfiguration und eventuelle zwischenzeitliche Importe unter der
Importsperre erneut prüfen. Die Chunkzeilen eines Dokuments werden gemeinsam an
PostgreSQL übergeben. Ein Status für ein neues Dokument wird erst nach dem Commit
zurückgegeben. Schlägt die Embedding-Gruppe fehl, bleibt sie ungespeichert; schlägt
eine Schreibtransaktion fehl, wird nur das betroffene Dokument zurückgerollt.
Bereits erfolgreich gespeicherte Dokumente bleiben für die Wiederaufnahme erhalten.
Einen Bestand erst zur Evaluation freigeben, wenn alle erwarteten Dokumente
importiert oder Ausschlüsse ausdrücklich erfasst sind. V1 verlangt derzeit
einen vollständig erfolgreichen Import ohne stille Ausschlüsse.

Prüfungen: eindeutige IDs, stabile Hashes, lückenlose Chunkabdeckung, exakte Textslices, Tokenlimits, konsistente Dimension/Modellkonfiguration, keine Nullvektoren, FK-Konsistenz, reproduzierbarer Wiederholungsimport. Mindestens Umlaute, Emoji, kombinierende Zeichen, leere Texte, kurze Texte und Fenstergrenzen testen. Leere Dokumente bleiben mit null Chunks und dokumentiertem Status erhalten.

## Entwicklungsstand der automatischen Extraktion (09.11.2026)

`scripts/extract_documents.py` führt die erste Kandidatenstufe mit einem
vorhandenen lokalen GLiNER-Checkpoint aus. Die Modellarchitektur wird über
`AutoExtractor` aus dessen Konfiguration geladen; das lokal vorhandene
GLiNER-2.5-Modell verwendet die Boundary-Architektur. Der gemeinsame Prozessor
`src/wipro/extraction.py` fordert die neun Kernfelder, Konfidenzen und globale
Belegpositionen an und prüft jeden Textfund gegen den unveränderten Originaltext.
Unpassende Positionen und nicht endliche Modellwerte werden zurückgewiesen;
identische Funde aus überlappenden Fenstern werden zusammengeführt.

Beim ersten Stand blieb auch ein technisch korrekter Fund `candidate`:
Feldbedeutung, Bezugsgegenstand/Geltungsbereich, Normalisierung und Konsistenz
waren ausstehend. Dieser Lauf bestätigte keine Attribute. Der nachfolgend
beschriebene Ausbau ergänzt erste konservative Feldregeln. Fehlende Modellfunde
belegen weiterhin keine Abwesenheit.

Ein lokaler CPU-Funktionslauf auf den beiden Entwicklungsdokumenten
`wipro_b054be8b1e535d408c22b41dfe66687a` und
`wipro_926548b6d09f5689aef0764660979941` erzeugte 16 beziehungsweise 22 technisch
belegte Kandidaten. Darunter befinden sich verschiedene Datumsrollen und
Personennamen als vermeintliche Kunden: Die Ausgabe belegt gerade keine fachlich
korrekte Extraktion und darf noch nicht als bestätigte Wissensbasis dienen.
Die Ergebnisse und Runtime-Provenienz liegen unter
`runs/extraction-20261109/`; Konfiguration: lokale Checkpoint-Revision
`cf5593a5d45e3bbf204b9df621b13b1c0cf25ee3`, GLiNER2 2.1.0, CPU,
Schwelle 0.5, Fenster 384 Wörter, Überlappung 64, Batchgrösse 1.
Diese Einstellungen sind Entwicklungsparameter und keine eingefrorene TF1-Konfiguration.

Beispiel mit bereits vorhandener lokaler Extraktionsumgebung:

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONPATH=src \
  .venv-extraction/bin/python scripts/extract_documents.py \
  data/search-corpus-e24/corpus.jsonl \
  --checkpoint /absoluter/pfad/zum/lokalen/checkpoint-snapshot \
  --doc-id wipro_b054be8b1e535d408c22b41dfe66687a \
  --output runs/extraction-development/candidates.jsonl
```

### Integrierte Feldprüfungen (09.11.2026)

`src/wipro/extraction_validation.py` ist direkt an die Belegprüfung in
`extract_document` angeschlossen (`field-context-v1`, Ausgabeformat
`extraction-candidates-v2`). Es ergänzt die bestehenden Festlegungen E18;
die neun Extraktionslabels und das manuelle Annotationsschema bleiben erhalten.

- **Eigenkennung/Version:** Nur eindeutige, ausdrücklich beschriftete
  Eigenangaben im erkannten Dokumentkopf können bestätigt werden. Zum Beispiel
  kann ein Nachtrag seine `Amendment no.` bestätigen; eine `Contract no.` im
  Nachtrag wird nicht automatisch zur eigenen Kennung. Ausdrückliche
  Fremdverweise und Softwareversionen werden als eigene Dokumentattribute
  zurückgewiesen. Es werden keine fehlenden Kennungen oder Standardversionen ergänzt.
- **Datumsrollen:** Unterschrift, Veröffentlichung, Wirksamkeit und Ablauf
  anhand unmittelbar vorausgehender Formulierungen unterscheiden. Ein als
  Wirksamkeitsdatum ausgegebener Unterschriftstermin wird zurückgewiesen.
  Klauselbezogene Wirksamkeit bleibt ohne aufgelösten Gegenstand/Geltungsbereich
  Kandidat. Bestätigung nur für ausdrücklich dokumentweite Headerangaben wie
  `Document effective date:`; derzeit Normalisierung eindeutiger ISO-Angaben.
  Jahres-/Monatspräzision bleibt erhalten, ungültige Kalenderdaten werden
  zurückgewiesen. Keine Ergänzung fehlender Tage oder Grenzen.
- **Vertragsrollen:** Explizite Hinweise wie `Customer:` beziehungsweise
  `("Customer")` getrennt von Lieferanten- und Referenzkundenhinweisen prüfen.
  Ein Personenname oder eine Unterschrift allein belegt keine Kundenrolle.
  Auch die explizite Rollenangabe bleibt ohne aufgelösten Vertragsgegenstand
  Kandidat; sie wird nicht als globale Eigenschaft der Organisation bestätigt.
- **Konsistenz:** Konkurrierende explizite Angaben für dieselbe dokumentweite
  Eigenschaft als `conflict` erhalten. Dafür wird auch der Dokumentkopf geprüft,
  nicht nur die Liste der Modellfunde. Ein vom Modell übersehener Gegenbeleg
  darf eine Bestätigung nicht ermöglichen. Teil-/Vertragsangaben werden nicht
  unterschiedslos in diese dokumentweite Konfliktgruppe aufgenommen.

Regelversion, Prüfgrund, Kontextbeleg mit Zeichenpositionen, Bezugsgegenstand,
Geltungsbereich, Normalisierung und ausstehende Prüfungen werden im Ergebnis
mitgeführt. Die Liste `confirmed_attributes` enthält nur nach diesen Regeln
bestätigte Angaben; `confirmed_edges` bleibt leer. Das Entwicklungsmanifest
protokolliert zusätzlich Codehashes der Prozessoren und die verwendeten
Dokument-Text-Hashes. Die Ergebnisse werden weiterhin als Dateien ausgegeben;
eine Speicherung oder zeitliche Projektion in die Datenbank findet noch nicht statt.

Der erneute lokale Lauf auf denselben zwei Entwicklungsdokumenten liegt unter
`runs/extraction-20261109/field-validated-final.jsonl` samt Manifest.
Von 38 Modellfunden werden drei Eigenangaben bestätigt (zwei Dokumentkennungen,
eine Dokumentversion), sechs falsche Feldzuordnungen zurückgewiesen und
29 Funde als Kandidaten erhalten. Zurückweisungen betreffen die Fremdkennung
des Grundvertrags und als Wirksamkeitsbeginn ausgegebene Unterschriftsdaten.
Das sind Ergebnisse einer Entwicklungsprüfung, keine TF1-Qualitätskennzahlen.
Die 30 gezielten Extraktions-/Schematests bestehen.

**Grenzen:** Die konservativen Muster decken explizite Beschriftungen und
unmittelbare Rollen-/Datumsformulierungen ab, kein beliebiges Textverständnis.
Unbekannte Formulierungen bleiben ungeklärt. Die bloße Erkennung einer
Datumsrolle bestätigt noch keine dokumentweite Wirksamkeit. Die Kernfeldsemantik
der Goldannotation wird nicht geändert; klauselspezifische Daten werden nicht
stillschweigend zu dokumentweiten `effective_date`-Werten umgedeutet.

Gezielte Tests prüfen unter anderem Fremdkennungen, Produktversionen,
Widersprüche trotz fehlendem Modellfund, bedingte Datumsangaben, Monatspräzision,
Signaturen und parallele Vertragskontexte. Das ist eine Funktionsprüfung und
kein Ergebnis der abschliessenden TF1-Testauswertung.

Als Nächstes folgen die Auflösung von Vertragsgegenstand/Geltungsbereich,
JSONB-Speicherung, Zielauflösung und bestätigte Kanten. GLiREL bleibt für die
vorgesehene Relationsextraktion offen. Der Gesamtbestand wird erst nach diesen
Entwicklungsprüfungen automatisch aufbereitet.

Nachtrag: GLiREL entfiel, Entitäten und Relationen extrahiert das SLM (E37); der Gesamtbestand
ist mit `full-e24-v2b` und Nacharbeit aufbereitet und importiert (E40).
