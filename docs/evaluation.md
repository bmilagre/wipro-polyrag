# Evaluation

## Ziel und Bezug zur Aufgabenstellung

Zu prüfen ist, ob dokumenten- und graphgestützte Aufbereitung fachlich und zeitlich passende Quellen besser auswählt als rein vektorbasiertes RAG, und welcher Aufwand dadurch entsteht.

Grundlage ist die Aufgabenstellung v1 (E61). Sie stellt die Forschungsfrage, inwieweit eine dokumenten- und graphbasierte Aufbereitung gegenüber rein vektorbasiertem RAG die Auswahl der fachlich und zeitlich gültigen Dokumente sowie die quellenbasierte Beantwortung von Fragen unter gleichen On-Premises-Bedingungen verbessert, und verlangt messbare Vergleiche zu Abfragequalität, Latenz und Pflegbarkeit gegenüber der Vektor-Baseline sowie einen Vergleich von Informationsextraktionsverfahren (NER gegen LLM/SLM). Der Abgleich Punkt für Punkt steht im [Projektkontext](projekt.md#abgleich-mit-der-aufgabenstellung-v1).

## Hypothesen und Hauptvergleich

Der primäre wissenschaftliche Vergleich ist V1 vs V3. V2 wird ergänzend ausgewertet.

- **H1:** Bei Fragen mit Zeit- oder Versionsbezug liefert V3 bessere Ergebnisse als V1.
- **Kontrollgruppe einfache Faktenfragen (bisher H2):** Recall@5 von V1 und V3 auf denselben einfachen EnterpriseRAG-Faktenfragen beschreibend vergleichen und die gepaarten Differenzen berichten. Gemäss Festlegung vom 09.11.2026 entfällt H2 als formale Nichtunterlegenheitshypothese. Es gibt keine feste Verlustgrenze und keinen statistischen Nichtunterlegenheitsnachweis; aus kleinen oder nicht signifikanten Unterschieden wird keine Gleichwertigkeit abgeleitet.
- **H3 (beschreibend, E29/E60):** Median und p95 von Retrieval und Gesamtablauf für V1 und V3 vergleichen und den zusätzlichen V3-Aufwand berichten. Eine Akzeptanzgrenze wurde vor der Hauptmessung nicht festgelegt; eine nachträgliche Grenze wird nicht eingeführt (E60). H3 wird deshalb nur beschreibend berichtet, eine interaktive Akzeptabilität wird nicht behauptet. Ergebnis: V3 braucht im Median 29.7 s für das Retrieval (V1 0.75 s) und 100.5 s mit Antwort (V1 41.6 s), fast ausschliesslich wegen der Anfrageinterpretation des SLM auf der CPU ([Latenz der Hauptmessung](#latenz-der-hauptmessung-e29-ausgewertet-14122026)).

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

Redwood 0.4.0 enthält 13 Geschäftsszenarien, 281 Dokumente und 296 Fragen
(Festlegung vom 10.11.2026, E35; ersetzt die Begrenzung auf vier Szenarien aus E32).
Die Fragen werden nach vollständigen Geschäftsszenarien getrennt; die Zuordnung
steht in `specs/splits.json` des Dataset-Repos und im Feld `split` jedes Testfalls:

| Verwendung | Geschäftsszenarien | Fragen |
|---|---|---:|
| Entwicklung | GPU-Verträge Nimbusforge (`FAM-GPU-NFC`) und Kaldera (`FAM-GPU-KLD`) | 51 |
| Test | die übrigen 11, darunter Halvorsen, Zürich und Corvina | 245 |

Kaldera ergänzt die Entwicklung um Fälle der Klasse F (Nimbusforge gegenüber
Kaldera) und eine vorzeitige Kündigung. Die Prüfung vom 10.11.2026 im
Dataset-Repo (`reviews/2026-11-10/`) gilt für diesen Build.

Der frühere Stand 0.3.0 (75 Dokumente, 79 Fragen; Entwicklung Nimbusforge mit
33 Fragen, Test Halvorsen und Zürich mit 46 Fragen) bleibt historisch erhalten.

**Geplanter Ausbau, gemeinsam bestätigt am 09.11.2026 (E32):**
`FAM-CUS-CORV` (Corvina Bank) kommt als viertes Szenario hinzu und ist für den
Test vorgesehen. Es ergänzt zwei gleichzeitig gültige Order Forms für
unterschiedliche Pools. Nimbusforge bleibt Entwicklung; nach dem geprüften
Build sind damit drei Testszenarien vorgesehen. Die nötige Generatorerweiterung
für mehrere gleichzeitige Gegenstände sowie Spezifikation, Build und
Referenzprüfung standen zu diesem Zeitpunkt noch aus (→ umgesetzt in Redwood 0.4.0, E35).
Testreferenzen dürfen nicht zum Tuning der Retrieval-Pipeline dienen;
Erstellungs-/Prüfkenntnis wird offengelegt. Corvina ist in 0.4.0 umgesetzt;
die Begrenzung auf vier Szenarien ist durch E35 ersetzt.

Damit stehen 51 Entwicklungs- und 245 Testfragen fest. **Seit Redwood 0.5.0 (14.11.2026)** gehören zusätzlich Halvorsen (`FAM-CUS-HALV`),
Mari (`FAM-SLA-MARI`) und Orr (`FAM-MDL-ORR`) zur Entwicklung (`specs/splits.json`):
Entwicklung 100 Fragen in fünf Familien, Test 196 Fragen in acht Familien. Die V3-Entwicklung
nutzte nur die 51 GPU-Fragen; die Hauptmessung verwendet den Split 0.5.0 (E51). Der Bootstrap
über Familien (`scripts/bootstrap_retrieval.py --cluster family`) zieht damit nur acht
Cluster; die Intervalle sind entsprechend grob. Die Entwicklung darf
Prompts, Prüfregeln und Graphparameter anhand der Entwicklungsfälle anpassen.
Vor der Testausführung werden diese Einstellungen eingefroren. Die Pipeline
darf Testdokumente automatisch verarbeiten; Testreferenzen sind keine Eingaben
und dürfen nicht zur weiteren Anpassung verwendet werden. Bereits vorhandene
Kenntnis aus Erstellung und manueller Prüfung des Datensatzes wird offengelegt;
die Reservierung macht die Testfälle nicht rückwirkend unangesehen.

Die Trennung betrifft die Verwendung der Fragen zur Entwicklung und Bewertung.
Sie erzeugt keinen pro Frage zugeschnittenen Suchbestand. Innerhalb eines
Vergleichs durchsuchen V1, V2 und V3 denselben festgelegten Korpus. Die 245
Redwood-Testfragen verteilen sich auf elf Geschäftsszenarien aus demselben
Generator; Fragen derselben Zeitachse sind keine unabhängigen Vertragswelten.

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
Störer ausgewählt. Das konkrete Hash-Auswahlverfahren wurde am 09.11.2026
gemeinsam bestätigt (E31): SHA-256 über
`UTF-8("wipro-e24-v1") + NUL + UTF-8(doc_id)`; aus den nicht gesetzten IDs werden
die 49'206 kleinsten Hashwerte gewählt, mit lexikographischer ID als Gleichstandsregel.
Die Ausgabe folgt der eingefrorenen Quellreihenfolge, EnterpriseRAG vor Redwood.
Das [Auswahlskript](../scripts/prepare_search_corpus.py) prüft Eingabehashes,
eindeutige IDs, exakten Umfang und Referenzabdeckung und überschreibt keinen
vorhandenen Zielbestand. Das [archivierte Manifest](manifeste/search-corpus-e24.json)
enthält Eingabe- und Ausgabehashes. Die vollständige ID-Liste liegt zusammen mit
dem Export unter `data/search-corpus-e24/selection.json` und ist reproduzierbar.

Der Bestand wird aus dem vorhandenen bereinigten EnterpriseRAG-Export und dem
Redwood-Build gebildet; Originaltexte und Quellen-IDs bleiben unverändert.
Referenzlabels werden zur dokumentierten Korpusbildung und Bewertung verwendet,
nicht als Eingaben der Extraktion oder Anfrageinterpretation.
Die Dokumente werden nicht je Frage passend ausgewählt. Alle Varianten verwenden
denselben Bestand und dieselben Chunks; die Redwood-Fragentrennung aus E23 bleibt
bestehen. Der Zielbestand wurde am 09.11.2026 mit genau 50'075 Dokumenten erzeugt;
alle 794 gesetzten EnterpriseRAG-IDs und alle Redwood-Referenzen sind enthalten.
Ein Import und eine automatische Aufbereitung des Gesamtbestands stehen noch aus.
Der Pipeline-Export übernimmt nur `source_type` und technische Provenienz
(Datensatz, Revision/Version, synthetischer Ursprung, Generator).
Redwood-Familie, interne Dokumentart, Schlüssel und Ausstellungsdatum bleiben
im Originalarchiv und im Auswahlprozess; sie liefern keine Extraktionsantworten.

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

#### Geplante Aktualisierung durch Corvina (E32)

Der erzeugte Bestand mit 50'075 Dokumenten und sein Manifest bleiben der
nachgewiesene Stand vor Corvina. Nach Umsetzung und Prüfung des vierten
Szenarios wird ein neuer gemeinsamer Suchbestand erzeugt: dieselben
50'000 EnterpriseRAG-IDs plus sämtliche Dokumente des neuen Redwood-Builds.
Die endgültige Gesamtzahl steht erst dann fest. Der Auswahlcode mit der
bisherigen Prüfung auf genau 75 Redwood-Dokumente ist dafür an die neue,
versionierte Build-Anzahl anzupassen. Neue Eingabe-/Ausgabehashes und
Auswahllisten sichern; das bisherige Manifest nicht überschreiben.
Alle Varianten einschliesslich V1 werden auf dem erweiterten gemeinsamen
Bestand gemessen. Der alte Stand ist keine unmittelbar vergleichbare Baseline.

Umsetzung vom 10.11.2026 (E35): `prepare_search_corpus.py` nimmt
`--redwood-count 281 --format wipro-e24-v2` an; Auswahl-Domäne und Regeln
bleiben unverändert. Ein lokaler Probebau ergab 50'281 Dokumente mit denselben
EnterpriseRAG-Zahlen je Quelle wie das archivierte E24-Manifest und vollständiger
Referenzabdeckung. Der verbindliche Bestand wird auf dem Server erzeugt und sein
Manifest als `docs/manifeste/search-corpus-e24-v2.json` abgelegt
(Anleitung: [Zusatzdatensatz](erweiterung.md)).

### CUAD als externer Extraktionstest (E25)

Festlegung vom 08.11.2026: CUAD ergänzt TF1 als separat ausgewiesener Test der
Attributextraktion auf echten kommerziellen Verträgen. Zielumfang sind 50 fest
ausgewählte Verträge für den Vergleich von GLiNER und lokalem SLM. CUAD wird
nicht in den Suchkorpus von 50'075 Dokumenten aufgenommen und ersetzt weder
die eigenen neun Kernfeldannotationen noch den V1-/V3-Vergleich.

Die offizielle [CUAD-Projektseite](https://www.atticusprojectai.org/cuad/)
beschreibt 510 Verträge mit über 13'000 Annotationen in 41 Kategorien, erstellt
unter juristischer Betreuung. Das Dataset-Repo enthält das Umwandlungsskript
`datasets/cuad/scripts/prepare.py` (Revision und SHA-256 fest, siehe dortige README).
Abgeschlossene GLiNER-Original- / `optimized-twopass`- / SLM-Vergleichszahlen (CUAD50
Stufe A, Span/Name) und Redwood Stufe A:
[extraktion-gliner-optimized-twopass-vm.md](extraktion-gliner-optimized-twopass-vm.md),
[manifeste/gliner-optimized-twopass-cuad-test-stage-a.json](manifeste/gliner-optimized-twopass-cuad-test-stage-a.json).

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

Festgelegt am 10.11.2026 (E34):

| Punkt | Festlegung |
|---|---|
| Auswahl | 60 Verträge mit den kleinsten SHA-256-Werten von `UTF-8("wipro-cuad-e25-v1") + NUL + UTF-8(Titel)`; die ersten 10 Entwicklung, die nächsten 50 Test. IDs im Manifest |
| Felder | Parties → `organization_name`, Effective Date → `effective_date`, Expiration Date → `expiration_date`; Document Name und Agreement Date entfallen |
| Bewertung | nur Textstellen, keine manuelle Normalisierung. Treffer: mindestens 50 % der Zeichen der Vorhersage liegen in einer Goldspanne desselben Feldes. Für `organization_name` zusätzlich Namensvergleich (NFKC, Leerzeichen, Kleinschreibung), Recall je verschiedenem Namen; reine Rollenwörter zählen nicht als verpasst |

Auf CUAD wird damit die Lokalisierung in echten Vertragstexten gemessen, nicht
die Normalisierung. Der in Abschnitt [Metriken](#metriken) beschriebene
Wertvergleich gilt für Redwood und die eigenen Annotationen; für CUAD ist er
nur bei `organization_name` möglich. Die Rollenwortliste wird auf den
Entwicklungsverträgen festgelegt und vor dem Test eingefroren. Die
CUAD-Referenzen dienen der Bewertung, nicht als Pipeline-Eingaben. Ergebnisse auf
CUAD, eigenen EnterpriseRAG-Annotationen und synthetischem Redwood werden getrennt
berichtet.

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

Eingefroren am 01.12.2026 (E50): `gemma4:e4b` mit Digest
`dc35e8d9c6061baa6f0fa870975ab6932e2542b579b13ea0f199fa4bb7300c9c` (Q4_K_M,
Ollama 0.40.13), Prompt `answer-v1`, Temperatur 0, Seed 0, `num_ctx` 8'192, kein
Thinking. Kontext und Antwortlänge wie oben. Die Tokens zählt der
EmbeddingGemma-Tokenizer; das ist eine Näherung für den Gemma-4-Tokenizer, und
Ollama meldet für Prompt und Quellen höchstens 2'512 Tokens. Auf den sieben
Entwicklungsläufen mit Antworten (je 51 Fragen) wurde keine Antwort abgeschnitten,
das Budget hat nie einen Chunk verdrängt, und es gab keine technischen Fehler. Jeder
Antwortdatensatz trägt die Konfigurations-ID
`c7389945cb5cb86e3359f1de333eb1e03b25ccc59caad8592dc5f76e19189b2b`; sie ist der
Hash über Modell-Digest, Prompt, Decoderparameter, Budget und Tokenizer.
Vor der Hauptmessung prüft `scripts/check_answer_config.py --ollama <url>` den
Modell-Digest, danach prüft dasselbe Skript mit den `retrieval.jsonl` der
Varianten, dass jede Antwort diese ID trägt.

Als Modellfamilie für Anfrageinterpretation und Antwortgenerierung ist
Gemma 4 vorläufig vorgesehen (09.11.2026, E30). Die konkrete Variante, Revision,
Quantisierung und Runtime blieben bis zur gemeinsamen Prüfung der Messumgebung
offen; festgelegt mit E50 (`gemma4:e4b`, Q4_K_M, Ollama). Für V3 zählt die Anfrageinterpretation einschliesslich Prüfung,
Entitätsauflösung, Graphsuche und Filterung vollständig zur Retrieval- und
Gesamtlatenz. Einmalige Dokumentaufbereitung wird separat gemessen. Strukturierte
Angaben und Graphinformationen dienen Auswahl und Protokollierung; sie werden
nicht als zusätzliche exklusive Fakten an das V3-Antwortmodell übergeben.

Für TF1 erhalten GLiNER und SLM dieselben Dokumente, Zieldefinitionen und
Beleganforderungen. Notwendige Unterschiede in Eingabeformaten werden
dokumentiert. Beide Verfahren laufen durch denselben Prozessor
`extract_document` (gleiche Fenster, Belegprüfung und Feldregeln); das SLM wird
dafür über dieselbe Extraktor-Schnittstelle angebunden. Modellspezifische
Nachverarbeitung, etwa das Rückführen generierter Werte auf Textstellen, gehört
zur jeweiligen Methode und wird mit ihrem Aufwand ausgewiesen (E36).

- Gemäss E17 erhalten alle Varianten die ursprüngliche natürlichsprachliche
  Frage und dieselbe verfügbare Referenzdatumsinformation. Nur V3 interpretiert
  die Frage mit dem lokalen SLM und verwendet die geprüften Suchbedingungen.
  Referenzantworten und Gold-Zuordnungen sind keine Eingaben dieses Schritts.
- Keine Attribute oder Zeitfilter in V1/V2, auch nicht indirekt durch eine vorab bereinigte Dokumentauswahl.
- Alle Hyperparameter auf Entwicklungsdaten bestimmen; vor Testbeginn einfrieren.

Die Baselineparameter 500/100, top-k 5 und embeddinggemma sind Projektfestlegungen. Falls eine Sensitivitätsanalyse, etwa k = 10, durchgeführt wird, ist sie als Zusatzexperiment auszuweisen.

## Metriken

Festlegung vom 08.11.2026 (E27): Wenige zentrale Kennzahlen werden je
Datengrundlage, Frageklasse und Geschäftsszenario getrennt ausgewiesen.

### Allgemeines Retrieval

Für EnterpriseRAG mit Original-Labels bleiben die implementierten Definitionen:

| Kennzahl | Definition |
|---|---|
| Recall@5 | Anteil der referenzierten Dokumente unter den ersten fünf Chunktreffern; mehrere Chunks derselben `doc_id` zählen einmal |
| MRR@5 | Kehrwert des Rangs des ersten relevanten Chunktreffers; bei vorhandenen Relevanzlabels ohne Treffer 0 |

Fragen ohne Dokumentrelevanzlabels erhalten weder Recall noch MRR. Fehlende
Bewertbarkeit wird nicht als 0 oder 1 behandelt. Zusätzlich zu den fünf
Retrieval-Treffern wird gespeichert, welche Textstellen nach Anwendung des
Kontextbudgets tatsächlich an das Antwortmodell gelangen.

### Fachliche und zeitliche Quellenwahl

F-/Z-Fälle und Redwood werden zusätzlich auf dem tatsächlichen Antwortkontext
bewertet. Die benötigten Belege werden je Frage vor der Messung als
Anforderungsgruppen festgehalten. Innerhalb einer Gruppe können alternative
Quellen genügen; mehrere erforderliche Gruppen müssen gemeinsam abgedeckt sein.

| Kennzahl | Definition |
|---|---|
| Belegabdeckung | Anteil der erforderlichen Anforderungsgruppen mit mindestens einem zulässigen Beleg im Antwortkontext |
| Bekannte unzulässige Quellen | Anzahl ausdrücklich als fachlich oder zeitlich unpassend annotierter Quellen im Kontext, nach Quellen-ID dedupliziert und auf den gefragten Geltungsbereich bezogen |
| Korrekte Quellenwahl | Alle erforderlichen Beleggruppen abgedeckt und keine bekannte unzulässige Quelle aufgenommen |

Wenn Dokument A oder B die Frage jeweils vollständig beantwortet, genügt eines
der beiden. Eine Konfliktfrage kann dagegen Rechnung und Vertrag gemeinsam
erfordern. Die Gruppierung wird vor der Messung in den Referenzen festgehalten,
unter anderem für F-13. Ohne erforderliche Beleggruppen ist die Belegabdeckung
nicht definiert; solche Fälle werden über die Enthaltungsregeln bewertet.

Gemäss E22 beziehen sich Zulässigkeit und Belegstützung auf den gefragten
Sachverhalt. Bei Teiländerungen werden die relevanten Geltungsbereiche und
Textbelege in den Referenzen konkretisiert. Ein Dokument ist nicht pauschal
für sämtliche Aussagen gültig oder ungültig. Unveränderte Original-Relevanzlabels
und deren Metriken bleiben ein separater Ergebnisblock. Keine bekannte
unzulässige Quelle bedeutet keine Garantie, dass alle übrigen Quellen vollständig
geprüft sind.

### Antwortqualität und Enthaltung

Korrektheit und Quellenstützung werden unabhängig voneinander bewertet:

| Wert | Korrektheit | Quellenstützung |
|---|---|---|
| 0 | Falsch oder wesentliche Aussage widerspricht der Referenz | Wesentliche Aussagen unbelegt oder widersprechen den zitierten Texten |
| 1 | Teilweise richtig, erforderliche Informationen fehlen | Nur ein Teil der wesentlichen Aussagen ist gestützt |
| 2 | Alle erforderlichen Kerninformationen richtig, keine wesentlichen falschen Zusätze | Alle wesentlichen Aussagen durch passende zitierte Textstellen gestützt |

Eine vollständig erfolgreiche Antwort benötigt in beiden Dimensionen den Wert 2.
Eine richtige Zahl mit falscher Quelle ist kein vollständiger Erfolg. Die
blosse Nennung eines ausgeschlossenen Werts ist nicht automatisch falsch, wenn
die Antwort ihn beispielsweise ausdrücklich als abgelöst erklärt.

Berechtigte Enthaltung bei unbeantwortbaren oder ungeklärten Fällen wird separat
erfasst. Bei beantwortbaren Fragen zählt unnötige Enthaltung als Misserfolg.
Antworterfolg und Enthaltung werden bezogen auf die vorgesehenen Fragenmengen
berichtet, nicht ausschliesslich auf die beantworteten Fragen. Technische
Ausfälle werden separat gezählt; sie dürfen nicht durch stilles Entfernen von
Fragen eine Erfolgsquote verbessern.

Die Bewertung erfolgt möglichst ohne sichtbare Variantenkennung. Automatische
Prüfungen dürfen unterstützen; ein LLM-Urteil allein bildet keinen ungeprüften
Goldstandard. Bewertungsverfahren, Prüfende und Klärung von Abweichungen werden
protokolliert.

#### Bewertungsablauf (Werkzeug, 01.12.2026)

`scripts/answer_rating.py` setzt die Regeln oben um:

1. **Bogen erzeugen.** `bogen` liest die Fragedatei und die Läufe mit Antworten
   (`retrieval.jsonl` aus `wipro evaluate --answer`), mischt alle Antworten aller
   Varianten mit festem Seed und vergibt Blindkennungen (`B001` …). `bogen.md` zeigt
   je Antwort Frage, Stichtag, Referenzantwort, `answer_facts`, die Antwort und die
   Quellen im Kontext (zitierte markiert), ohne Variante. `bewertung.csv` hat je
   Blindkennung eine Zeile. `schluessel.json` ordnet Blindkennung, Lauf und Frage
   zu, hält die Eingabe-Hashes fest und bleibt bis zum Abschluss der Bewertung bei
   der Person, die den Bogen erzeugt hat.
2. **Bewerten.** Je Antwort `korrektheit` und `quellenstuetzung` (0–2) oder
   `enthaltung` (`berechtigt` / `unnoetig`, dann ohne Punkte), dazu eine Bemerkung.
   Automatische Hinweise im Bogen (ungültige Zitate, kein Zitat) unterstützen nur.
3. **Technische Ausfälle** (keine Antwort, `technical_failure`) kommen nicht in den
   Bogen; der Schlüssel zählt sie je Lauf und Frage.
4. **Auswerten.** `auswerten` prüft, dass jede Blindkennung genau einmal gültig
   bewertet ist, und berichtet je Lauf und Klasse: Verteilung beider Dimensionen,
   vollständige Erfolge (2/2), berechtigte und unnötige Enthaltungen, technische
   Ausfälle. Erfolgsquote und Quote unnötiger Enthaltungen beziehen sich auf alle
   Fragen, die der Schlüssel für den Lauf vorsieht (bewertet oder technischer Ausfall).
5. **Zwei Prüfende.** Mit zwei Bewertungsdateien berichtet `auswerten`
   Übereinstimmung (Anteil gleicher Werte, quadratisch gewichtetes Kappa je
   Dimension, gleiche Enthaltung) und listet die Abweichungen. Endergebnisse gibt es
   erst mit einer Konsensdatei (`--konsens`) nach Klärung; die Klärung wird in der
   Spalte `bemerkung` festgehalten.

In der Hauptmessung bewertet die zweite Person nur eine vorab gezogene Teilmenge (E56).
Der Konsens ersetzt dann genau diese Zeilen der ersten Person. Mit `--auto` ergänzt
`auswerten` die Validierung der Automatik und deren Erfolgsquoten mit Bootstrap
([Antwortbewertung der Hauptmessung](#antwortbewertung-der-hauptmessung-e27-e56-09122026)).

### Extraktionsqualität (TF1)

Precision, Recall und F1 werden je Zielfeld bestimmt. Ein Treffer benötigt den
richtigen Wert im richtigen Feld mit richtigem Bezugsgegenstand. Normalisierte
Wertübereinstimmung und exakte Belegspanne werden getrennt ausgewiesen.
Bestätigt nicht vorhandene Werte erlauben die Erfassung falscher Zusatzwerte.
Ungeprüfte oder mehrdeutige Referenzen werden separat gezählt und nicht als
negative Beispiele behandelt.

Eigene Annotationen, Redwood und CUAD bleiben getrennte Ergebnisblöcke.
Relationen werden nur dort quantitativ bewertet, wo passende geprüfte
Referenzen vorhanden sind. Die konkreten Normalisierungs- und Zuordnungsregeln
werden vor der Testausführung festgehalten.

**Bewertete Stufen (E36, 10.11.2026).** Die Pipeline unterscheidet nach der
Belegprüfung die Status `confirmed`, `candidate` und `rejected`. Beide Verfahren
werden auf zwei Stufen mit denselben Gold-Referenzen bewertet:

| Stufe | Bewertete Vorhersagen | Beantwortet |
|---|---|---|
| A: Modell (Hauptmass TF1) | alle Funde mit gültigem Textbeleg, vor den Feldregeln | Wie gut extrahiert das Modell selbst? |
| B: Pipeline | Funde nach `field-context-v1` ohne `rejected` (also `confirmed` und `candidate`); zusätzlich Precision und Anzahl nur der `confirmed`-Werte | Was erreicht V3 als Kandidat bzw. als bestätigtes Attribut? |

Stufe A ist das Hauptmass, weil TF1 die Verfahren vergleicht und die
Feldregeln für beide gleich sind. Würde nur nach den Regeln bewertet, könnten
die Regeln Unterschiede zwischen den Modellen verdecken; in der Vorstudie
löste eine reine Regelkontrolle die Entwicklungsfälle bereits vollständig.
Der Unterschied zwischen A und B zeigt den Beitrag der Feldregeln und wird je
Verfahren berichtet. Funde ohne gültigen Textbeleg zählen auf beiden Stufen als
falsch positiv; ihre Anzahl wird getrennt ausgewiesen.

Regelversion, Fenster, Labels, Schwellen und SLM-Prompt werden nur auf
Entwicklungsdokumenten angepasst (Redwood Nimbusforge/Kaldera, CUAD
development) und vor dem Test eingefroren. Die Feldregeln erkennen unter
anderem Dokumenttitel wie „Order Form“ oder „Renewal Order“, die im
Redwood-Generator vorkommen; auf Redwood ist Stufe B deshalb tendenziell
günstiger als auf echten Texten. CUAD und die eigenen EnterpriseRAG-Annotationen
zeigen, wie weit die Regeln übertragbar sind.

**SLM-Extraktion.** `scripts/extract_documents_slm.py` (Logik in
`src/wipro/slm_extraction.py`) bindet ein Ollama-Modell über dieselbe Schnittstelle an wie
GLiNER2: gleiche Wortfenster (384/64), gleiche Feldnamen und -beschreibungen aus dem gemeinsamen
Label-Paket (Default `tf1-v2`; Reproduktion von TF1-v1 mit `--labels-pack tf1-v1`, siehe
[extraktion-labels-tf1-v2.md](extraktion-labels-tf1-v2.md)), danach identische Belegprüfung und
Feldregeln in `extract_document`. Methodenspezifisch und mit dem SLM auszuweisen: Das Modell
kopiert Werte wörtlich (JSON-Schema als Ausgabeformat, Temperatur 0, fester Seed); jeder Wert
wird im Fenster gesucht (exakt, dann ohne Gross-/Kleinschreibung und mit flexiblen Leerzeichen).
Nicht auffindbare Werte bleiben ohne Position und zählen als ungültiger Beleg. Eine Konfidenz
gibt es nicht (konstant 1.0). Für `document_type` wählt das Modell ein Label aus einer festen
Liste; die Liste wird vor dem Test eingefroren. Rohantworten und Manifest (Modell-Digest,
Ollama-Version, Optionen, Prompt-Hash, `labels_pack`) werden neben den Kandidaten gespeichert.

```sh
uv run python scripts/extract_documents_slm.py ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl \
  --model <ollama-tag> --gold ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion \
  --split development --output runs/slm-<modell>-<datum>/candidates.jsonl
```

**GLiNER-Extraktion.** `scripts/extract_documents.py` (Logik in
`src/wipro/gliner_extraction.py`) lädt den lokalen Checkpoint `fastino/gliner2.5-multi-v1`
(Revision `cf5593a5…`, Boundary-Architektur) über `gliner2.AutoExtractor` und nutzt dieselbe
Schnittstelle, dieselbe Dokumentauswahl (`--gold`/`--split`), dasselbe Label-Paket und dieselbe
`document_type`-Labelliste wie das SLM. `document_type` wird zusätzlich als Klassifikation über
das ganze Dokument bestimmt (`classify_text_long`, ein Label, gleiche Fenster); das Label hängt
an jedem `document_type`-Textfund. Wie beim SLM braucht ein Label einen Textbeleg; findet die
Entitätserkennung keinen, wird kein Label berichtet (`label_without_span` im Manifest).
Abhängigkeiten als Extra `extraction` (GLiNER2 2.1.0, torch als CPU-Build).

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run --extra extraction python scripts/extract_documents.py \
  ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl \
  --checkpoint <snapshot-ordner> --model-id fastino/gliner2.5-multi-v1 \
  --gold ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion \
  --split development --threshold 0.5 --output runs/gliner-<datum>/candidates.jsonl
```

**Auswertung.** `scripts/score_extraction.py` (Logik in
`src/wipro/extraction_scoring.py`) bewertet eine Kandidatendatei gegen einen
Goldordner, getrennt nach Split und Stufe (A, B, B_confirmed):

```sh
uv run python scripts/score_extraction.py runs/<lauf>/candidates.jsonl \
  ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion --split test \
  --out runs/<lauf>/tf1-redwood.json
```

Jede Goldquelle (Redwood, CUAD, `annotations/extraktion`) wird einzeln
bewertet. Regeln im Skript:

- Wertvergleich: verschiedene normalisierte Werte je Dokument und Feld
  (Unicode NFKC, Kleinschreibung, Leerzeichen; Daten als ISO-Tag bzw. -Monat aus
  ISO, „1 February 2026“, „February 1, 2026“, „01.02.2026“; Versionen ohne
  Präfix „Version“; Kennungen ohne Leerzeichen). Bei `supersedes_reference`
  gilt auch das Verweisziel (`target`) als richtiger Wert, bei allen Feldern die
  Gold-Alternativen (`aliases`, z. B. Singular und Plural eines Produkts ab Redwood
  0.5.1). Gleiche Goldwerte an
  mehreren Stellen zählen einmal.
- `product_name` (seit 2026-11-15, `--value-norm product-lenient-v1`, Standard): Gold und
  Vorhersage verlieren führende Menge (`48 ×`), Regionspräfix (`EU-West`), Gattungswörter am Ende
  (`servers`, `capacity` …) und Plural-`s`, entsprechend der Annotationsregel product-v2 von
  Redwood 0.5.1. Die Regel ist aus Testfehlern abgeleitet und nachträglich eingeführt; Ergebnisse
  davor entsprechen `--value-norm strict`.
- Exakte Belegspannen werden zusätzlich als `span_exact_*` ausgewiesen.
- `document_type` ist eine Klassifikation: Bewertet wird das Label
  (`normalized_value`), auf Stufe A ebenso. Ein reiner Textfund wie „Invoice“
  trifft nur, wenn er normalisiert dem Label entspricht. Ein Extraktor muss für
  dieses Feld also ein Label aus dem Annotationsschema liefern.
- Seit E42 wird `document_type` als Fachtyp ausgewertet: `scripts/score_document_category.py`
  rechnet das Gold um (Fachtyp-Label = Fachtyp, Formlabel = „kein Fachtyp“ plus Form) und misst
  Fachtyp-Precision/-Recall, „kein Fachtyp“ und Form getrennt
  ([Dokumentform und Fachtyp](extraktion-dokumentform-fachtyp.md)).
- CUAD: Modus `span` gemäss E34; die Rollenwortliste ist vorläufig und wird mit
  `--role-words` auf den Entwicklungsverträgen festgelegt.
- Golddokumente ohne Vorhersage zählen als vollständig verpasst und werden als
  `missing_predictions` gelistet.

Kontrollauf mit den Goldbelegen als Vorhersage (Belegtext als Rohwert): Redwood,
CUAD und die eigenen Annotationen erreichen F1 = 1 in allen Feldern ausser
`document_type` (ohne Label) und, bei den eigenen Annotationen,
`supersedes_reference`, wo Belege auch Kontextstellen wie „updated
requirements“ enthalten.

### Latenz und technische Zuverlässigkeit

Median und p95 werden für Retrieval, Antwortgenerierung und Gesamtablauf
ausgewiesen. Bei V3 zählen Anfrageinterpretation, Prüfung, Entitätsauflösung,
Graphsuche und Filterung vollständig zur Retrievalzeit. Die Einzelstufen werden
zusätzlich protokolliert. Import, Extraktion und Indexaufbau werden als
einmaliger Aufbereitungsaufwand separat gemessen.

Abbrüche und Zeitüberschreitungen werden mit ihrer Häufigkeit und den
vorhandenen Laufzeitdaten separat berichtet. Sie gelten nicht als fachlich
unbeantwortbare Fragen und werden nicht stillschweigend aus dem Laufprotokoll
entfernt. Eine H3-Akzeptanzgrenze wurde vor der Hauptmessung nicht festgelegt;
H3 wird deshalb nur beschreibend berichtet, ohne nachträgliche Grenze (E60). Ergebnisse:
[Latenz der Hauptmessung](#latenz-der-hauptmessung-e29-ausgewertet-14122026).

### Pflegbarkeit

Zwei gemeinsame Änderungsszenarien werden auf vergleichbaren Ausgangsständen
ausgeführt: ein neues Dokument aufnehmen und eine neue Vertragsversion
beziehungsweise einen Nachtrag aufnehmen. Gemessen werden menschliche
Arbeitszeit, technische Laufzeit, manuelle Schritte und notwendige
Nachverarbeitung. Die Korrektur eines extrahierten Attributs wird zusätzlich
für V3 untersucht; bei V1 ist sie nicht anwendbar und wird nicht als Aufwand 0
dargestellt. Das Experteninterview ergänzt diese Messungen, ersetzt sie aber nicht.

## Durchführung

1. Technische Funktionsprüfungen: Tokenlimits, Dimension, Importkonsistenz und Quellenrückführung prüfen.
2. Entwicklungsdaten für BM25, RRF, Gültigkeit und Graphregeln nutzen.
3. Experimentmanifest einfrieren: Codeversion, Datenhashes, Modelle, Dimension, Tokenizer, Präfixe, Erweiterungen, Indizes, Parameter, Hardware, Prompt, Budget und Seeds.
4. Testfragen in vorab festgelegter Reihenfolge bzw. reproduzierbar randomisiert ausführen.
5. Modelle vorladen und fünf Entwicklungsfragen zum Aufwärmen verwenden; diese Zeiten zählen nicht zur regulären Abfragemessung. Modellladezeit gesondert dokumentieren. Drei Messdurchläufe mit vorab festgehaltener wechselnder Variantenreihenfolge ausführen, Anfragen einzeln verarbeiten und keine vollständigen Such- oder Antwortergebnisse wiederverwenden. Antwortqualität anhand des vorab bestimmten ersten Bewertungsdurchlaufs bewerten. Aufwärm- und Cachebedingungen dokumentieren; zusätzliche Kaltstartmessungen nur separat ausweisen.
6. Pro Query Kandidaten, Scores/Ränge, Filtergründe, Graphpfade, finale Chunk-IDs, tatsächlichen Kontext und Antwort speichern. Bei V3 zusätzlich die strukturierte Anfrageinterpretation, ihre Prüfung, Entitätszuordnung und Rückfallauslöser erfassen; Interpretationsprompt und Modellkonfiguration versionieren.
7. Primär gepaarte Qualitätsdifferenzen V3 minus V1 über dieselben Fragen berichten; V2-Vergleiche und V3-Ablationen separat ergänzend ausweisen. Bei Redwood Werte je Geschäftsszenario berichten und die Abhängigkeit der Fragen derselben Zeitachse offenlegen. Zwei Testszenarien rechtfertigen keine breite statistische Verallgemeinerung. Ein geeignetes Unsicherheitsverfahren für weitergehende Aussagen wird vor der Hauptmessung festgelegt; Chunks werden nicht als unabhängige Versuchseinheiten behandelt.
8. Fehlerfälle nach Ursache analysieren: Anfrageinterpretation, Entitätsauflösung, Extraktion, Gruppierung, Zeitnormalisierung, Retrieval, Graph oder Antwortgenerierung. Technische Ausfälle separat von fachlich unzureichenden Belegen ausweisen.

Der Laufzeitvergleich zu H3 ist beschreibend; eine Latenzgrenze wurde nicht vor der
Hauptmessung festgelegt und wird nicht nachträglich gesetzt (E60).
Für die Kontrollgruppe einfacher Faktenfragen ist keine Akzeptanzgrenze vorgesehen.

### Hauptmessung: Ablauf (02.12.2026)

Festgelegt in E51. Skripte unter `scripts/hauptmessung/`, Ausgaben auf dem Server unter
`~/wipro-runs/haupt/<phase>/<auftrag>/` (je `retrieval.jsonl`, `environment.txt`, `time.txt`,
`command.txt`, bei Antworten `answer-config.txt`). Code eingefroren als Kopie von Commit
`d4659f6`, Fragen und Testkatalog aus Redwood `6f4dc66` (gleich wie `53c9105`), EnterpriseRAG
`questions.jsonl` (SHA-256 `c48061f0…`). Jede Phase prüft zuerst den Digest des Antwortmodells,
jeder Auftrag mit Antworten danach die Konfigurations-ID (E50).

| Phase | Inhalt | Dauer (geschätzt) |
|---|---|---|
| `probe` | die fünf Aufwärmfragen pro Variante mit Antworten, V3 ohne Stichtag mit zwei selbst formulierten Fragen | 20 min |
| `entwicklung` | Aufwärmen; V1, V2 nur Retrieval, V3 mit Antworten auf 100 Entwicklungsfragen | 3 h |
| `test-antworten` | Aufwärmen; V1, V2, V3 mit Antworten auf 196 Testfragen, vier Teile abwechselnd | 10.5 h |
| `test-latenz-1` bis `-3` | Aufwärmen; nur Retrieval, Reihenfolge V1–V2–V3, V2–V3–V1, V3–V1–V2 | je 2.5 h |
| `erag` | Aufwärmen; V1, V2, V3 mit Antworten auf 500 Fragen, fünf Teile abwechselnd | 27 h |

**Prüfung auf der Entwicklung (02.12.2026, 10:17–13:10).** Phase `entwicklung`, 100 Fragen,
Muss-Recall@5 / Fragen mit mindestens einem Darf-nicht-Dokument in den Top 5:

| Gruppe | n | V1 | V2 | V3 |
|---|---:|---|---|---|
| bisherige V3-Entwicklung (GPU, 51) | 51 | 0.863 / 46 | 0.843 / 46 | 0.941 / 32 |
| neu im Split 0.5.0 (HALV, MARI, ORR) | 49 | 0.929 / 37 | 0.786 / 34 | 0.959 / 28 |
| alle | 100 | 0.895 / 83 | 0.815 / 80 | 0.950 / 60 |

V3 verhält sich auf den 49 bisher nicht verwendeten Entwicklungsfragen wie auf den 51 bekannten;
keine technischen Fehler, keine Rückfälle, Antwortkonfiguration überall `c7389945…`, Retrieval-Median
44.7 s. Die Top 5 der 51 bekannten Fragen sind identisch mit dem Lauf vom 01.12.2026 (51 von 51).
Kein grober Fehler, also keine Anpassung; die Testphasen liefen ab 13:10 automatisch an
(`waechter.sh`).

**Verlauf der Testphasen.** `test-antworten` 02.12. 13:10–23:22, `test-latenz-1` bis `-3`
02.12. 23:22 bis 03.12. 04:42, alle ohne Fehler. In `erag` liefen Aufwärmen und `v1-01`
(7'306 s) durch; am 03.12. um 07:38 beendete PostgreSQL nach dem Absturz eines Kindprozesses
(`exit code 2`, laut Log der einzige seit dem Containerstart am 11.11.) alle Verbindungen und
startete nach kurzer Wiederherstellung neu. `v2-01` brach dadurch nach 33 von 100 Fragen ab, und
die Kette hielt wie vorgesehen an. Kein Speichermangel, Container nicht neu gestartet. Neustart
mit `kette.sh erag` am 03.12. um 13:47: erledigte Aufträge übersprungen, `v2-01` vollständig neu
gerechnet. Weil auch die Aufwärmaufträge als erledigt gelten, lief der Rest ohne erneutes
Aufwärmen; die `erag`-Laufzeiten sind deshalb nur beschreibend zu verwenden (die Latenzmessung
stützt sich auf `test-latenz-*`).
Am 03.12. um 15:09 brach `v2-01` erneut ab, diesmal nach 67 von 100 Fragen mit „timed out“:
Ein Aufruf an Ollama überschritt das Zeitlimit (Antwort 600 s über `--slm-timeout`, Embedding
300 s). Ollama antwortete schon vorher sehr unregelmässig (in `v1-01` einzelne Antworten mit unter
100 Tokens bis 354 s statt etwa 60 s; Last beim Abbruch rund 25 auf 8 Kernen, Ursache ohne
Systemlogs nicht feststellbar). Neustart um 15:21 mit `EVAL_EXTRA="--slm-timeout 1800"` (neue
Option in `haupt.sh`, steht in `command.txt`). Das Zeitlimit ist ein technischer Parameter und nicht
Teil der Antwortkonfiguration E50; die Konfigurations-ID wird weiterhin je Auftrag geprüft.
Am 03.12. um 21:39 brach `v1-02` ebenfalls nach 67 Fragen ab, trotz 1800 s. Die Ollama-Logs
(`journalctl -u ollama`) zeigen die Ursache: Der llama-server von `gemma4:e4b` führt einen
Prompt-Cache im Arbeitsspeicher (Grenze 8 GiB) und wächst um rund 110 MB je Frage (04.12.,
09:12–09:21: 7.6 → 8.5 GB in 9 Fragen). Nach etwa 50–60 Fragen sind Speicher und Swap voll (frei
750–860 MiB, Swap 240 KiB), Antworten mit 40–65 Tokens brauchen dann rund 300 s, das
Embedding-Modell wird wiederholt neu geladen, und ein `/api/embed`-Aufruf lief nach 5 min 10 s in
das feste Embedding-Zeitlimit von 300 s. Das erklärt, warum alle drei Abbrüche um Frage 66–68 eines
Auftrags lagen (beim ersten Abbruch fiel zusätzlich PostgreSQL aus). Gegenmassnahme ab 04.12.
09:23: `scripts/hauptmessung/ram-waechter.sh` entlädt das Antwortmodell über die Ollama-API
(`keep_alive` 0), sobald der Prozess 10.5 GB überschreitet; Ollama entlädt erst nach der
laufenden Anfrage, die nächste lädt das Modell neu. Modell, Digest und Antwortkonfiguration (E50)
bleiben unverändert; es kostet nur Ladezeit. Neustart von `v1-02` am 04.12. um 09:10. Nicht jeder
Auftrag mit 100 Fragen brach ab (`v2-01` im zweiten Versuch, `v3-01`, Entwicklung V3); wann der
Speicher voll ist, hängt offenbar auch vom übrigen Speicherbedarf auf dem Server ab.
Ab dem Neustart lief `erag` ohne weiteren Abbruch durch; der Wächter entlud das Modell etwa alle
30–40 Minuten. Letzter Auftrag `v3-05` fertig am 05.12. um 15:17 (Dauern V1 7'100–7'900 s,
V2 7'000–7'400 s, V3 11'800–13'100 s je 100 Fragen). `zusammenfassen.sh erag erag`: je Variante
500 Fragen, Antwortkonfiguration überall gültig.
Hinweis zur Phase `probe`: Auf dem Server lief eine frühere Fassung von `haupt.sh`, die Aufträge
heissen dort `v1-2-fragen` bis `v3-2-fragen` statt `v1-probe` bis `v3-probe` (gleiche Fragen).

Ein Auftrag gilt erst mit `DONE` als erledigt; ein abgebrochener Auftrag wird beim nächsten Start
vollständig neu gerechnet. `zusammenfassen.sh` führt die Teile je Variante zusammen und wertet
Retrieval und Testkatalog aus. Die Aufwärmfragen sind die ersten fünf Entwicklungsfragen und
zählen nicht zur Messung.

#### Retrieval der Hauptmessung: gepaarter Bootstrap (Redwood-Test, nachgerechnet 16.12.2026)

`scripts/bootstrap_retrieval.py --cluster family --reference v1` (Quelle `11ae65497ddb`, 2'000
Ziehungen, Seed 0, 95 %) auf `~/wipro-runs/haupt/test-antworten/gesamt/<variante>/retrieval.jsonl`,
196 Fragen in acht Familien. Werte wie im Bericht (Tabelle Retrieval-Qualität).

| Kennzahl | V1 | V2 | V3 | V2 − V1 | V3 − V1 |
|---|---:|---:|---:|---|---|
| Recall@5 | 0.696 | 0.681 | 0.481 | −0.015 [−0.032, +0.007] | −0.215 [−0.312, −0.126] |
| MRR@5 | 0.717 | 0.642 | 0.711 | −0.075 [−0.133, −0.028] | −0.006 [−0.142, +0.119] |
| Muss-Recall@5 | 0.857 | 0.793 | 0.737 | −0.064 [−0.174, +0.025] | −0.120 [−0.239, −0.013] |
| Anteil Fragen mit „darf nicht“ in Top 5 | 0.847 | 0.770 | 0.735 | −0.077 [−0.170, −0.005] | −0.112 [−0.225, −0.029] |

#### Latenz der Hauptmessung (E29, ausgewertet 14.12.2026)

Retrievalzeit je Frage (`elapsed_seconds`, bei V3 einschliesslich Anfrageinterpretation und aller
Suchstufen) aus den drei Latenzdurchläufen, je 196 Testfragen, nur Retrieval, nach fünf
Aufwärmfragen, Commit `d4659f6`, Ollama 0.40.13, keine technischen Fehler. Median und p95 wie
`scripts/summarize_retrieval.py` (p95 linear interpoliert); Quelle auf dem Server
`~/wipro-runs/haupt/test-latenz-*/gesamt/<variante>/summary/analysis.json`.

*Retrieval, Median / p95 in Sekunden.*

| Durchlauf | Reihenfolge | V1 | V2 | V3 |
|---|---|---:|---:|---:|
| `test-latenz-1` | V1–V2–V3 | 0.74 / 0.84 | 0.78 / 0.86 | 29.6 / 35.0 |
| `test-latenz-2` | V2–V3–V1 | 0.75 / 0.84 | 0.80 / 0.90 | 29.7 / 34.9 |
| `test-latenz-3` | V3–V1–V2 | 0.78 / 0.87 | 0.81 / 0.90 | 29.7 / 34.8 |
| alle drei (588) | | 0.75 / 0.85 | 0.80 / 0.89 | 29.7 / 35.0 |

V3-Stufen über alle drei Durchläufe (Median / p95): Interpretation 27.4 / 32.4 s, Filter 1.17 /
1.26 s, Vektorsuche 0.88 / 0.99 s, Entitätsauflösung 0.16 / 0.25 s, Graph 0.095 / 0.144 s, Embedding
0.085 / 0.118 s. Die Reihenfolge ändert die Werte kaum; die Anfrageinterpretation des SLM auf der CPU
macht den Unterschied zu V1 fast vollständig aus.

Gesamtablauf (Retrieval plus `answer_seconds`) gibt es nur aus dem einen Antwortlauf
`test-antworten` (196 Fragen, gleiche Berechnung): Median / p95 V1 41.6 / 52.7 s, V2 36.8 / 50.5 s,
V3 100.5 / 113.6 s. Im Antwortlauf braucht das Retrieval von V3 im Median 42.4 s statt 29.7 s; die
Ursache ist nicht untersucht, die Werte sind nur beschreibend. Eine H3-Akzeptanzgrenze wurde vor der
Hauptmessung nicht festgelegt (E29); H3 wird deshalb nur beschreibend berichtet (E60), die Zahlen
belegen keine interaktive Akzeptabilität.

### Ablation V3-T: Typfilter mit Vertragsfamilie (E52, 05.12.2026)

Nachträgliche Ablation neben dem eingefrorenen V3, nicht als Ersatz. Regel und Ablauf wurden
vor dem Lauf in E52 festgelegt und danach nicht verändert. Commit `99310c8f1dc4`, Schalter
`--type-family`, eigene Konfigurations-ID `f0fde5b8…` (V3: `5454dcbb…`). Nur Retrieval, gleiche
Datenbank, Modelle und Fragedateien wie E51, Ordner `~/wipro-runs/ablation-v3t`. Vorher wurden
die 548 Dateien der Hauptmessung mit SHA-256 erfasst und gesichert; nach dem Einrichten waren sie
unverändert. Lauf 05.12. 15:40–21:46 ohne Abbruch: Entwicklung 3'228 s, Test 196 Fragen,
EnterpriseRAG 2'208–2'744 s je 100 Fragen.

- **Entwicklung (Kontrolle):** Die Regel greift bei 3 von 100 Fragen (alle zum HALV-Rahmenvertrag).
  Recall@5 unverändert 0.698; MRR@5 0.907 → 0.890, weil Nachträge und Order Forms derselben
  Familie den Basisvertrag auf Rang 2–3 verdrängen. Keine Muss-Dokumente verloren, kein neues
  „darf nicht“.
- **Redwood-Test** (196 Fragen, gepaarter Bootstrap über 8 Familien, 2'000 Ziehungen, 95 %; die
  Regel greift bei 97 Fragen, 70 erhalten andere Top 5):

| Metrik | V1 | V3 | V3-T | V3-T − V3 | V3-T − V1 |
|---|---|---|---|---|---|
| Recall@5 | 0.696 | 0.481 | 0.625 | +0.144 [0.058, 0.242] | −0.071 [−0.122, −0.024] |
| MRR@5 | 0.717 | 0.711 | 0.793 | +0.082 [0.012, 0.164] | +0.076 [0.013, 0.146] |
| Muss-Recall@5 | 0.857 | 0.737 | 0.936 | +0.199 [0.077, 0.335] | +0.079 [0.044, 0.109] |
| Anteil Fragen mit „darf nicht“ in Top 5 (tiefer ist besser) | 0.847 | 0.735 | 0.765 | +0.031 [0.000, 0.076] | −0.082 [−0.202, −0.005] |

  Fehlende Muss-Dokumente: V1 33, V3 54, V3-T 15. Recall@5 je Familie (V1 / V3 / V3-T): COL-FJH
  0.935 / 0.558 / 0.732, COL-PDX 0.556 / 0.392 / 0.530, CUS-BRIN 0.721 / 0.648 / 0.648, CUS-CORV
  0.728 / 0.435 / 0.565, CUS-TESS 0.633 / 0.593 / 0.593, GPU-ARC 0.670 / 0.269 / 0.718, LSE-ZRH
  0.673 / 0.356 / 0.610, VEN-NET 0.686 / 0.642 / 0.642. Die Schwäche von V3 lag damit vor allem im
  harten Typfilter; der verbleibende Rückstand bei Recall@5 betrifft COL-FJH und CUS-CORV sowie
  die Graphlücke bei COL-PDX und LSE-ZRH. Dass V3-T leicht mehr „darf nicht“-Dokumente zulässt
  als V3, folgt aus der Regel: Mit der Vertragsfamilie kommen auch ältere Nachträge zurück.
- **EnterpriseRAG** (500 Fragen): identisch mit V3 und V1 (alle Top 5 gleich, Differenzen 0),
  weil die Regel nie greift (keine Frage mit Vertragstyp) und V3 dort immer auf V1 zurückfällt.
  Latenz V3-T nur Retrieval Median 24.1 s, nur beschreibend.

Der Lauf ist auf dem Server unter dem Commit `11ae65497ddb` protokolliert (`COMMIT`,
`src-11ae65497ddb.tar.gz`). Dieser Commit wurde am 06.12.2026 nur in der Commit-Nachricht
geändert und heisst jetzt `99310c8f1dc4`. Der Inhalt ist identisch (gleicher Tree
`732f65de8c98`).

Auswertungen: `zusammenfassen.sh` je Phase im Ablationsordner, Bootstrap mit
`scripts/bootstrap_retrieval.py --reference v3` (Redwood `--cluster family`, EnterpriseRAG
`--cluster question`).

#### Nachtrag: Sensitivitätsanalyse zu V3-T (06.12.2026)

Zusatzauswertung der vorhandenen Testläufe (V1 und V3 aus `test-antworten/gesamt`, V3-T aus
`v3t-test/gesamt`), keine neue Messung. Alle Kennzahlen ausser denen bei k = 5 wurden nach den
Ergebnissen festgelegt. Sie ändern weder die Hauptmetriken (E51) noch die Bewertung der Ablation,
sondern zeigen, wie die Unterschiede zustande kommen. Skript `scripts/sensitivity_v3t.py`.

- **„darf nicht“ bei k = 5 ist strukturell gesättigt.** Ein Fall hat im Median 2 relevante Dokumente
  (davon 1 Muss), aber 9 „darf nicht“-Dokumente. Mindestens drei der fünf Plätze gehen damit an
  andere Dokumente, meist an Nachbarversionen desselben Vertrags. Bei V1 liegt das erste
  „darf nicht“-Dokument in 155 von 196 Fragen auf Rang 1 oder 2: Die alten Versionen sind die
  nächsten Nachbarn. Bei V3 und V3-T kommt es meist aus der Auffüllung (`all_admissible`). Bei V3
  stammt es in 109 von 144 betroffenen Fragen nur von dort, bei V3-T in 106 von 150. Bei 79 bzw. 67
  Fragen liefert der Graph keinen Treffer. Die aufgefüllten Treffer sind fast immer alte Versionen
  (V3 185 von 190 „zeitlich“), die durch die Filter gekommen sind.
- **Kleineres k und Reihenfolge.** Anteil Fragen mit „darf nicht“ (V1 / V3 / V3-T): k = 1
  0.372 / 0.281 / 0.250, k = 2 0.791 / 0.469 / 0.485, k = 3 0.806 / 0.577 / 0.602, k = 5
  0.847 / 0.735 / 0.765. Die Differenz V3-T − V1 wächst von −0.082 (k = 5) auf −0.204 (k = 3,
  Familien-KI [−0.410, −0.032]). Unabhängig von k misst „Muss vor darf nicht“, ob alle
  Muss-Dokumente in den Top 5 stehen und vor dem ersten „darf nicht“-Dokument liegen: V1 0.531,
  V3 0.648, V3-T 0.730. Für das System bleibt k = 5 die massgebliche Grösse, weil der Generator
  fünf Chunks erhält. Ein „darf nicht“-Dokument auf Rang 5 steht ebenfalls im Kontext.
- **Strata.** Die Regel greift bei 97 Fragen. Ausserhalb davon sind V3 und V3-T identisch (keine
  Frage mit anderen Top 5).

| Stratum | n | Metrik | V1 | V3 | V3-T | V3-T − V1 |
|---|---|---|---|---|---|---|
| Regel greift | 97 | Recall@5 | 0.770 | 0.396 | 0.686 | −0.084 |
| | | MRR@5 | 0.677 | 0.518 | 0.683 | +0.006 |
| | | Muss-Recall@5 | 0.835 | 0.505 | 0.907 | +0.072 |
| | | „darf nicht“ | 0.835 | 0.753 | 0.814 | −0.021 |
| Regel greift nicht | 99 | Recall@5 | 0.623 | 0.565 | 0.565 | −0.058 |
| | | MRR@5 | 0.756 | 0.901 | 0.901 | +0.145 |
| | | Muss-Recall@5 | 0.879 | 0.965 | 0.965 | +0.086 |
| | | „darf nicht“ | 0.859 | 0.717 | 0.717 | −0.141 |

  Wo die Regel greift, bringt sie V3 etwa auf das Niveau von V1 (Reparatur). Der Vorsprung bei MRR
  und „darf nicht“ gegenüber V1 stammt aus den Fragen ohne Regel, also aus den Mechanismen des
  eingefrorenen V3 (Intervallfilter, Versionskanten, Graph). Vom Recall@5-Rückstand gegenüber V1
  (−0.071) entfallen −0.043 auf Fragen mit Regel, vor allem COL-FJH (−0.026). −0.028 entfallen auf
  Fragen ohne Regel, vor allem CUS-CORV (−0.019). COL-PDX (−0.004) und LSE-ZRH (−0.011) tragen
  wenig bei.
- **Je Frage (Top 5, besser / schlechter / gleich).** V3-T gegen V1: Recall 14 / 61 / 121,
  MRR 45 / 12 / 139, Muss-Recall 20 / 2 / 174, „darf nicht“ 17 / 1 / 178. V3-T gegen V3:
  Recall und Muss-Recall je 39 / 0 / 157, MRR 33 / 11 / 152, „darf nicht“ 0 / 6 / 190. Die
  Relevanzlabels von Recall@5 sind genau Muss- und „darf“-Dokumente. Von den relevanten
  Dokumenten, die nur V1 in den Top 5 hat, sind 87 „darf“ und 2 Muss. Nur V3-T hat 20 Muss und
  8 „darf“. Der Recall-Rückstand von V3-T besteht also fast nur aus optionalen Dokumenten.
- **Inferenz.** Bootstrap auf Fragenebene (zu optimistisch, weil Fragen einer Familie
  zusammenhängen) und exakter Vorzeichentest über die acht Familienmittel (2⁸ Zuordnungen;
  konservativ, bei drei identischen Familien ist p ≥ 0.0625 für V3-T − V3).

| Differenz (k = 5) | Wert | KI Familie | KI Frage | p Vorzeichen | Familien besser / schlechter |
|---|---|---|---|---|---|
| V3-T − V3 Recall@5 | +0.144 | [+0.058, +0.242] | [+0.096, +0.192] | 0.062 | 5 / 0 |
| V3-T − V3 MRR@5 | +0.082 | [+0.012, +0.164] | [+0.035, +0.127] | 0.125 | 5 / 1 |
| V3-T − V3 Muss-Recall@5 | +0.199 | [+0.077, +0.335] | [+0.138, +0.255] | 0.062 | 5 / 0 |
| V3-T − V3 „darf nicht“ | +0.031 | [+0.000, +0.076] | [+0.010, +0.056] | 0.500 | 0 / 2 |
| V3-T − V1 Recall@5 | −0.071 | [−0.122, −0.024] | [−0.103, −0.038] | 0.039 | 1 / 7 |
| V3-T − V1 MRR@5 | +0.076 | [+0.013, +0.146] | [+0.045, +0.109] | 0.055 | 6 / 2 |
| V3-T − V1 Muss-Recall@5 | +0.079 | [+0.044, +0.109] | [+0.038, +0.122] | 0.016 | 7 / 0 |
| V3-T − V1 „darf nicht“ | −0.082 | [−0.202, −0.005] | [−0.122, −0.041] | 0.094 | 5 / 1 |

  Die Richtung ist in beiden Bootstraps gleich. Auf Fragenebene schliesst kein Intervall 0 ein.
  Im strengsten Test sind gegenüber V1 nur der Gewinn bei Muss-Recall@5 und der Verlust bei
  Recall@5 belegt. MRR und „darf nicht“ bleiben Tendenzen.

**Einordnung.** V3-T behebt den Fehler des harten Typfilters. Weil die Regel aus Testfehlern
abgeleitet ist, gilt das nur als Hinweis, nicht als unabhängiger Nachweis. Gegenüber V1 gewinnt
V3-T Muss-Dokumente und verliert optionale Dokumente. Der Vorteil bei Ranking und alten Versionen
kommt aus dem eingefrorenen V3 und zeigt sich bei Top 3 deutlicher als bei Top 5. Auf
EnterpriseRAG ist keine Aussage möglich, weil die Regel dort nie greift.

#### Nachtrag: Antworten zu V3-T auf den Testfragen (E58, gemessen 09.12.2026)

Damit der Effekt von V3-T auch auf die Antworten messbar ist, wurden die 196 Testfragen mit V3-T
und Antworten gerechnet. Gleicher Ordner und Quellstand wie E52 (`11ae65497ddb`, Tree wie
`99310c8f1dc4`), Antwortkonfiguration E50 (`c7389945…`, wie V3 und V3-G ohne Versionskontext).
Phase `v3t-antworten` in `scripts/hauptmessung/haupt.sh` (fünf Aufwärmfragen mit Antworten, dann
`test-01` bis `test-04`). Der Server-Wrapper `lauf-antworten.sh` pausierte während des Laufs die
pg_cron-Jobs (E55) und aktivierte sie danach wieder. Vorher wurden die 81 Dateien der früheren
V3-T-Phasen mit SHA-256 erfasst (`SHA256-vor-antworten.txt`); nach dem Lauf unverändert.
Lauf 09.12. 15:26–20:48 ohne Abbruch, 4'584–4'883 s je 49 Fragen.

- **Technik.** 196 Fragen, keine technischen Fehler, nichts abgeschnitten, keine ungültigen Zitate,
  zwei Antworten ohne Zitat (Z2-LSE-ZRH-10, Z2-VEN-NET-07). Das Retrieval ist identisch mit dem
  Testlauf aus E52 (Top 5 bei allen 196 Fragen gleich).
- **Gleiche Antworten.** Gegenüber V3 haben 126 Fragen dieselben Top 5. Bei allen 126 ist auch die
  Antwort wörtlich gleich. Unterschiede gibt es also nur dort, wo die Regel den Kontext ändert
  (70 Fragen).

*Redwood-Test, 196 Fragen (Antwortläufe; V1–V3 aus `test-antworten`, V3-G aus E53).*

| Variante | Recall@5 | MRR@5 | Muss-Recall@5 | „darf nicht“ | Chunks | Kontexttokens | Zitate je Antwort | ohne Zitat | Retrieval Median | Antwort Median | Antwort p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| V1 | 0.696 | 0.717 | 0.857 | 0.847 | 5.00 | 1'480 | 1.87 | 3 | 1.1 s | 40.5 s | 51.6 s |
| V2 | 0.681 | 0.642 | 0.793 | 0.770 | 5.00 | 1'432 | 2.04 | 1 | 1.2 s | 35.6 s | 48.9 s |
| V3 | 0.481 | 0.711 | 0.737 | 0.735 | 5.00 | 1'761 | 1.75 | 1 | 42.4 s | 56.6 s | 69.0 s |
| V3-T | 0.625 | 0.793 | 0.936 | 0.765 | 5.00 | 1'687 | 1.71 | 2 | 41.0 s | 54.5 s | 64.1 s |
| V3-G ohne Versionskontext | 0.607 | 0.793 | 0.936 | 0.510 | 3.84 | 1'296 | 1.60 | 1 | 42.1 s | 49.8 s | 65.0 s |
| V3-G mit Versionskontext | 0.607 | 0.793 | 0.936 | 0.510 | 3.84 | 1'296 | 1.60 | 0 | 40.4 s | 47.5 s | 62.8 s |

*Grobe Wortprüfung gegen `answer_facts`* (`scripts/compare_v3_runs.py`; Zeichenkettenvergleich,
keine Bewertung nach E27). „Voll korrekt“ heisst: alle Muss-Werte genannt, kein ungültiger Wert.

| Variante | erwartete Werte genannt | ungültige Werte genannt | voll korrekt |
|---|---:|---:|---:|
| V1 | 190 / 203 | 83 / 454 | 112 / 196 |
| V2 | 186 / 203 | 70 / 454 | – |
| V3 | 173 / 203 | 88 / 454 | 117 / 196 |
| V3-T | 189 / 203 | 61 / 454 | 134 / 196 |
| V3-G ohne Versionskontext | 191 / 203 | 59 / 454 | 138 / 196 |
| V3-G mit Versionskontext | 189 / 203 | 61 / 454 | – |

Je Frage („voll korrekt“, besser / schlechter): V3-T gegen V3 19 / 2, V3-T gegen V1 45 / 23,
V3-G ohne Versionskontext gegen V3-T 14 / 10. Muss-Recall@5 je Klasse (V1 / V3 / V3-T): Z1
0.80 / 0.68 / 0.92, Z2 0.88 / 0.67 / 0.94, Z3 0.86 / 0.82 / 0.93, F 0.89 / 0.84 / 0.95, K 1.0 bei
allen, W 0.25 / 0.67 / 0.67.

**Einordnung.** Die Wortprüfung zeigt dieselbe Richtung wie das Retrieval: V3-T nennt deutlich
mehr erwartete und weniger ungültige Werte als V3, gegenüber V1 etwa gleich viele erwartete und
weniger ungültige. Die Prüfung ist grob: Ein alter Wert, der korrekt als Vorgeschichte genannt
wird, zählt als Fehler, Umschreibungen werden nicht erkannt. Kein Bootstrap, keine Aussage über
Richtigkeit. Weil die Regel aus Testfehlern stammt, gilt auch hier nur ein Hinweis. Die Bewertung
nach E27 steht unter [Antwortbewertung der Ablationen](#antwortbewertung-der-ablationen-v3-t-und-v3-g-e59-11122026).

Auswertung: `zusammenfassen.sh v3t-antworten test` im Ablationsordner (Ergebnis in
`v3t-antworten/gesamt/v3t`, SHA-256 von `retrieval.jsonl` beginnt mit `48690df904c1`).

### Einordnung gegenüber der Literatur und Ablation V3-G (E53, 07.12.2026, gemessen 08.12.2026)

Anlass: Der Vorsprung von V3 gegenüber V1 ist kleiner als nach HybridRAG (Sarmah et al. 2024),
VersionRAG (Huwiler et al. 2025) und TA-RAG (Lau et al. 2025) erwartet. Die Vergleiche stützen
sich auf die Kurzfassungen der Arbeiten, nicht auf eine Volltextprüfung.

- **V3 ist ein Kandidatenfilter mit Graph-Vorauswahl, kein GraphRAG im Sinn der Arbeiten.** Der Graph
  liefert keinen Inhalt für die Antwort (Anti-Ziel E16), die Rangfolge ist die Cosine-Suche von V1.
  Der Graph ist dünn: 46 `DESCRIBES`, 72 `HAS_PARTY`, 234 `REFERENCES` (219 aus E47, 15 Tickets aus
  E49), 13 Versionskanten. Bei 79 (V3) bzw. 67 (V3-T) von 196 Testfragen liefert er keinen Treffer. Versionen sind Kanten mit
  `changed_terms`, nicht abrufbare Änderungsinhalte wie in VersionRAG.
- **Redwood prüft kaum, was ein Graph besser kann.** Jede Frage nennt eine Entität und fragt nach einem
  Wert zu einem Stichtag innerhalb einer Zeitachse (Z1–Z3, W, F, K). Das ist ein Intervallfilter auf
  bestätigten Attributen; Mehrschrittfragen über Verträge oder Parteien, Versionslisten und
  Änderungsfragen gibt es nicht. Deshalb trägt der Zeitfilter (A1) den Gewinn, der Graph (A2) weniger.
- **Die Hauptmetrik verdeckt den Nutzen.** „Darf nicht“ ist bei k = 5 gesättigt (Median 9 solcher
  Dokumente je Frage), der Recall@5-Rückstand besteht fast nur aus optionalen Dokumenten (siehe
  Sensitivitätsanalyse). Die Arbeiten messen Antwortgenauigkeit; die Antwortbewertung der Hauptmessung
  (E27) ist der vergleichbare Massstab.
- **Restfehler stammen aus dem Auffüllen** (Entwicklung nach E48: 40 von 44 ungültigen Dokumenten).

**Ablation V3-G (E53, gemessen 08.12.2026).** Zwei Schalter, beide aus im eingefrorenen V3 und in
V3-T: `--fill-graph-only` (kein Auffüllen von ausserhalb, sobald die Graphsuche zulässige Dokumente
erreicht) und `--version-context` (bestätigte `AMENDS`/`SUPERSEDES`-Kanten der Kontextdokumente als
Zusatzblock im Antwortprompt, eigene Antwortkonfiguration). Ablauf: V3-G = V3-T + `--fill-graph-only`,
Retrieval auf Entwicklung, Test und EnterpriseRAG; Antworten auf den 196 Testfragen ohne und mit
`--version-context`. Der Faktenblock zählt nicht zum Kontextbudget der Quellen (so gemessen; seit
14.12.2026 steht seine Grösse als `facts_tokens` im Antwortrecord). Die CLI lehnt `--version-context`
ohne `--answer`, mit `--no-graph` oder ausserhalb von `--variant v3` ab. Phasen `v3g-*` in `scripts/hauptmessung/haupt.sh`, Einrichtung
`ablation-einrichten.sh <commit> <tar> v3g`. Bericht neben V3 und V3-T, nicht als Ersatz. Die Regel
wurde vor dem Lauf festgelegt und nach den Ergebnissen nicht angepasst.

*Durchführung.* Ordner `ablation-v3g` auf dem Server, Quellstand Commit `ba6cd166e3a6` (gleicher
Tree wie `27e7294`, Diff leer). Hauptmessung und V3-T-Ordner blieben unverändert (SHA-256-Liste vor
der Ablation). Phasen: Entwicklung 3'077 s, Test 5'874 s, Antworten ohne Versionskontext vier Teile
zu 4'415 bis 4'722 s, Antworten mit Versionskontext vier Teile zu 4'276 bis 4'585 s, EnterpriseRAG
fünf Teile zu je rund 2'150 bis 2'500 s. Die Kette lief am 07.12.2026 ab 10:08 und stoppte am
07.12.2026 um 18:53 beim Aufwärmen von `v3g-antworten`: `check_answer_config.py` verlangte die
Konfigurations-ID von E50, V3-G mit `--version-context` hat aber absichtlich eine eigene. Das war
ein Fehler der Prüfung, nicht des Laufs. Die Prüfung erhielt den Schalter `--own-config` (eine
einheitliche ID, verschieden von E50; Systemprompt-Hash bleibt eingefroren), `haupt.sh` setzt ihn
bei `--version-context`. Danach lief die Kette am 08.12.2026 ab 09:23 durch (fertig 17:45), ohne
technische Fehler. Der Fix kam nach dem Commit der Messung ins Repository (`4ac3e66`,
`ffe7f32`); der Server-Lauf nutzte dieselben Änderungen als lokale Kopie (`haupt.sh.vor-fix` als
Sicherung). Die Läufe vor dem Stopp (Entwicklung, Test, Antworten ohne Versionskontext) waren nicht
betroffen.

*Retrieval Redwood-Test (196 Fragen, Bootstrap über acht Familien, 95 %-Intervall).*

| Metrik | V1 | V3 | V3-T | V3-G | V3-G − V3-T | V3-G − V1 |
|---|---|---|---|---|---|---|
| Recall@5 | 0.696 | 0.481 | 0.625 | 0.607 | −0.018 [−0.035, −0.004] | −0.089 [−0.134, −0.051] |
| MRR@5 | 0.717 | 0.711 | 0.793 | 0.793 | ±0.000 | +0.076 [+0.013, +0.146] |
| Muss-Recall@5 | 0.857 | 0.737 | 0.936 | 0.936 | ±0.000 | +0.079 [+0.044, +0.109] |
| „darf nicht“ | 0.847 | 0.735 | 0.765 | 0.510 | −0.255 [−0.470, −0.081] | −0.337 [−0.577, −0.130] |

- **Ungültige Dokumente.** Der Anteil Fragen mit mindestens einem „darf nicht“-Dokument in den Top 5
  sinkt gegenüber V3-T um 0.255. Das bestätigt den Befund aus E53 (Auffüllen als Hauptquelle). Mit
  0.51 bleibt er hoch. Die Intervalle sind breit (acht Familien).
- **Ranking und Muss-Dokumente** sind identisch zu V3-T. Gegenüber V1 bleiben MRR und Muss-Recall
  besser, Recall@5 schlechter.
- **Kleinerer Kontext.** In 113 von 196 Fragen stehen weniger als fünf Chunks im Kontext
  (Mittel 3.84 Chunks). Recall@5 wird mit weniger Plätzen erreicht; deshalb sinkt er
  leicht gegenüber V3-T. Die Zahl der Chunks im Kontext ist als eigene Kennzahl zu berichten.
- **Entwicklung (100 Fragen, Kontrolle vor dem Testlauf).** Recall@5 0.652 (V3 und V3-T 0.698),
  MRR 0.890 (wie V3-T), 338 Graphtreffer, 0 aufgefüllt; Anteil ungültiger Dokumente in den Klassen
  F und Z1 etwa 0 (V3 und V3-T: 0.6 bzw. 0.85). Keine technischen Fehler, keine Rückfälle.
- **Antwortläufe (196 Fragen).** Beide Läufe: keine technischen Fehler, nichts abgeschnitten,
  keine ungültigen Zitate; eine Antwort ohne Zitat im Lauf ohne Versionskontext, keine im Lauf mit.
  Das Retrieval ist in beiden Läufen identisch (gleiche Kennzahlen).
- **Wirkung des Versionskontexts auf die Antworttexte.** Bei 132 von 196 Fragen gibt es bestätigte
  Versionskanten der Kontextdokumente (im Mittel 1.04 Sätze je Frage); bei den übrigen 64 sind beide
  Antworten wörtlich gleich. Von den 132 Antworten mit Zusatzblock unterscheiden sich 112 im Text,
  20 sind gleich geblieben. Zitate (Mittel 1.60 je Antwort) und Kontexttokens der Chunks (Mittel
  1'296) sind gleich, die mediane Antwortzeit ist 47.5 s gegenüber 49.8 s. Ob die geänderten
  Antworten richtiger oder falscher sind, ist damit nicht gesagt.

*EnterpriseRAG (500 Fragen, Bootstrap über Fragen).* V1, V3, V3-T und V3-G sind in allen vier
Kennzahlen identisch (Recall@5 0.658, MRR@5 0.621, Muss-Recall@5 0.806, „darf nicht“ 0.469). Wie bei
V3-T ist dort keine Aussage über den Graphen möglich, weil die Regeln nie greifen; V3-G schadet
nicht.

**Einordnung V3-G.** Der Gewinn liegt in weniger ungültigen Dokumenten im Kontext, ohne dass Ranking
und Muss-Recall leiden. Der Preis ist ein kleinerer Kontext und etwas weniger Recall@5. Ob der
Versionskontext die Antworten verbessert, zeigt die Antwortbewertung nach E27 (siehe
[Antwortbewertung der Ablationen](#antwortbewertung-der-ablationen-v3-t-und-v3-g-e59-11122026)). Auswertungen: `zusammenfassen.sh v3g-test test`,
`v3g-antworten-ohne test`, `v3g-antworten test`, `v3g-erag erag`; Bootstrap mit
`scripts/bootstrap_retrieval.py` (`--reference v1` bzw. `--reference v3t`); Ergebnisse als
`ci.json` in `v3g-test` und `v3g-erag` auf dem Server.

**Ausblick (nicht umgesetzt):** Fragetypen, die den Graphen fordern
(Versionslisten, Änderungsfragen, Fragen über mehrere Verträge) bräuchten einen neuen, getrennt
ausgewiesenen Datensatz im Redwood-Repository.

### Antwortbewertung der Hauptmessung (E27, E56, 09.12.2026)

Verfahren: [Antwortbewertung](antwortbewertung.md), Abschluss E57. Bewertet sind alle 2'088
Testantworten (Redwood 3 × 196, EnterpriseRAG 3 × 500) ohne technische Ausfälle. Die Automatik war
vor der menschlichen Bewertung eingefroren (Konfigurations-ID `699f78514169…`).

**Menschliche Referenz.** Verblindete Stichprobe mit 75 Antworten (25 Fragen mit je drei Varianten).
Bruno bewertete alle, Cyrill unabhängig 30. Übereinstimmung auf diesen 30:

- Korrektheit 27 von 27 gleich (Kappa 1.0).
- Quellenstützung 24 von 27 gleich. Das Kappa ist nicht aussagekräftig, weil Cyrill überall 2 vergab.
- Enthaltung 27 von 30 gleich, Erfolg (2/2) 29 von 30.

Abweichungen gab es bei drei Fragen: qst_0115 (B08, B52) und Z2-COL-PDX-06 V1 (B42) mit
Quellenstützung 1 gegen 2 sowie qst_0242 (B20, B28, B66) mit `unnoetig` gegen `berechtigt`. Im Konsens
gelten bei der Quellenstützung Cyrills Werte. Bei qst_0242 gilt nach der Regel `unnoetig`, weil die
Frage beantwortbar ist. Cyrill bewertete vermutlich gegen den Kontext. Dort fehlte das Gold-Dokument
(Recall 0), die Antworten verweigern also ehrlich. Die Referenz ist der Konsens bei den 30 und Brunos
Bewertung bei den übrigen 45.

Nachträge zu Brunos Bogen. Seine Quellen waren auf 1'500 Zeichen gekürzt (Cyrill erhielt den vollen
Text). B07 und B64 korrigierte er während der Bewertung nach Einsicht in den vollen Quelltext auf 2/2.
Zwei Paare identischer Antworten hatte er unterschiedlich bewertet (qst_0409 B10/B13, qst_0357
B04/B48). Er setzte beide Paare nach der ersten Validierung einheitlich auf 1/1. Erfolg und Kappa der
Korrektheit bleiben dadurch gleich. Die Quellenstützung bei EnterpriseRAG sinkt gegenüber der ersten
Validierung von 32 auf 30 gleiche Werte (Kappa 0.28 auf 0.19), mit dem Konsens auf 28.

**Validierung der Automatik** (gegen die Referenz, Intervalle Wilson 95 %):

| | Redwood | EnterpriseRAG |
|---|---|---|
| Antworten | 30 | 45 |
| Falsche Erfolge | 1 von 22 (4.5 %, [0.8, 21.8]) | 2 von 10 (20 %, [5.7, 51.0]) |
| Falsche Misserfolge | 3 von 8 (37.5 %, [13.7, 69.4]) | 11 von 35 (31.4 %, [18.6, 48.0]) |
| Korrektheit gleich, Kappa | 29 von 30, 0.97 | 18 von 41, 0.38 |
| Quellenstützung gleich, Kappa | 22 von 30, 0.00 | 28 von 41, −0.03 |
| Schwelle (höchstens 10 % falsche Erfolge, Kappa ab 0.6) | erfüllt | verletzt |

Nach der vorab festgelegten Regel berichtet Redwood die Automatik. EnterpriseRAG berichtet die
Stichprobe. Offizielle Metriken und Automatik sind dort ergänzend.

- **Redwood.** Die Korrektheit stimmt fast immer. Die Automatik ist bei der Quellenstützung strenger,
  weil die Regel ein zitiertes Muss- oder Darf-Dokument verlangt. Beide Personen bewerteten nach dem
  Inhalt. Die Erfolgsquoten der Automatik sind daher eher zu tief (Stichprobe 22 gegen 24 Erfolge).
- **EnterpriseRAG.** Von 23 Abweichungen bei der Korrektheit liegt die Automatik 20-mal eine Stufe
  tiefer, einmal zwei Stufen tiefer (B38) und zweimal eine Stufe höher. Die offizielle Bewertung gibt
  2 nur bei 100 % Vollständigkeit. Eine falsche Antwort unter 50 % Vollständigkeit wird 0, die
  Personen gaben hier 1. Die zwei falschen Erfolge stammen von qst_0493 (`info_not_found`, B53 und
  B60). Die Antwort sagt, die Angabe stehe nicht in den Quellen. Die offizielle Bewertung wertet das
  als korrekt und vollständig, Bruno gab Korrektheit 1. Cyrills fünf Abweichungen liegen alle eine
  Stufe tiefer.
- **Identische Antworten** (Hinweis von Cyrill, PR #34). Bei EnterpriseRAG fällt V3 immer auf V1
  zurück, alle 500 Antworten sind identisch. In der Stichprobe sind 59 der 75 Antworten verschieden.
  Die 16 Duplikate sind alle EnterpriseRAG-Antworten (14 Paare V1/V3, eine Dreiergruppe mit V2). Zählt
  jede verschiedene Antwort einmal, hat EnterpriseRAG 1 von 5 falschen Erfolgen und Kappa 0.32
  (Vertreter: erste Blindkennung). Mit V1 als Vertreter sind es 1 von 6 und Kappa 0.36. Die Schwelle
  bleibt in beiden Fällen verletzt, Redwood bleibt gleich.
- **Rauschen der Automatik.** Für die 500 identischen Antwortpaare V1/V3 unterscheidet sich das
  offizielle Urteil richtig/falsch 11-mal. Die daraus abgeleitete Korrektheit unterscheidet sich
  21-mal, der Erfolg 10-mal.

**Redwood-Test** (Automatik, Erfolgsquote 2/2 in %, gepaarter Bootstrap über 8 Familien, 2'000
Ziehungen, 95 %):

| Klasse | Fragen | V1 | V2 | V3 |
|---|---:|---:|---:|---:|
| Z2 | 100 | 89.0 | 82.0 | 61.0 |
| Z1 | 25 | 56.0 | 72.0 | 76.0 |
| Z3 | 28 | 39.3 | 50.0 | 75.0 |
| F | 19 | 73.7 | 68.4 | 84.2 |
| K | 18 | 88.9 | 88.9 | 94.4 |
| W | 6 | 33.3 | 50.0 | 83.3 |
| **Alle** | 196 | **74.5** | **74.5** | **70.9** |

Differenzen: V3 − V1 −3.6 Prozentpunkte [−19.1, +12.4], V3 − V2 −3.6 [−19.2, +12.9], V2 − V1 0.0
[−2.2, +2.0]. In der Stichprobe (10 Fragen, menschliche Referenz) liegen V1, V2 und V3 bei 60, 90 und
90 %.

V3 ist in allen Klassen ausser Z2 besser als V1. Bei Z2 verliert V3 32 Fragen und gewinnt 4. In 27
der 32 fehlt das Muss-Dokument im Kontext. Das V3-Protokoll nennt jedes Mal den harten
`document_type`-Filter als einzigen Ausschlussgrund. Betroffen sind 18 Nachträge, 5
Equipment-Lease-Basisverträge, 3 Order Forms und eine gescannte Anpassungsmitteilung. Das ist
derselbe Befund wie bei der Ablation V3-T. Zum Zeitpunkt dieser Bewertung hatte V3-T keine Antworten;
sie wurden mit E58 nachgerechnet und mit E59 bewertet (siehe
[Antwortbewertung der Ablationen](#antwortbewertung-der-ablationen-v3-t-und-v3-g-e59-11122026)).

**EnterpriseRAG** (500 Fragen, in %):

| | V1 | V2 | V3 |
|---|---:|---:|---:|
| Correctness (offiziell) | 44.0 | 53.2 | 44.2 |
| Completeness (offiziell) | 44.2 | 52.0 | 43.5 |
| Gesamtwert (offiziell, Completeness wenn korrekt) | 34.1 | 42.7 | 33.9 |
| Erfolg 2/2, Stichprobe (15 Fragen, menschliche Referenz) | 40.0 | 46.7 | 40.0 |
| Erfolg 2/2, Automatik (ergänzend) | 19.6 | 24.2 | 18.8 |

Gepaarter Bootstrap über Fragen: Correctness V2 − V1 +9.2 Prozentpunkte [+5.2, +13.0], V3 − V1 +0.2
[−1.2, +1.4]. Die Differenz V3 − V1 ist reines Rauschen der Bewertung, weil die Antworten identisch
sind. Massgeblich ist nach der vorab festgelegten Regel die Stichprobe. Dort erzielt V2 einen Erfolg
mehr als V1 und V3 (7 gegen 6 von 15, gegenüber V1 zwei Fragen gewonnen und eine verloren).

**Bezug zu H1.** In der eingefrorenen Form ist H1 nicht bestätigt. Auf Redwood ist V3 insgesamt nicht
besser als V1, der Unterschied ist nicht gesichert. Auf EnterpriseRAG ist V3 gleich V1. In der
Stichprobe erzielt V2 einen Erfolg mehr, auch die ergänzende offizielle Bewertung ergibt für V2 die
höchsten Werte.

**Grenzen.** Die zweite Person bewertete nur 30 Antworten. Die EnterpriseRAG-Stichprobe umfasst 15
Fragen, Redwood 8 Familien. Die Intervalle sind deshalb breit. Die Wilson-Intervalle behandeln jede
Antwort als unabhängig. Die drei Varianten einer Frage und die identischen Texte hängen aber
zusammen.

Dateien unter `results/hauptmessung/antwortbewertung/` (nicht im Repository): `ergebnis.json`,
`konsens.csv`, `referenz.csv`, `auto/`. Aufruf:

```bash
A=results/hauptmessung/antwortbewertung
python scripts/answer_rating.py auswerten $A/schluessel/schluessel.json \
  --questions ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/questions.jsonl \
  --questions data/enterpriserag-full/questions.jsonl \
  --bewertung $A/bogen-bruno/bewertung.csv --bewertung $A/bogen-cyrill/bewertung.csv \
  --konsens $A/konsens.csv --auto $A/auto/auto.csv --out $A/ergebnis.json
```

### Antwortbewertung der Ablationen V3-T und V3-G (E59, 11.12.2026)

Vor der Bewertung festgelegt (E59). Bewertet wurden die drei Antwortläufe auf den 196 Redwood-Testfragen:
V3-T (E58), V3-G ohne und V3-G mit Versionskontext (E53). Nur die eingefrorene Automatik
(`699f78514169…`, unverändert), keine Handbewertung. V1–V3 aus der Hauptmessung kommen vollständig
aus dem Cache. 83 neue LLM-Urteile, keine technischen Fehler. Erfolg heisst K 2 und Q 2.

*Erfolgsquote der Automatik in %, Redwood-Test (196 Fragen).*

| Klasse | n | V1 | V2 | V3 | V3-T | V3-G ohne | V3-G mit |
|---|---:|---:|---:|---:|---:|---:|---:|
| Z1 | 25 | 56.0 | 72.0 | 76.0 | 92.0 | 92.0 | 88.0 |
| Z2 | 100 | 89.0 | 82.0 | 61.0 | 85.0 | 88.0 | 90.0 |
| Z3 | 28 | 39.3 | 50.0 | 75.0 | 75.0 | 75.0 | 71.4 |
| F | 19 | 73.7 | 68.4 | 84.2 | 94.7 | 94.7 | 89.5 |
| K | 18 | 88.9 | 88.9 | 94.4 | 94.4 | 88.9 | 88.9 |
| W | 6 | 33.3 | 50.0 | 83.3 | 83.3 | 83.3 | 83.3 |
| **alle** | 196 | 74.5 | 74.5 | 70.9 | 86.2 | 87.2 | 86.7 |

*Gepaarter Bootstrap über die acht Familien (2'000 Ziehungen, Seed 0, 95 %-Intervall, Prozentpunkte)
und Fragen besser / schlechter.*

| Vergleich | Differenz | Intervall | besser / schlechter |
|---|---:|---|---:|
| V3-T − V3 | +15.3 | [+6.2, +24.1] | 31 / 1 |
| V3-T − V1 | +11.7 | [+3.4, +20.6] | 36 / 13 |
| V3-G ohne − V3-T | +1.0 | [0.0, +2.2] | 5 / 3 |
| V3-G mit − V3-G ohne | −0.5 | [−3.3, +1.9] | 2 / 3 |
| V3-G mit − V1 | +12.2 | [+5.4, +19.5] | – |

- **Der Typfilter war der Hauptfehler von V3.** V3-T holt in Z2 24 Punkte auf (61 → 85) und verliert
  nur eine Frage gegenüber V3. Gegenüber V1 ist V3-T insgesamt besser, vor allem in Z1, Z3, F und W.
  In Z2 bleibt V1 knapp vorne (89 gegen 85).
- **V3-G bringt bei den Antworten kaum etwas.** Weniger ungültige Dokumente im Kontext (E53) ändern
  die Erfolgsquote nur um +1.0 Punkt. Der Versionskontext ändert 112 Antworttexte, die Erfolgsquote
  aber nicht (−0.5, Intervall über 0).
- **Einordnung.** Nachanalyse, keine Bestätigung von H1: Die Regel von V3-T stammt aus Fehlern auf
  denselben Testfragen. Die Intervalle beruhen auf nur acht Familien.
- **Grenzen.** Die Automatik ist nur an V1–V3 validiert (Redwood 4.5 % falsche Erfolge, E57). Für
  Antworten mit Versionskontext ist sie nicht eigens geprüft. Eine Zufallsstichprobe von Hand wäre zu
  klein gewesen, um die 10 %-Grenze zu prüfen (E59).

Ergebnisse in `results/ablationen/antwortbewertung/` (`auto.csv`, `auto.json`, `ergebnis.json`, Cache
`llm-urteile.jsonl`). Eingaben: SHA-256 V3-T `48690df904c1…`, V3-G ohne `4cc898d69139…`, V3-G mit
`5e73dc1e6b54…`. Befehl wie in der Hauptmessung (`answer_rating.py auto` mit den Labels `rw-v1` bis
`rw-v3`, `rw-v3t`, `rw-v3g`, `rw-v3gv`), Zusammenfassung mit `auto_summary`.

## Arbeitsstand Messumgebung und Akzeptanzgrenzen (09.11.2026)

> Historischer Stand. Überholt sind die offenen Punkte zu Modellvariante und Messumgebung: Das
> Antwortmodell ist mit E50 eingefroren (`gemma4:e4b`, Q4_K_M, Ollama 0.40.13), gemessen wurde auf
> dem Projektserver (Linux, 8 CPU-Kerne, keine GPU, 15 GB RAM; siehe [Reproduktion](reproduktion.md)
> und [Performance](performance.md)). Eine H3-Akzeptanzgrenze wurde nicht festgelegt; H3 ist beschreibend (E60).

Der lokale Entwicklungsrechner hat einen Apple M1 Max mit 32 GiB gemeinsamem
Arbeitsspeicher. Das ist kein Nachweis der Leistungsdaten der Ziel-VM.
Der SSH-Alias `hslu-wipro` verweist auf einen internen HSLU-Host; dessen Name
war bei der Prüfung nicht auflösbar. CPU/vCPU, RAM, GPU/VRAM, Speicherplatz,
Betriebssystem und Modellruntime der VM bleiben zu erheben.

Für die Modellwahl wurden die offiziellen Karten und Metadaten von
[Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507)
(Revision `cdbee75f17c01a7cc42f958dc650907174af0554`) und
[Gemma 4 E4B IT](https://huggingface.co/google/gemma-4-E4B-it)
(Revision `4ecc2ba63bcac23ba4a767fc87025b1450f84c9c`) gelesen.
Qwen ist ein textbasiertes Modell mit rund 4,02 Milliarden Parametern und
verwendet ausschliesslich den Modus ohne zusätzliche Denksequenz. Gemma E4B
enthält trotz der Bezeichnung insgesamt rund 8 Milliarden Parameter;
Aktivierungs- und Laufzeitspeicher kommen zu den Gewichten hinzu. Aus
Parameterzahl oder lokal vorhandenem Cache wird keine VM-Laufzeitzusage
abgeleitet. Gemäss vorläufiger Nutzerpräferenz vom 09.11.2026 ist Gemma 4 als Modellfamilie
vorgesehen; Qwen bleibt lediglich ein zuvor geprüfter Kandidat. Im TF1-Extraktionstest
vom 01.12.2026 lag `qwen3:4b-instruct-2507` gesichert hinter Gemma 4 E4B (siehe
[Qwen3-4B im TF1-Vergleich](extraktion-gliner-massnahmen.md#zweites-slm-qwen3-4b-lauf-01122026-bewertung-02122026)). Die konkrete
Gemma-4-Variante samt Revision, Quantisierung, Runtime und Tokenizer bleibt bis
zur gemeinsamen VM-Prüfung offen (→ festgelegt mit E50: `gemma4:e4b`, Digest `dc35e8d9c606…`, Q4_K_M, Ollama).

**Gemeinsame Festlegung vom 09.11.2026 (E28):** Einfache Faktenfragen dienen
als Kontrollgruppe, um mögliche Nachteile der zusätzlichen V3-Verarbeitung
sichtbar zu machen. Der bisherige Vorschlag von 5 Prozentpunkten wird verworfen.
Recall@5 und die gepaarten Differenzen V3 minus V1 werden beschreibend berichtet.
Ein formaler Nichtunterlegenheitsnachweis oder die Behauptung nachgewiesener
Gleichwertigkeit ist damit nicht verbunden. Die Aufgabenstellung v1 (E61) verlangt
keine formale H2-Prüfung.

**Gemeinsame Festlegung vom 09.11.2026 (E29):** Für H3 werden zunächst
Median und p95 von Retrieval und Gesamtablauf zwischen V1 und V3 verglichen;
die Antwortgenerierung und die Einzelstufen werden wie vorgesehen zusätzlich
protokolliert. Anfrageinterpretation und alle weiteren V3-Suchstufen zählen
vollständig zur Retrievalzeit. Die vorgeschlagenen 5 Sekunden sind nicht
übernommen. Eine konkrete Akzeptanzgrenze wird später gemeinsam mit der
Messumgebung besprochen. Bis dahin bleibt die Akzeptanzbewertung offen;
Laufzeitwerte allein belegen keine interaktive Akzeptabilität. Falls eine
formale Bewertung anhand einer Grenze vorgesehen wird, ist diese vor der
Hauptmessung festzulegen und nicht nachträglich an Testresultate anzupassen.
Nachtrag 14.12.2026: Eine solche Grenze wurde nicht festgelegt; H3 bleibt beschreibend (E60).

## Abnahmekriterien und Grenzen

Vor einem gültigen Vergleich müssen Importkonsistenz, Tokenizerprüfung, einheitlicher Modellstand, vollständige Provenienz und eingefrorene Parameter nachgewiesen sein. Der dokumentierte SQL-Entwurf allein erfüllt diese Kriterien noch nicht.

Ein Qualitätsgewinn ist erst nach Messung zu behaupten. Höhere Antwortqualität mit grösserem Kontextbudget ist kein fairer Hauptvergleich. Ein besserer allgemeiner Recall belegt noch keine korrekte zeitliche Versionsauswahl. V3 muss seine zusätzlichen Laufzeit- und Pflegekosten ausweisen.

Zeitplanbezug: Experiment und Metriken in KW 43 (`Tabelle1!D10`), erste Messung in KW 45 (`D12`), Feature Freeze in KW 48 (`D15`), Hauptbenchmark in KW 49 (`D16`). Ist-Stand je Woche steht seit 14.12.2026 in `Zeitplan.xlsx` (Spalte F); Aufgabenstellung v1 (E61) und H3 (E60) sind geklärt.

Grenzen, die nur neue Experimente klären könnten:

- Die automatische Antwortbewertung ist für Antworten mit Versionskontext (V3-G) nicht eigens validiert (E59).
- Es gibt keinen eigenen Fragensatz, der den Graphen zwingend braucht (Versionslisten, Änderungsfragen, mehrere Verträge); der Nutzen des Graphen ist nur indirekt gemessen.
- Die Schwelle von 10 % für den IVFFlat-Neubau ist gesetzt, nicht gemessen (E55); im Betrieb ist HNSW vorgesehen.
- Die Tokenzählung ist unter Windows mit GPU und Ollama nicht geprüft ([Fehlersuche](troubleshooting-token-counts.md)).
- V1 Recall@5 auf dem Redwood-Test: 0.699 in [Performance](performance.md) gegenüber 0.696 in der Hauptmessung, Ursache nicht geklärt.
