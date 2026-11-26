# Design: V3-Retrieval (Kern)

Stand: 25.11.2026 · Basis: `origin/main` @ `3b605bf` · Status: Entwurf zur Freigabe

Entwicklungsdurchläufe und Messungen: [v3-entwicklung.md](v3-entwicklung.md).

> **Bemerkung (25.11.2026):** Erster Entwicklungsdurchlauf (51 Redwood-Entwicklungsfragen,
> `wipro_v3`): V3 senkt den Anteil Fragen mit ungültigem Dokument im Kontext (75 % statt 90 % bei
> V1), findet aber deutlich weniger Muss-Dokumente (Muss-Recall 0.53 statt 0.86). Ursache: Der
> Graph besteht fast nur aus `MENTIONS`; die Graph-Kandidaten sind unvollständig. Ein Versuch mit
> Rangfolge „Graph zuerst“ war schlechter und ist verworfen. Offener Entscheid: Graph nur für
> Ausschlüsse über Versionskanten (B) oder Vorrang nur über typisierte Kanten (A').

## Zweck und Begründung

V3 ist der untersuchte Ansatz der Arbeit (E07): Bestätigte Dokumentattribute (JSONB bzw.
typisierte Spalten) und bestätigte Beziehungen in Apache AGE wählen Kandidaten aus, danach
rankt dieselbe Cosine-Suche wie V1 höchstens fünf Chunks. Ohne V3 lassen sich TF2, TF3 und
die Forschungsfrage nicht beantworten. Ein früherer Pilot wurde verworfen; V3 wird neu auf
dem aktuellen Stand aufgebaut (E41–E43, `graph_store.py`, `relation_resolution.py`).

Ziel dieses Schritts ist der **Kern**: V3 liefert für jede Frage Kontext und Antwort,
reproduzierbar und vollständig protokolliert, damit V1/V2/V3 später auf denselben Fragen
verglichen werden können.

## Ziele

- `v3` als dritte Retrieval-Variante in `wipro search` und `wipro evaluate` (gleiche
  Ausgabeformate und Retrieval-Metriken wie V1/V2).
- Ablauf gemäss `docs/baseline.md` Abschnitt V3, E16, E17, E21, E22.
- Gemeinsame Antwortgenerierung für V1, V2 und V3 mit identischem Prompt und Budget (E26).
- Schalter für die Ablationen A1 (ohne Intervallfilter) und A2 (ohne Graph); gemessen wird
  später.
- Protokoll pro Frage: Interpretation, aufgelöste Entitäten, Filter- und Ausschlussgründe,
  Graphpfade, Rückfallauslöser, finale Chunks, Antwort, Zeiten pro Schritt.

## Nicht-Ziele (in diesem Schritt)

- Automatische oder manuelle Bewertung der Antworten (E27 0–2). Die Ausgabe muss sie
  später ermöglichen (Antwort pro Frage ohne Variantenkennung exportierbar).
- Latenzgrenze und Latenzauswertung (E29). Nur Zeiten protokollieren.
- Pflegbarkeitsmessung, Hauptmessung, Einfrieren der Testkonfiguration.
- Tuning auf Testfällen. Entwickelt und geprüft wird nur auf Redwood-Entwicklung
  (Nimbusforge, Kaldera; E35).

## Anti-Ziele (wäre ein Fehlschlag, auch wenn es technisch läuft)

- Ungeprüfte Extraktionskandidaten lösen harte Filter oder Kanten aus (E16, E18).
- Unbekannte Gültigkeit führt zum Ausschluss (E16).
- Graph- oder Attributfakten gelangen in den Antwortprompt; V3 bekommt dadurch
  Informationen, die V1/V2 nicht haben (E16, E22).
- Gold-Daten (`relevant_doc_ids`, `expected_answer`, `answer_facts`) fliessen in
  Interpretation, Retrieval oder Prompt.
- Graphsuche ausserhalb von AGE (Kanten nach Python laden und dort traversieren): AGE wäre
  dann nur noch Speicher (E13).

## Abhängigkeit: Versionskanten

Der Graph in `wipro_v3` enthielt nach dem E24-Import fast nur `MENTIONS` (150'173 von 150'184
Kanten), kein `AMENDS`/`SUPERSEDES`/`HAS_PARTY` (`docs/extraktion-zusammenfuehrung.md`). Mit
E44 (`sync-graph --rule version-edges-v1`, [Versionskanten](extraktion-versionskanten.md))
werden ausgeführte AMENDS/SUPERSEDES-Ziele aufgelöst; in `wipro_v3` simuliert 12 neue
SUPERSEDES-Kanten (alle Redwood). V3 nutzt das unveränderte Kantenschema (`graph_store.py`:
`role`, `scope`, `conditions`, `valid_from`, `valid_to`); die Kantenlogik ist zusätzlich mit
Tests auf synthetischen Kanten und gegen AGE geprüft.

## Rahmenbedingungen

- PostgreSQL 18.4 + pgvector 0.8.2 + AGE 1.7.0 in `wipro_v3` (E15); Graph `wipro_knowledge`.
- Typisierte Spalten aus `attribute-projection-v2`: `document_form`, `document_type`,
  `document_identifier`, `document_version`, `valid_from`, `valid_to`, `validity_status`.
  Werte stehen nur dort, wenn bestätigt; `valid_*` nur bei `validity_status = confirmed`.
- AGE-Knoten: `Document, Contract, Organization, Person, Product, Pool, Location, Service,
  Project` mit `entity_id`, `name`, `kind`, `namespace`, `doc_id` (bei Dokumenten).
  Kanten mit `role`, `scope`, `conditions`, `valid_from`, `valid_to`, Belegen.
- Knotenidentität (heute, `relation_resolution.py`): Verträge nur mit Kennung, die eine
  Ziffer enthält; Organisationen mit Rechtsform global; Organisationen ohne Rechtsform und
  Personen pro Dokument (`namespace`).
- Fragen (Redwood) tragen `as_of` als gemeinsames Referenzdatum; V1/V2 erhalten es gleich.
- Lokales Modell `gemma4:e4b` über Ollama (bestehender Client `llm_backend.make_client`),
  sowohl für Anfrageinterpretation als auch für Antworten (E17, E30). Digest im Protokoll.
- Antwortbedingungen (E26): Kontextbudget 4'000 Tokens, höchstens fünf vollständige Chunks
  in Rangfolge, 512 neue Tokens, Temperatur 0, fester Seed.
- Exakte Vektorsuche wie `Store._vector_ranking` (Indexscans aus), Gleichstand über
  `chunk_id`.

## Ansätze (Graphsuche)

| | Ansatz | Abwägung |
|---|---|---|
| A | Eine Cypher-Abfrage mit variabler Länge `[*1..3]` | Kompakt, aber Kantenprüfungen (Zeit, Geltungsbereich, `MENTIONS` nicht weiterverfolgen) schwer in einer Abfrage; Laufzeitrisiko bei vielen Startknoten |
| **B** | **Schrittweise: bis zu drei Runden, je eine Cypher-Abfrage für die Nachbarn, Prüfung in Python** | **Gewählt.** Bleibt in AGE (E13), schneidet unpassende Wege früh ab, jeder Pfad mit Grund protokollierbar (E21). Etwas mehr Code, bis zu drei Abfragen |
| C | Alle Kanten nach Python laden, dort suchen | Verworfen: AGE wäre nicht mehr Teil des Retrievals |

Entscheid: B, im Gespräch vom 25.11.2026 bestätigt; folgt E13 und E21.

## Ablauf V3

```
Frage + as_of
  1 Interpretation (SLM, strukturiert)  → geprüfte Suchbedingungen
  2 Entitätsauflösung                   → Startknoten (evtl. mehrere)
  3 Graphsuche B (≤ 3 Kanten)           → Kandidatendokumente + Pfade
  4 Attribut-/Zeitfilter                → zulässige Dokumente + Ausschlussgründe
  5 Vektorsuche auf zulässigen Dok.     → ≤ 5 Chunks
  6 Gemeinsame Antwortgenerierung       → Antwort mit [S1]…[S5]
  Rückfall (E16) bei 1–4, wo nötig
```

### Diagramme

**Ablauf einer V3-Abfrage** (Rückfall gemäss E16, Ablationsschalter A1/A2):

```plantuml
@startuml v3_ablauf
!theme plain
skinparam defaultFontName Helvetica
skinparam shadowing false
skinparam ArrowColor #333333
skinparam activity {
  BackgroundColor White
  BorderColor #333333
  RoundCorner 5
}
title V3: Ablauf einer Abfrage

start
:Frage + as_of;
:1 Anfrageinterpretation\n(gemma4:e4b, JSON-Schema);
:Regelprüfung\n(Belege im Fragetext, Datumsgenauigkeit);
if (Interpretation gültig?) then (ja)
  :2 Entitätsauflösung;
  if (Startknoten gefunden\nund Graph aktiv (nicht A2)?) then (ja)
    :3 Graphsuche B\n(≤ 3 Runden in AGE);
    :Kandidaten = erreichte Dokumente;
  else (nein)
    :Kandidaten = ganzer Bestand;
    note right: Grund no_entity_resolved\noder Ablation A2
  endif
else (nein)
  :Kandidaten = ganzer Bestand;
  note right: Grund interpretation_invalid
endif
:4 Attribut- und Zeitfilter\n(nur bestätigte Angaben;\nA1: ohne Intervallfilter);
if (Zulässige Kandidaten\nverlässlich?) then (ja)
  :5 Vektorsuche auf\nzulässigen Dokumenten;
else (nein)
  :Rückfall: Vektorsuche auf\nBestand minus belegte Ausschlüsse;
endif
:≤ 5 Chunks;
if (Option answer?) then (ja)
  :6 Gemeinsame Antwortgenerierung\n(gleich für V1/V2/V3);
endif
:Protokoll pro Frage\n(Interpretation, Pfade, Ausschlüsse,\nRückfall, Chunks, Zeiten);
stop
@enduml
```

**Komponenten** (neu: `v3_retrieval`, Lesemethode in `GraphStore`, `search_in_docs` im Store,
gemeinsame Antwortgenerierung):

```plantuml
@startuml v3_komponenten
!pragma layout smetana
!theme plain
skinparam defaultFontName Helvetica
skinparam shadowing false
skinparam ArrowColor #333333
skinparam component {
  BackgroundColor White
  BorderColor #333333
  RoundCorner 5
}
skinparam database {
  BackgroundColor #F0F4F8
  BorderColor #2C3E50
}
skinparam package {
  BackgroundColor #FAFAFA
  BorderColor #CCCCCC
}
title V3: Komponenten

[wipro CLI\nsearch / evaluate --variant v3] as CLI
[run_evaluation.py] as RUN

package "wipro (Python)" {
  package "v3_retrieval (neu)" {
    [Anfrageinterpretation] as QI
    [Entitätsauflösung] as ER
    [Graphsuche B] as GS
    [Attribut-/Zeitfilter] as FI
  }
  [Antwortgenerierung\n(gemeinsam V1/V2/V3, neu)] as AG
  [OllamaEmbedder] as EMB
  [Store\n+ search_in_docs (neu)] as ST
  [GraphStore\n+ neighbors (neu)] as GST
  [relation_resolution.canonical] as CAN
}

package "PostgreSQL 18 (wipro_v3)" {
  database "documents\n(typisierte Spalten, JSONB)" as DOC
  database "chunks\n(pgvector)" as CH
  database "AGE\nwipro_knowledge" as AGE
}

node "Ollama" {
  [gemma4:e4b] as SLM
  [embeddinggemma] as EG
}

RUN --> CLI
CLI --> QI
QI --> SLM
QI --> ER
ER --> CAN
ER --> DOC
ER --> GST
GS --> GST
GST --> AGE
FI --> DOC
FI --> GS
CLI --> EMB
EMB --> EG
CLI --> ST
ST --> CH
CLI --> AG
AG --> SLM
@enduml
```

**Sequenz einer Abfrage** mit den protokollierten Zeitabschnitten:

```plantuml
@startuml v3_sequenz
!theme plain
skinparam defaultFontName Helvetica
skinparam shadowing false
skinparam ArrowColor #333333
skinparam sequence {
  ParticipantBackgroundColor White
  ParticipantBorderColor #333333
  LifeLineBorderColor #999999
}
title V3: Sequenz einer Abfrage

actor "CLI / Evaluation" as C
participant "v3_retrieval" as V3
participant "Ollama\ngemma4:e4b" as SLM
participant "Ollama\nembeddinggemma" as EMB
database "documents" as DOC
database "AGE" as AGE
database "chunks" as CH
participant "Antwort-\ngenerierung" as AG

C -> V3 : Frage, as_of, Schalter (A1/A2)
group interpretation_seconds
  V3 -> SLM : Interpretationsprompt + Schema
  SLM --> V3 : strukturierte Ausgabe
  V3 -> V3 : Regelprüfung
end
group resolution_seconds
  V3 -> DOC : Kennungen, Titel
  V3 -> AGE : Knoten nach Name
  AGE --> V3 : Startknoten
end
group graph_seconds
  loop bis zu 3 Runden
    V3 -> AGE : Nachbarn der Frontier (Cypher)
    AGE --> V3 : Kanten + Eigenschaften
    V3 -> V3 : Kanten prüfen, Pfade protokollieren
  end
end
group filter_seconds
  V3 -> DOC : bestätigte Spalten / JSONB
  V3 -> V3 : Ausschlüsse mit Grund
end
group vector_seconds
  V3 -> EMB : Frage einbetten
  EMB --> V3 : Vektor
  V3 -> CH : Cosine auf zulässigen doc_ids (top-k 5)
  CH --> V3 : ≤ 5 Chunks
end
V3 --> C : Chunks + Protokoll
opt mit Antwortgenerierung (Option answer)
  C -> AG : Frage, as_of, Chunks
  AG -> SLM : gemeinsamer Prompt [S1]…[S5]
  SLM --> AG : Antwort
  AG --> C : Antwort + Quellenprüfung (answer_seconds)
end
@enduml
```

### 1. Anfrageinterpretation (E17)

- Ein SLM-Aufruf mit festem Prompt und JSON-Schema. Eingabe nur: Fragetext, `as_of`,
  Feldbeschreibung. Felder: Entitätsnennungen (mit Art), fachliche Eingrenzung (Standort,
  Produkt, Pool, Service), gesuchter Sachverhalt, Frageabsicht (Fakt / gültiger Wert /
  Widerspruch / unklar), Zeitangaben mit Rolle (Beurteilungs- vs. Gültigkeitszeitpunkt) und
  Genauigkeit, Mehrdeutigkeiten.
- Regelprüfung danach: Namen, Kennungen und Zeitangaben müssen im Fragetext vorkommen
  (normalisiert), sonst verworfen. Datumsangaben behalten ihre Genauigkeit (Monat bleibt
  Intervall). Fehlt ein Datum im Text, gilt `as_of` mit Herkunft `reference_date`.
- Ungültige oder leere Ausgabe → Rückfall, Grund `interpretation_invalid`. Technischer
  Fehler (Timeout, kein JSON) separat als `technical_failure`.

### 2. Entitätsauflösung

- Normalisierung mit `relation_resolution.canonical()` (NFKC, casefold, Leerzeichen) auf
  beiden Seiten; Vergleich exakt. Keine unscharfe Ähnlichkeit (E18).
- Kandidaten: Dokumente über `doc_id`, Titel, `document_identifier`; Knoten über `name`.
- Organisationen: Ergibt der exakte Vergleich keinen Treffer, wird die Rechtsform
  (gleiches Muster wie in `relation_resolution.py`) auf beiden Seiten abgeschnitten.
  Zulässig nur, wenn danach genau **eine** globale Organisation übrig bleibt
  (25.11.2026 bestätigt).
- Kurznamen (25.11.2026 bestätigt): Passt auch danach nichts, darf der normalisierte Name
  aus der Frage auf den **wortgenauen Anfang** eines bestätigten vollen Organisationsnamens
  passen („nimbusforge“ → „nimbusforge compute, inc.“, nicht „nimbus“). Zulässig nur bei
  genau einer passenden Organisation; sonst keine Zuordnung. Bewusste, begrenzte Lockerung
  von E18 („belegte Namensvarianten“); Treffer mit Regel `name_prefix` protokollieren und im
  Bericht offenlegen.
- Mehrere Treffer (z. B. eine Organisation ohne Rechtsform in vielen Dokumenten) bleiben
  alle Startknoten (E17 Punkt 3).
- Startreihenfolge nach Konkretheit (E21): Vertragskennung → Dokumentkennung →
  Produkt/Pool/Standort/Service → Organisation. Es wird mit der konkretesten vorhandenen
  Stufe gestartet; weniger konkrete Nennungen schränken als Bedingung ein (siehe 3).
- Kein Treffer → keine Graphsuche, Schritt 4 auf dem ganzen Bestand, Grund
  `no_entity_resolved`.

```plantuml
@startuml v3_entitaetsaufloesung
!theme plain
skinparam defaultFontName Helvetica
skinparam shadowing false
skinparam ArrowColor #333333
skinparam activity {
  BackgroundColor White
  BorderColor #333333
  RoundCorner 5
}
title V3: Entitätsauflösung einer Nennung

start
:Nennung aus Interpretation\n(Text + Art);
:canonical() auf Nennung und Kandidaten;
if (Exakter Treffer\n(doc_id, Titel, document_identifier,\nKnotenname)?) then (ja)
  :Alle Treffer = Startknoten;
  note right: mehrere Treffer bleiben\nerhalten (E17 Punkt 3)
elseif (Organisation: Treffer nach\nAbschneiden der Rechtsform?) then (genau einer)
  :Startknoten (Regel legal_form);
elseif (Organisation: wortgenauer\nNamensanfang?) then (genau einer)
  :Startknoten (Regel name_prefix);
  note right: begrenzte Lockerung von E18,\nim Bericht offenlegen
else (keiner / mehrere)
  :keine Zuordnung;
endif
:Startreihenfolge nach Konkretheit:\nVertrag → Dokument →\nProdukt/Pool/Standort/Service → Organisation;
stop
@enduml
```

### 3. Graphsuche (Ansatz B, E21)

- Bis zu drei Runden; pro Runde eine parametrisierte Cypher-Abfrage über `GraphStore`
  (neue Lesemethode, z. B. `neighbors(entity_ids)`), die Kanten in beiden Richtungen mit
  Typ, Richtung und Eigenschaften liefert.
- Prüfung pro Kante in Python:
  - Fachliche Richtung bleibt erhalten; eine rückwärts durchlaufene Ablösung erzeugt keine
    umgekehrte Behauptung.
  - `MENTIONS` wird übersprungen: weder Kandidat noch weiterverfolgt (keine Rolle, keine Familie,
    keine Gültigkeit daraus). Kandidaten entstehen nur über typisierte Kanten (`DESCRIBES`,
    `HAS_PARTY`, `REFERENCES`, `AMENDS`, `SUPERSEDES`, …); Variante A', siehe
    [v3-entwicklung.md](v3-entwicklung.md). Nennungen ohne typisierten Weg starten und schneiden
    nichts (`no_typed_path`).
  - Eine gemeinsame Organisation allein zieht keine beliebigen weiteren Verträge nach (E21):
    Über eine Organisation erreichte Verträge bleiben nur, wenn sie zu den übrigen
    genannten Entitäten passen (Schnittmenge; *Vorschlag, siehe Builder-Entscheide*).
  - `AMENDS`/`SUPERSEDES` erschliessen Änderungen und Ablösungen; Zeit und Geltungsbereich
    prüft Schritt 4.
- Ergebnis: Kandidatendokumente mit allen Pfaden, erreichte Suchgrenzen werden
  protokolliert. Nicht erreichte Dokumente gelten nicht als ungültig.
- Organisationen und Personen sind nur Startknoten; im Weg erreichte Organisationen/Personen
  werden nicht weiterverfolgt (E21: eine gemeinsame Organisation zieht keine weiteren Verträge nach).
- Mehrere aufgelöste Nennungen: Kandidaten der konkretesten Nennung, geschnitten mit den
  Dokumenten jeder weiteren Nennung, solange die Schnittmenge nicht leer wird (sonst
  `constraint_ignored` protokolliert).
- A2 (ohne Graph): AGE wird nicht verwendet, weder Graphsuche noch kantenbasierte Ausschlüsse;
  Schritt 4 läuft mit den Attributfiltern auf dem ganzen Bestand.

### 4. Attribut- und Zeitfilter (E16, E19, E22)

- Harte Ausschlüsse nur aus bestätigten, für die Frage relevanten Angaben:
  - `validity_status = confirmed` und Gültigkeitszeitpunkt ausserhalb `[valid_from, valid_to)`.
  - Kantenbasierte Ausschlüsse prüfen alle `AMENDS`/`SUPERSEDES`-Kanten, die ein
    Kandidatendokument berühren (eine Abfrage nach der Graphsuche).
  - `SUPERSEDES` mit Geltungsbereich ganzes Dokument und `valid_from` der Kante ≤ Beginn des
    Gültigkeitszeitraums → Ziel ausgeschlossen (`superseded`). Fehlt das Datum der Kante: nicht
    ausschliessen, Rolle `date_unconfirmed`.
  - „Ganzes Dokument“: nur bei `scope_kind = document` an der Kante (E45, gesetzt von
    `version-edges-v1`). V3 interpretiert den Freitext `scope` nicht; Kanten ohne `scope_kind`
    gelten als Teiländerung.
  - Kanten mit `valid_from` nach dem Gültigkeitszeitraum: Quelle der Änderung noch nicht
    wirksam; ausgeschlossen (`not_yet_effective`) nur, wenn der geprüfte gesuchte Sachverhalt
    (normalisiert) wörtlich im Geltungsbereich der Kante vorkommt; sonst behalten, Rolle
    `skipped_future`.
  - Teiländerungen schliessen den Basisvertrag nie pauschal aus.
  - Beurteilungszeitpunkt (falls vorhanden): Dokumente, deren bestätigtes Datum danach liegt,
    gelten zum Beurteilungszeitpunkt als nicht bekannt.
  - Fehlt das Datum einer Kante, gilt das bestätigte `valid_from` des ändernden Dokuments
    (Protokoll `date_origin: source_document`); ohne bestätigtes Datum bleibt `date_unconfirmed`.
  - Leistungszeitraum (E46): Eine Rechnung, deren bestätigter `service_period` den Zeitraum
    nicht überlappt, wird ausgeschlossen (`other_period`). Nennt die Frage einen
    Abrechnungsmonat („invoiced for November 2025“), gilt dieser Monat, sonst der
    Gültigkeitszeitraum. Rechnungen ohne bestätigten Zeitraum bleiben.
  - Laufzeitende: Fragt die Frage nach dem Ende einer Laufzeit („end of the … term“), werden
    Dokumente, die erst nach dem Zeitraum gültig werden, nicht ausgeschlossen; die verlängernde
    Vereinbarung ist schon bekannt (Befund E46). Bereits abgelaufene bleiben ausgeschlossen.
  - Entwürfe: Dokumente mit bestätigtem Fachtyp `draft_amendment` sind nicht bindend und werden
    ausgeschlossen (`draft`), ausser bei Frageabsicht Widerspruch.
- `unknown`/`conflict` → kein Ausschluss.
- A1 (ohne Intervallfilter): Prüfung über `valid_from`/`valid_to` der Dokumente und über den
  Leistungszeitraum entfällt; Kanten-basierte Ausschlüsse bleiben.
- Jeder Ausschluss mit Grund, Regel und Beleg (Spalte oder Kanten-ID) im Protokoll.

```plantuml
@startuml v3_ausschluss
!theme plain
skinparam defaultFontName Helvetica
skinparam shadowing false
skinparam ArrowColor #333333
skinparam activity {
  BackgroundColor White
  BorderColor #333333
  RoundCorner 5
}
title V3: Prüfung eines Kandidatendokuments

start
:Kandidat + Gültigkeitszeitpunkt;
if (validity_status = confirmed\nund Zeitpunkt ausserhalb\n[valid_from, valid_to)\nund nicht A1?) then (ja)
  #EEEEEE:ausschliessen\n(interval);
  stop
endif
if (Bestätigter Fachtyp / Kunde\nweicht von Frage ab?) then (ja)
  #EEEEEE:ausschliessen\n(attribute);
  stop
endif
if (Frageabsicht = Widerspruch (W)?) then (ja)
  :keine kantenbasierten Ausschlüsse;
  #FFFFFF:zulässig;
  stop
endif
if (SUPERSEDES auf Kandidat,\nscope = ganzes Dokument,\nvalid_from ≤ Zeitpunkt?) then (ja)
  #EEEEEE:ausschliessen\n(superseded);
  stop
elseif (SUPERSEDES ohne Datum?) then (ja)
  :behalten, Rolle date_unconfirmed;
endif
if (Kandidat ist Änderung mit\nvalid_from > Zeitpunkt und Frage\nbetrifft sicher den Sachverhalt?) then (ja)
  #EEEEEE:ausschliessen\n(not_yet_effective);
  stop
endif
:zulässig;
note right: Teiländerungen schliessen\nden Basisvertrag nie pauschal aus (E22);\nunknown/conflict schliessen nie aus (E16)
stop
@enduml
```

### 5. Vektorsuche

- Neue Store-Methode `search_in_docs(vector, manifest, doc_ids)`: dieselbe exakte
  Cosine-Abfrage wie `_vector_ranking`, eingeschränkt auf `doc_id = ANY(...)`, top-k 5.
- Rückfall (E16): Bleibt nach 3/4 kein oder kein verlässlicher Kandidatenkreis, Vektorsuche
  auf dem gesamten Bestand **minus** der belegten Ausschlüsse. Auch ein leeres Ergebnis hebt
  Ausschlüsse nicht auf. Auslöser protokolliert.

### 6. Gemeinsame Antwortgenerierung (alle Varianten)

- Ein Modul für V1, V2, V3: gleicher Prompt (Hash im Protokoll), gleiche Kontextregeln
  (Rangfolge, ganze Chunks, Kürzung nur nach gemeinsamer Regel), Quellen als `[S1]…[S5]`
  mit `doc_id`/`chunk_id`, `as_of` für alle gleich im Prompt.
- Prompt-Inhalt: Frage, Referenzdatum, Chunk-Texte. Keine Attribute, keine Graphfakten,
  kein Gold.
- Antwortanweisung (E16): belegt antworten, Unsicherheit benennen oder begründet enthalten;
  nichts behaupten, was nicht im Kontext steht.
- Fehlende oder erfundene Quellenkennungen werden markiert.
- Umgesetzt in `src/wipro/answer_generation.py` (`answer-v1`), Option `--answer` bei `wipro search`
  und `wipro evaluate` für alle Varianten: `gemma4:e4b`, Temperatur 0, Seed 0, `num_ctx` 8192,
  höchstens 512 neue Tokens, Kontextbudget 4'000 Tokens inklusive Quellenkennungen.
- Tokenzählung: Ollama bietet keine Tokenisierung ohne Modellaufruf. Gezählt wird mit dem
  Gemma-Tokenizer aus `models/embeddinggemma/tokenizer.json`; die tatsächliche Zahl des
  Antwortmodells (`prompt_eval_count`) steht pro Antwort im Protokoll. Vor der Hauptmessung
  prüfen, ob der Gemma-4-Tokenizer abweicht.

## Integration

- `wipro search --variant v3` und `wipro evaluate --variant v3`; `VARIANTS` um `v3`
  ergänzen; Ablationen über Optionen (z. B. `--no-interval-filter`, `--no-graph`), die in
  `retrieval_config_id` eingehen.
- Antwortgenerierung als Option `--answer`, damit Retrieval-Metriken weiter ohne LLM laufen.
- `scripts/run_evaluation.py` akzeptiert `v3`, die Ablationen `v3-a1`/`v3-a2`, `--db wipro_v3`,
  `--answer` und `--testkatalog` und schreibt Protokoll und Testkatalog-Auswertung in den
  Laufordner.
- Jede Parameteränderung erzeugt eine neue Konfigurationskennung (bestehende Konvention).

## Prüfung

- Unit-Tests: Interpretation-Prüfregeln, Entitätsauflösung (inkl. Rechtsform-Regel und
  Mehrdeutigkeit), Kantenprüfung, Zeitfilter-Fälle aus `docs/ingestion.md` (Kapazität am
  5. Juli / am 20. Juni für Juli), Rückfall, gleicher Prompt für alle Varianten.
- Integrationstest gegen `wipro_v3` (wie bestehende DB-Tests, überspringbar ohne DB).
- Entwicklungsdurchlauf auf Redwood-Entwicklung (Nimbusforge, Kaldera): Retrieval-Metriken
  V1/V2/V3 und Durchsicht der Protokolle. Testsplit unangetastet.

## Festlegungen nach Builder-Check (Vorschläge von Claude, zur Prüfung)

- **Beurteilungszeitpunkt:** Es gibt kein bestätigtes Unterzeichnungs- oder Ausstellungsdatum.
  Die Regel „nach dem Beurteilungszeitpunkt noch nicht bekannt“ entfällt deshalb im Kern;
  `valid_from` ist dafür kein Ersatz (bricht das Beispiel 20. Juni / Juli aus
  `docs/ingestion.md`). Ohne Datum in der Frage gilt `as_of` als Gültigkeitszeitpunkt.
  Folge für Z2/Z3-Fragen mit zwei Zeitpunkten im Bericht offenlegen.
- **Fachtyp aus der Frage:** Nennt die Frage Wörter mehrerer Fachtypen („invoiced … does it
  match the contract?“), filtert V3 nicht nach Fachtyp; die Frage braucht beide Dokumentarten.
- **Fachliche Attributfilter:** Wie in `docs/evaluation.md` (A1/A2 behalten „fachliche
  Attribute“) filtert V3 auch über bestätigte `document_type` und bestätigten Kunden
  (`customer_name`, JSONB), wenn die Interpretation einen passenden Wert liefert.
  Ausgeschlossen wird nur bei bestätigtem, abweichendem Wert; fehlende Werte schliessen
  nicht aus.
- **„Frage betrifft den geänderten Sachverhalt“ / „ganzes Dokument“:** Ohne sichere
  Zuordnung wird nicht ausgeschlossen (E16). Ganzes Dokument nur über `scope_kind = document`
  (E45, siehe Schritt 4). Der Sachverhalt gilt als betroffen, wenn der gesuchte Sachverhalt aus
  der Frage wörtlich im Geltungsbereich vorkommt.
- **Frageabsicht Widerspruch (Klasse W):** Keine kantenbasierten Ausschlüsse, da die
  fehlerhafte Quelle als Beleg benötigt wird (E16). Intervallfilter bleibt.

## Builder-Entscheide (offen gelassen bzw. als Vorschlag markiert)

- Genaues Prompt- und JSON-Schema der Interpretation.
- Schnittmengenregel bei mehreren genannten Entitäten (Vorschlag oben).
- Konkreter Rückfall-Auslöser "kein verlässlicher Kandidatenkreis" (z. B. leer nach
  Filtern); auf Entwicklung festlegen.
- Grenze für Dokumentanzahl nur, falls technisch nötig (E21), dann dokumentieren.
- Name und Form der CLI-Optionen.
