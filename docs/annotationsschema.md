# Annotationsschema 1.0.0

Verbindlicher Arbeitsstand für Entwicklung, 27.10.2026. Die 34 Felddefinitionen
liegen in `src/wipro/schemas/extraction-v1.json`; Python-Zugriff über
`wipro.extraction_schema.load_schema` und `annotation_template`.
Das Schema ist modellunabhängig und noch nicht an eine GLiNER-Inferenz angebunden.
Es verändert weder Datenbank noch bestehende historische TF1-Referenzen.

## Umfang und Änderungen

Die besprochenen 31 Felder bleiben erhalten. Hinzu kommen `document_owner`,
`last_modified_date` und `referenced_record_identifier`. Owner und Änderungsdatum
werden durch die geprüften Metadatenfragen motiviert; Vorgangskennungen durch
SUP-1911 und ENG-4380 in den Entwicklungsfällen. Dies ist eine Projektentscheidung,
kein von den Papers vorgegebener Feldkatalog. Zusätzliche Felder erhöhen nicht
von sich aus die Qualität; fehlende positive Beispiele werden ausgewiesen.

Historische `promo_expiration`-Werte werden im neuen Schema als `event_date` mit
Ereignis Promo-Ablauf abgebildet. `signing_process_id` gehört nicht zum neuen
Katalog; historische Annotationen bleiben erhalten. Eine Migration ist separat
zu protokollieren. Keine alten Werte still umbenennen oder als neue Goldlabels ausgeben.

## Annotationseinheit und Evidenz

Eine Einheit ist der unveränderte exportierte Dokumenttext mit Quell-ID und
SHA-256. Bei E-Mail-Threads zusätzlich Nachrichtenbezug speichern. Alle Felder
sind mehrwertig. Jeder positive Wert benötigt:

- `raw_value`: unveränderte Textform, oder bei Klassifikation das definierte Label;
- `subject`: identifizierbarer Bezugsgegenstand;
- `evidence`: Liste mit `start`, `end` (Python-Zeichenoffsets, Ende exklusiv) und
  `text`; es gilt immer `source[start:end] == text`;
- `origin`: `text`, `source_metadata`, `classification` oder `derived`;
- `assertion_status`: `stated`, `planned`, `conditional` oder `completed`;
- bei Rollen: Rolle/Aufgabe; bei Zeitangaben: Ereignis, Auslöser und Präzision;
- bei Relationen: gerichtetes Subjekt, Prädikat und Zielverweis. Eine Auflösung
  auf Ziel-doc_id wird separat geprüft und nicht aus einem Dateinamen erfunden.

Optionale normalisierte Werte und Entity-IDs bleiben getrennt von Rohwert und
Evidenz. Metadaten benötigen stattdessen einen genauen Quellschlüssel. Abgeleitete
Namen aus E-Mail-Adressen benötigen Ableitungsregel und dürfen beim strikten
Spanvergleich nicht als ausdrücklich genannter vollständiger Name zählen.
Funktionspostfächer nicht automatisch der signierenden Person gleichsetzen.

## Prüfstatus

`present`: mindestens ein belegter Wert; `not_stated`: vollständig geprüft, keine
Angabe; `ambiguous`: ungeklärte Zuordnung oder Vollständigkeit; `unreviewed`:
noch nicht vollständig geprüft. Einzelwertbestätigungen bestätigen nicht die
Vollständigkeit eines Feldes. Reviewer, Datum, geprüfter Umfang und offene Fragen
separat protokollieren. Widersprüche bewahren. Kein Modellscore ist ein Prüfstatus.

## Arbeitsregeln (ergänzt 28.10.2026, vor Testbeginn)

Präzisierungen aus der ersten Annotation (Z1-01); die Felddefinitionen bleiben unverändert,
daher keine neue Schemaversion. Praktische Anleitung: [annotations/ANLEITUNG.md](../annotations/ANLEITUNG.md).

- Entitätsfelder: jedes Vorkommen als eigene Evidenz, damit korrekte Modelltreffer beim
  strikten Spanvergleich nicht als Fehler zählen. Rollenfelder nur dort, wo die Rolle
  ausdrücklich steht (z. B. „Customer: …").
- Kurzformen (z. B. „Streamly" für „Streamly AI") als eigener Wert mit Hinweis.
- Rollen ohne Zusätze (`customer`, nicht „customer (dedicated tier)").
- `document_type` wird klassifiziert (`origin: classification`) und muss nicht wörtlich
  im Text stehen; eine stützende Stelle wird als Evidenz angegeben.
- Ereignisdaten (Incident, Kommentar, Konfigurationsänderung) sind kein `effective_date`.
  Tickets und Notizen haben in der Regel keinen Gültigkeitszeitraum.
- Softwareversionen gehören zu `product_version`, nicht zu `document_version`.
- Namen nur aus URLs oder E-Mail-Domains (z. B. `redwood.internal`) sind kein Textfund für
  `organization_name`.
- Notizen und Begründungen auf Englisch (Sprache des Korpus).

Bis zum Abschluss nicht abschliessend geklärt, als `ambiguous` markiert (Arbeit abgeschlossen am 20.12.2026):

- Labelliste für `document_type` (bisher verwendet: `support_ticket`, `working_notes`).
  Für die Auswertung geklärt durch E42: Formlabels (Chat, Mail, Ticket …) bedeuten „kein Fachtyp“;
  `document_type` ist der Fachtyp ([Dokumentform und Fachtyp](extraktion-dokumentform-fachtyp.md)).
- Ob interne Komponenten ohne Eigennamen (Rate-limiter, Ingest coordinator) als
  `product_name` zählen.

## Zeit und Gültigkeit

Kein Jahr oder Datum aus Dateinamen ergänzen. Relative Angaben bleiben im Original;
Normalisierung nur bei eindeutigem Bezug und dokumentierter Regel. Inkonsistente
Wochentage/Kalenderdaten werden markiert. Aufbewahrungsdauer und Frequenz sind
keine Fristen. Fehlendes Ablaufdatum bedeutet nicht unbegrenzte Gültigkeit.
Vertrags-/Ereignisgültigkeit niemals auf das Quelldokument übertragen.

## Evaluation und Trennung

P01–P10 bleiben Entwicklungsdaten. Bisherige Gesprächsbestätigungen sind keine
vollständige 34-Feld-Goldannotation; die Vorlage startet daher mit `unreviewed`.
Die Testreserve bleibt bis zum Familien-/Thread-Audit unbestätigt. Änderungen am
Schema nach Testbeginn benötigen neue Version und dokumentierte Auswirkung.

Entitäten/Attribute, Klassifikation, Relationen und abgeleitete Auflösung getrennt
auswerten. Für Extraktion striktes Spanmatching und vorab definierte Normalisierung
getrennt berichten; Subjektzuordnung mitbewerten. Mehrdeutige und ungeprüfte Felder
nicht als negative Goldlabels zählen. Micro-/Macro-F1 und Support pro Feld angeben.
Titelübernahme aus Metadaten nicht als Extraktionserfolg ausweisen. Nicht jede
Kennung muss durch ein Modell extrahiert werden: deterministische Baselines für
E-Mail-Adressen und Kennungen separat vergleichen. Keine ungeprüften Kandidaten
in harte Zeitfilter oder bestätigte Graphkanten übernehmen.

## Literatur und Benchmarkbezug

- VersionRAG, Abschnitte 3.2/4.1: Titel, Typ, Version und Versionsstruktur:
  https://arxiv.org/abs/2510.08109
- GLiNER2: Entitäten, Klassifikation, strukturierte Attribute; das Paper belegt
  nicht automatisch Fähigkeiten des konkret verwendeten 2.5-Checkpoints:
  https://aclanthology.org/2025.emnlp-demos.10/
- GLiREL: Relationen zwischen vorgelagert erkannten Entitäten; eigene Labels
  und Kontextgrenzen müssen auf Entwicklungsdaten geprüft werden:
  https://aclanthology.org/2025.naacl-long.418/
- EnterpriseRAG: Kernfragen und zusätzliche Metadatenfragen getrennt auswerten:
  https://github.com/onyx-dot-app/EnterpriseRAG-Bench

Die Auswahl ist aus Literatur, Forschungsfrage und Entwicklungsfällen abgeleitet.
Es wird keine vollständige Korpusabdeckung oder unabhängige Validierung behauptet.
