# Evaluation

## Ziel und Bezug zur Aufgabenstellung

Zu prüfen ist, ob dokumenten- und graphgestützte Aufbereitung fachlich und zeitlich passende Quellen besser auswählt als rein vektorbasiertes RAG, und welcher Aufwand dadurch entsteht.

Die lokal gelesene Aufgabenstellung v2, Seiten 1–2, verlangt den Vergleich hinsichtlich Abfragequalität, Latenz und Pflegbarkeit sowie einen Vergleich von Informationsextraktionsverfahren. Der abschliessende Abgleich mit der angeforderten v1 bleibt offen; siehe [Quellenstatus](projekt.md#quellenstatus).

## Hypothesen und Hauptvergleich

Der primäre wissenschaftliche Vergleich ist V1 vs V3. V2 wird ergänzend ausgewertet.

- **H1:** Bei Fragen mit Zeit- oder Versionsbezug liefert V3 bessere Ergebnisse als V1.
- **H2:** Bei einfachen Faktenfragen ist V3 nicht schlechter als V1. Eine Nichtunterlegenheitsmarge und die zugehörige Qualitätsmetrik sind vor dem Test festzulegen; fehlende Signifikanz allein belegt H2 nicht.
- **H3:** Die zusätzliche Latenz von V3 gegenüber V1 bleibt für interaktive Nutzung akzeptabel. Die p95-Grenze ist vorab festzulegen.

## Versuchsgruppen

| Kennung | Verfahren | Zweck |
|---|---|---|
| V1 | Vektor-only, Cosine, top-k 5 | Hauptbaseline |
| B | BM25-only, top-k 5 | Optionale lexikalische Kontrolle |
| V2 | Vektor + BM25, RRF, final top-k 5 | Ergänzende starke Baseline |
| V3 | JSONB-Attribute + Apache AGE + Vektorsuche, final top-k 5 | Untersuchter Ansatz; primär gegen V1 |
| A1 | V3 ohne Zeitfilter; fachliche Attribute und AGE bleiben aktiv | Beitrag der zeitlichen Auswahl |
| A2 | V3 ohne Graph; JSONB-Attribute und Zeitfilter bleiben aktiv | Beitrag des Graphs |

Die Graphkandidatenbildung folgt [E21](baseline.md#graphsuche-und-kandidatenauswahl):
gezielte Beziehungspfade, in der Entwicklung höchstens drei Kanten je Weg,
zunächst ohne zusätzliches Dokumentlimit. Suchgrenzen und ihre Auswirkungen
werden protokolliert. Die Eignung der Konfiguration wird auf Entwicklungsfällen
geprüft; endgültige Parameter und eventuell nötige Begrenzungsregeln werden vor
der Hauptmessung eingefroren. Die finale Cosine-Rangfolge bleibt wie bei V1.
Eine Messung ohne KG ist nicht als vollständiges V3-Ergebnis auszuweisen.

Für TF1 werden GLiNER v2.5 beziehungsweise GLiNER2 für Entitäten/Dokumentattribute und GLiREL für Relationen mit einem lokal ausführbaren SLM auf einer geeigneten manuell annotierten Stichprobe verglichen. Umfang, Auswahl nach Dokumenttyp und Attribut-/Relationstyp sowie Entwicklungs-/Testtrennung vorab festlegen. Labels, Zielattribute, Goldstandard und Eingabedokumente bleiben gleich. Falls eine regelbasierte Kontrolle hinzukommt, separat ausweisen.

## Daten, Goldstandard und Trennung

1. EnterpriseRAG-Bench gemäss [Benchmark-Anleitung](benchmark.md) verwenden; Revision, Subset und Bereinigungsregeln einfrieren. Den dort dokumentierten Gold-ID-Konflikt vor der Evaluation klären.
2. Entwicklungs- und Testfragen trennen. Verwandte Dokumentversionen und duplizierte Fragen nach Möglichkeit gruppiert zuordnen, damit Parameterwahl keine Testinformation nutzt.
3. Goldstandard mit ursprünglichen `doc_id`-Werten und optional relevanten Textspannen annotieren. `logical_doc_id` ersetzt keine Ground-Truth-ID.
4. Fachlich/zeitlich relevante Fälle gesondert markieren: gültige Version, veraltete Version, zukünftige Version, offene/fehlende Gültigkeit, widersprüchliche Angaben, Versionsbeziehungen und mehrere gleichzeitig gültige Dokumente.
5. Zwei Personen annotieren mindestens eine gemeinsame Teilmenge; Uneinigkeiten und Auflösung dokumentieren.
6. Falls das Benchmark keine belastbaren zeitlichen Fälle enthält, einen separat gekennzeichneten Zusatzdatensatz anlegen. Synthetische und originale Fälle getrennt auswerten.

Die annotierte Wahrheit darf nicht aus denselben ungeprüften GLiNER-Ausgaben übernommen werden, die evaluiert werden. Referenzdatum und Begründung jeder zeitlichen Ground Truth müssen nachvollziehbar sein.

### Datengrundlage und Entwicklung/Test (E23)

Festlegung vom 08.11.2026: Für Retrieval und Antworten werden drei
Auswertungsbereiche getrennt berichtet. Die separate CUAD-Extraktionsbewertung
ist in E25 beschrieben.

| Bereich | Zweck |
|---|---|
| EnterpriseRAG-Bench mit Original-Labels | Allgemeine Retrieval- und Antwortqualität |
| F-/Z-Annotationen zu Benchmarkfragen | Fachliche Abgrenzung und zeitlich passende Quellenwahl |
| Redwood Contracts Extension | Kontrollierte Stichtags-, Versions-, Entwurfs- und Widerspruchsfälle |

F-/Z-Fälle bewerten vorhandene Benchmarkfragen zusätzlich. Sie werden nicht als
unabhängige weitere Fragenmenge zum Originalbenchmark addiert.

Redwood 0.3.0 enthält 75 Dokumente und 79 Fragen. Die Fragen werden nach
vollständigen Geschäftsszenarien getrennt:

| Verwendung | Geschäftsszenario | Kennung | Fragen |
|---|---|---|---:|
| Entwicklung | GPU-Vertrag mit Nimbusforge | `FAM-GPU-NFC` | 33 |
| Test | Halvorsen-Kundenvertrag | `FAM-CUS-HALV` | 14 |
| Test | Büromietvertrag Zürich | `FAM-LSE-ZRH` | 32 |

Damit stehen 33 Entwicklungs- und 46 Testfragen fest. Die Entwicklung darf
Prompts, Prüfregeln und Graphparameter anhand der Entwicklungsfälle anpassen.
Vor der Testausführung werden diese Einstellungen eingefroren. Die Pipeline
darf Testdokumente automatisch verarbeiten; Testreferenzen sind keine Eingaben
und dürfen nicht zur weiteren Anpassung verwendet werden. Bereits vorhandene
Kenntnis aus Erstellung und manueller Prüfung des Datensatzes wird offengelegt;
die Reservierung macht die Testfälle nicht rückwirkend unangesehen.

Die Trennung betrifft die Verwendung der Fragen zur Entwicklung und Bewertung.
Sie erzeugt keinen pro Frage zugeschnittenen Suchbestand. Innerhalb eines
Vergleichs durchsuchen V1, V2 und V3 denselben festgelegten Korpus. Die 46
Redwood-Testfragen verteilen sich auf nur zwei unabhängige Geschäftsszenarien;
Fragen derselben Zeitachse sind keine unabhängigen Vertragswelten.

Der archivierte V1-Lauf hat bereits alle 500 EnterpriseRAG-Fragen ausgewertet.
Er bleibt eine dokumentierte Ausgangsmessung; der Bestand wird nicht als
vollständig unangesehener Test dargestellt. Die Entwicklungszuordnung für
weitere EnterpriseRAG-Anpassungen ist noch festzulegen; die Korpusgrösse ist
in E24 bestimmt. Ein Vollkorpus-V1-Lauf wird nicht unmittelbar
mit einem V3-Lauf auf einer kleineren Teilmenge verglichen.

Die 39 Extraktionsdokumente sind derzeit als `test` markiert. Diese Zuordnung
bleibt zunächst erhalten. Vor dem TF1-Test werden Überschneidungen mit der
bisherigen Extraktions- und Regelentwicklung geprüft; das Label allein belegt
keine unbelastete Entwicklungs-/Testtrennung.

### Gemeinsamer Suchkorpus (E24)

Festlegung vom 08.11.2026: Der Zielkorpus für den Hauptvergleich besteht aus
50'000 EnterpriseRAG-Dokumenten und allen 75 Redwood-Dokumenten, zusammen
50'075 Dokumenten. Die Grössenwahl ist eine pragmatische Umfangsentscheidung
unter den Projektbedingungen, kein empirisch nachgewiesenes Optimum und keine
bereits bestätigte Laufzeitzusage für die V3-Aufbereitung.

| Bestandteil | Anzahl | Auswahl |
|---|---:|---|
| Originale EnterpriseRAG-Referenzdokumente | 722 | Alle IDs aus den ursprünglichen Dokumentrelevanzlabels |
| Zusätzliche F-/Z-Referenzdokumente | 72 | Weitere Muss-, Darf- und Darf-nicht-Quellen |
| Weitere EnterpriseRAG-Dokumente | 49'206 | Ergebnisunabhängige, deterministische Hash-Auswahl aus den übrigen eindeutigen IDs |
| Redwood 0.3.0 | 75 | Alle drei Geschäftsszenarien |

Die Vereinigung der ursprünglichen Relevanzreferenzen und F-/Z-Referenzen
enthält 794 eindeutige IDs; alle wurden im lokalen bereinigten Export gefunden.
Bekannte fachliche und zeitliche Störquellen bleiben dadurch im Suchraum.
Für die übrigen Dokumente werden keine gezielt einfachen oder schwierigen
Störer ausgewählt. Das konkrete Hashverfahren, die vollständige Dokumentliste,
Eingaberevisionen und Dateihashes werden vor der Messung eingefroren.

Der Bestand wird aus dem vorhandenen bereinigten EnterpriseRAG-Export und dem
Redwood-Build gebildet; Originaltexte und Quellen-IDs bleiben unverändert.
Referenzlabels werden zur dokumentierten Korpusbildung und Bewertung verwendet,
nicht als Eingaben der Extraktion oder Anfrageinterpretation.
Die Dokumente werden nicht je Frage passend ausgewählt. Alle Varianten verwenden
denselben Bestand und dieselben Chunks; die Redwood-Fragentrennung aus E23 bleibt
bestehen. Der Zielbestand ist mit dieser Festlegung noch nicht erzeugt/importiert.

V1 wird für den Hauptvergleich auf diesem Bestand erneut ausgeführt. Der
archivierte Vollkorpuslauf bleibt separat; seine Recall-Werte werden nicht
unmittelbar mit Teilmengenergebnissen verglichen. Ergebnisse werden als
kontrollierter Teilmengenvergleich ausgewiesen, nicht als Vollkorpus- oder
Leaderboard-Ergebnis. Die Aufnahme aller bekannten Referenzquellen und die
Verringerung des übrigen Suchraums sind als Einschränkungen offenzulegen.

Bei Fragen ohne Dokumentrelevanzlabels ist vor der Antwortbewertung gesondert
zu klären, ob die Teilmenge die benötigte Informationsgrundlage abdeckt.
Undefinierter Retrieval-Recall bleibt undefiniert; fehlende Teilmengenabdeckung
wird nicht stillschweigend zu einem Fehler einer Retrieval-Variante umgedeutet.

### CUAD als externer Extraktionstest (E25)

Festlegung vom 08.11.2026: CUAD ergänzt TF1 als separat ausgewiesener Test der
Attributextraktion auf echten kommerziellen Verträgen. Zielumfang sind 50 fest
ausgewählte Verträge für den Vergleich von GLiNER und lokalem SLM. CUAD wird
nicht in den Suchkorpus von 50'075 Dokumenten aufgenommen und ersetzt weder
die eigenen neun Kernfeldannotationen noch den V1-/V3-Vergleich.

Die offizielle [CUAD-Projektseite](https://www.atticusprojectai.org/cuad/)
beschreibt 510 Verträge mit über 13'000 Annotationen in 41 Kategorien, erstellt
unter juristischer Betreuung. Im Dataset-Repo liegen bisher nur Verweis und
vorläufige Feldzuordnung; es wurde noch kein CUAD-Test ausgeführt.

| Vorgesehene Kategorie | Bewertungsgegenstand und Abgrenzung |
|---|---|
| Parties | Erkennung der Vertragsparteien; keine automatische Zuordnung zu Kunde oder Lieferant, keine pauschale Gleichsetzung aller Parteien mit Organisationen |
| Effective Date | Wirksamkeitsangabe mit geprüftem Vertragsbezug; keine ungeprüfte Übernahme als Gültigkeit sämtlicher Aussagen des Quelldokuments |
| Expiration Date | Ablaufangabe; Bedingungen und offene Laufzeiten gesondert behandeln |

Die vorläufige Zuordnung im Dataset-README muss vor dem Einsatz fachlich geprüft
werden: Document Name ist nicht automatisch ein Dokumenttyp, Agreement Date
nicht automatisch ein Veröffentlichungsdatum. Es werden nur Kategorien bewertet,
deren Zieldefinition und Referenzdarstellung mit der jeweiligen Extraktionsaufgabe
vereinbar sind. Aus den CUAD-Ergebnissen werden keine Aussagen zur vollständigen
Abdeckung aller neun Kernfelder oder zur Graphqualität abgeleitet.

Noch festzulegen sind konkrete Vertrags-IDs und Auswahlregel, Datenrevision und
Dateihashes, Entwicklungs-/Testverwendung sowie die geprüfte Feldzuordnung und
Bewertungsregeln für Textspannen und normalisierte Angaben. Die CUAD-Referenzen
dienen der Bewertung, nicht als Pipeline-Eingaben. Ergebnisse auf CUAD, eigenen
EnterpriseRAG-Annotationen und synthetischem Redwood werden getrennt berichtet.

### Vorhandene Referenzen (Stand 08.11.2026)

Der Goldstandard liegt in [`annotations/`](../annotations/ANLEITUNG.md), erzeugt mit `scripts/annotation_worklist.py` und geprüft mit `scripts/check_annotations.py`:

| Teil | Inhalt | Quelle |
|---|---|---|
| `testkatalog/Z1-xx` | 19 eindeutige Fälle und ein als mehrdeutig markierter Fall (Muss, Darf-nicht, Referenzdatum) | Benchmark `conflicting_info` |
| `testkatalog/F-xx` | 30 Fälle fachliche Abgrenzung | Benchmark `constrained` |
| `extraktion/` | 39 Dokumente der Z1-Fälle, 9 Kernfelder (TF1) | manuell |

Klassen N (`info_not_found`) und K (`basic`) verwenden die Benchmarklabels.
Redwood ergänzt Z1, Z2, Z3, W und K und wird gemäss E23 separat ausgewertet.
Für die Extraktion werden nur die Kernfelder `document_type`,
`document_identifier`, `document_version`, `effective_date`, `expiration_date`,
`organization_name`, `customer_name`, `product_name`, `supersedes_reference`
bewertet; für die übrigen Felder wird ohne Referenzannotation keine
Extraktionsqualität behauptet.

**Abweichung vom Benchmark:** Bei `conflicting_info` können ältere und neuere
Dokumente beide als relevant gelabelt sein. Die projektspezifische Z1-Bewertung
verwendet die fallbezogen geprüften Muss-/Darf-nicht-Zuordnungen. Ein neueres
Datum allein belegt keine Ablösung. Der mehrdeutige Fall wird nicht als
eindeutiges Muss-/Darf-nicht-Paar behandelt. Benchmark-Recall und Zeitlich@k
können gegenläufig sein; beide werden getrennt berichtet.

**Herkunft:** Z1-01 wurde von Claude vorgeschlagen und von Cyrill Ettlin geprüft; Z1-01 gehört deshalb nicht zur gemeinsamen Teilmenge für die Übereinstimmungsmessung (vorgesehen: Z1-02 bis Z1-06).

## Gleiche Bedingungen

Festlegung vom 08.11.2026 (E26): Die Varianten unterscheiden sich im
Retrieval-Verfahren. Ausgangsdaten und Antwortbedingungen bleiben gleich.

| Bereich | Gemeinsame Bedingung |
|---|---|
| Suchbestand | 50'075 identische Dokumente gemäss E24 |
| Textaufteilung | Identische Chunks und IDs; 500 Tokens mit 100 Überlappung, `cl100k_base` |
| Embeddings | Dieselben gespeicherten Vektoren und dieselbe festgelegte EmbeddingGemma-Konfiguration |
| Fragen | Ursprünglicher Fragetext und dieselbe verfügbare Referenzdatumsinformation |
| Antwortmodell | Dasselbe lokale SLM mit gleicher Revision und Quantisierung |
| Antwortprompt | Identische Vorgaben zu Belegen, Zitaten, Unsicherheit und Enthaltung |
| Kontext | Jeweilige Retrieval-Rangfolge, höchstens fünf vollständige Chunks innerhalb desselben Tokenbudgets |
| Generierung | Identische Parameter und maximale Antwortlänge |
| Umgebung | Gleiche Hardware, Softwareversionen und Datenbankkonfiguration |
| Ausführung | Varianten nacheinander, gleiche Parallelität sowie dokumentierte Aufwärm- und Cachebedingungen |

Die folgenden Parameter werden auf Entwicklungsfällen mit dem gewählten Modell
geprüft und vor der Hauptmessung endgültig eingefroren:

- Quellenkontext: maximal 4'000 Tokens, gezählt mit dem Tokenizer des
  Antwortmodells. Vollständige Chunks werden in Retrieval-Rangfolge übernommen,
  bis fünf Chunks erreicht sind oder der nächste Chunk nicht mehr in das Budget
  passt. Es gibt keine V3-spezifische Entfernung einzelner Aussagen.
- Frage, Prompt, Quellenkennungen und Antwortreserve müssen zusätzlich im
  gesamten Modellfenster berücksichtigt werden. Titel und Quellenkennungen
  zählen zur gemeinsamen Kontextbudgetierung; das Budget darf insgesamt nicht
  durch Metadaten überschritten werden.
- Antwortlänge: maximal 512 neue Tokens.
- Generierung: Temperatur 0 sowie ein fester Seed, soweit die Laufzeit diesen
  unterstützt. Das reduziert Zufall, garantiert aber keine vollständige
  Deterministik. Verwendete Werte und Laufzeitverhalten werden dokumentiert.

Das konkrete Antwort-SLM bleibt bis zur Prüfung der vorgesehenen Messumgebung
offen. Für V3 zählt die Anfrageinterpretation einschliesslich Prüfung,
Entitätsauflösung, Graphsuche und Filterung vollständig zur Retrieval- und
Gesamtlatenz. Einmalige Dokumentaufbereitung wird separat gemessen. Strukturierte
Angaben und Graphinformationen dienen Auswahl und Protokollierung; sie werden
nicht als zusätzliche exklusive Fakten an das V3-Antwortmodell übergeben.

Für TF1 erhalten GLiNER und SLM dieselben Dokumente, Zieldefinitionen und
Beleganforderungen. Notwendige Unterschiede in Eingabeformaten werden
dokumentiert; Nachverarbeitung und deren Aufwand gehören zur jeweiligen Methode.

- Gemäss E17 erhalten alle Varianten die ursprüngliche natürlichsprachliche
  Frage und dieselbe verfügbare Referenzdatumsinformation. Nur V3 interpretiert
  die Frage mit dem lokalen SLM und verwendet die geprüften Suchbedingungen.
  Referenzantworten und Gold-Zuordnungen sind keine Eingaben dieses Schritts.
- Keine Attribute oder Zeitfilter in V1/V2, auch nicht indirekt durch eine vorab bereinigte Dokumentauswahl.
- Alle Hyperparameter auf Entwicklungsdaten bestimmen; vor Testbeginn einfrieren.

Die Baselineparameter 500/100, top-k 5 und embeddinggemma sind Projektfestlegungen. Falls eine Sensitivitätsanalyse, etwa k = 10, durchgeführt wird, ist sie als Zusatzexperiment auszuweisen.

## Metriken

| Bereich | Messung | Definition / Auswertung |
|---|---|---|
| Retrieval | Recall@5 | Anteil relevanter Quellen, die unter den ersten fünf Chunktreffern vorkommen; bei Dokumentlabels nach `doc_id` deduplizieren |
| Retrieval | Precision@5 | Anteil relevanter Chunktreffer; bei dokumentbasierter Auswertung Nenner separat definieren und nicht vermischen |
| Rangfolge | MRR@5 | Reziproker Rang des ersten relevanten Treffers, sonst 0 |
| Rangfolge | nDCG@5 | Ranggewichtete Relevanz, sofern abgestufte Relevanzlabels vorhanden sind |
| Antwort | Korrektheit und Quellenstützung | Vorgegebene Rubrik, blind gegenüber Systemvariante bewerten |
| Zeitliche Auswahl | Korrekte Versionsauswahl | Anteil zeitlich annotierter Fragen mit korrekter Version gemäss explizitem Datum |
| Zeitliche Auswahl | Ungültige Quellenquote | Ungültige Quellen unter ausgewählten Quellen bei auswertbarer Gültigkeit |
| Unsicherheit | Abdeckung / Enthaltung | Fragen mit beantwortbarer, bestätigter Grundlage und begründete Enthaltungen getrennt berichten |
| Extraktion | Precision, Recall, F1 pro Feld | Wert und Kontextbezug; striktes Spanmatching und normalisiertes Wertmatching getrennt |
| Relationen (TF1) | Precision, Recall, F1 | Übereinstimmung von Subjekt, Relationstyp und Objekt samt Beleg; getrennt von Entitäten und Attributen berichten |
| Versionierung | Korrekte Gruppierung / Kanten | Falsche Zusammenführungen, übersehene Beziehungen und Richtung prüfen |
| Latenz | p50 und p95 | Anfrageinterpretation inklusive Prüfung/Entitätsauflösung, Queryembedding, Suchkomponenten, Fusion, Graph, Kontext und Generierung getrennt; Interpretation zählt vollständig zur V3-Retrieval- und Gesamtlatenz |
| Ressourcen | Speicher, RAM/VRAM, Laufzeit | Import, Embedding, Extraktion, Indexbau und Querybetrieb getrennt |
| Pflegbarkeit | Aufwand für definierte Änderungen | Zeit, manuelle Schritte, Fehler, Nachindexierung und Nachvollziehbarkeit |

Bei Dokument-Ground-Truth werden mehrere Chunks desselben Dokuments beim Recall nicht mehrfach gezählt. Fragen ohne relevante Quelle erhalten eine eigene Kategorie; undefinierter Recall darf nicht als 0 oder 1 versteckt werden. Metrikdefinitionen und Aggregation werden vor der Messung festgehalten.

Zusätzliche Qualitätsrubrik als Vorschlag: `0 = falsch/unbelegt`, `1 = teilweise korrekt`, `2 = korrekt und belegt`. Falls ein lokales Modell Bewertungen unterstützt, eine menschliche Kontrollstichprobe und Modell-/Promptversion dokumentieren.

Für gemischte Chunks und Teiländerungen gilt [E22](baseline.md#gemischte-chunks-und-teiländerungen):
Die projektspezifische Quellen- und Antwortbewertung bezieht sich auf den
gefragten Sachverhalt, den betroffenen Geltungsbereich und die tatsächlich
zitierten Textbelege. Ein teilweise abgelöstes Dokument wird nicht pauschal für
alle Aussagen als ungültig bewertet. Ursprüngliche Benchmark-Relevanzlabels und
deren Metriken bleiben unverändert und werden separat berichtet. Die konkreten
Regeln zur Kennzeichnung solcher Belege und zur Bewertung zusammengesetzter
Fragen sind vor dem Einfrieren der Testreferenzen festzulegen.

## Durchführung

1. Pipeline-Smoketest mit wenigen Dokumenten; Tokenlimits, Dimension und Quellenrückführung prüfen.
2. Entwicklungsdaten für BM25, RRF, Gültigkeit und Graphregeln nutzen.
3. Experimentmanifest einfrieren: Codeversion, Datenhashes, Modelle, Dimension, Tokenizer, Präfixe, Erweiterungen, Indizes, Parameter, Hardware, Prompt, Budget und Seeds.
4. Testfragen in vorab festgelegter Reihenfolge bzw. reproduzierbar randomisiert ausführen.
5. Warm-up getrennt erfassen. Mehrere Wiederholungen für Laufzeitmessungen; Anzahl vorab festlegen. Kalte und warme Caches separat berichten.
6. Pro Query Kandidaten, Scores/Ränge, Filtergründe, Graphpfade, finale Chunk-IDs, tatsächlichen Kontext und Antwort speichern. Bei V3 zusätzlich die strukturierte Anfrageinterpretation, ihre Prüfung, Entitätszuordnung und Rückfallauslöser erfassen; Interpretationsprompt und Modellkonfiguration versionieren.
7. Primär gepaarte Qualitätsdifferenzen V3 minus V1 über dieselben Fragen berichten; V2-Vergleiche und V3-Ablationen separat ergänzend ausweisen; Unsicherheit beispielsweise durch Bootstrap-Konfidenzintervalle über Fragen, nicht über duplizierte Chunks, darstellen.
8. Fehlerfälle nach Ursache analysieren: Anfrageinterpretation, Entitätsauflösung, Extraktion, Gruppierung, Zeitnormalisierung, Retrieval, Graph oder Antwortgenerierung. Technische Ausfälle separat von fachlich unzureichenden Belegen ausweisen.

Für Pflegbarkeit dieselben Aufgaben je Variante durchführen: neues Dokument importieren, belegte neue Version hinzufügen, falsches Attribut korrigieren und Index/Graph aktualisieren. Arbeitszeit und technische Laufzeit getrennt erfassen. Das im Zeitplan vorgesehene Experteninterview ergänzt diese Messungen, ersetzt sie aber nicht.

## Abnahmekriterien und Grenzen

Vor einem gültigen Vergleich müssen Importkonsistenz, Tokenizerprüfung, einheitlicher Modellstand, vollständige Provenienz und eingefrorene Parameter nachgewiesen sein. Der dokumentierte SQL-Entwurf allein erfüllt diese Kriterien noch nicht.

Ein Qualitätsgewinn ist erst nach Messung zu behaupten. Höhere Antwortqualität mit grösserem Kontextbudget ist kein fairer Hauptvergleich. Ein besserer allgemeiner Recall belegt noch keine korrekte zeitliche Versionsauswahl. V3 muss seine zusätzlichen Laufzeit- und Pflegekosten ausweisen.

Zeitplanbezug: Experiment und Metriken in KW 43 (`Tabelle1!D10`), erste Messung in KW 45 (`D12`), Feature Freeze in KW 48 (`D15`), Hauptbenchmark in KW 49 (`D16`). Aufgabenstellung v1, endgültiger Evaluationsbestand, H2-/H3-Grenzwerte und Zielkompatibilität bleiben offene Voraussetzungen.
