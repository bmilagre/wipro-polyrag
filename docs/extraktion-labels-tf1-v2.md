# TF1: Gemeinsames Label-Paket v2 (Design)

Stand: 13.11.2026 (umgesetzt auf `feat/tf1-labels-v2`). Ziel: GLiNER-Extraktion über
bessere Felddefinitionen verbessern, ohne den fairen Vergleich mit dem SLM zu brechen (E36).

## Entscheidung

- Neues Beschreibungs-Paket `tf1-v2` für die neun Kernfelder.
- **Default** für GLiNER- und SLM-Extraktion.
- Annotationsschema [`extraction-v1.json`](../src/wipro/schemas/extraction-v1.json)
  bleibt unverändert (Gold, Review, Feldnamen).
- Reproduktion von TF1-v1: `--labels-pack tf1-v1`.
- Nicht in diesem Schritt: Relations-Head, Structures, Span-Attributes,
  feldweise Schwellen (wären asymmetrisch oder eigener Umbau).

## Ausnahme: GLiNER `optimized-twopass`

Die opt-in Zwei-Pass-Strategie (`--strategy optimized-twopass`) friert die Kernfeld-
Beschreibungen auf **tf1-v1** ein (Experiment 6) und lehnt `tf1-v2` ab. Das ist bewusst
**nicht** dasselbe Eingabeschema wie SLM mit dem gemeinsamen Default-Pack; der faire
GLiNER↔SLM-Vergleich bleibt bei `--strategy original` und demselben `--labels-pack`.

## Fairness

Beide Verfahren erhalten dieselben Eingaben:

- dieselben neun Felder und denselben Definitionstext aus dem Pack
- dieselben Wortfenster (384/64) und denselben Prozessor `field-context-v1`
- dieselbe Bewertung (`score_extraction.py`, Stufe A als Hauptmass)

Methodenspezifisch bleibt erlaubt, was schon in TF1-v1 asymmetisch war
(SLM: Verbatim-Locate, Konfidenz 1.0; GLiNER: Modellkonfidenz + globale
Schwelle). Geänderte Pack-Texte gelten für beide gleich.

TF1-v1-Ergebnisse bleiben zitierbar. Ein neuer Vergleich gilt erst nach
gemeinsamem Re-Run beider Verfahren mit `tf1-v2` (Dev einfrieren, dann Test).

## Inhalt von `tf1-v2`

Datei: `src/wipro/schemas/extraction-labels-tf1-v2.json`.

Nur `name` → englische `description` für:

| Feld | Richtung der Definition |
|---|---|
| `customer_name` | Partei mit Kundenrolle (`Customer:`, `Bill to:`, `("Customer")`); nicht Absender/Unterzeichner allein |
| `organization_name` | explizite Organisationsnamen; Kurzformen nur mit klarem Bezug |
| `product_name` | benannte Software, Hardware, Plattform oder Modell; keine generischen Verfahren |
| `effective_date` | dokumentweiter Gültigkeitsbeginn; nicht Invoice-, Signature- oder Publication-Date |
| `expiration_date` | belegtes Gültigkeitsende; nicht bloße Zahlungs- oder Eventdaten |
| `document_identifier` | Eigenkennung des Dokuments; keine Kennung fremder Vorgänge |
| `document_version` | eigene Dokumentversion; keine Produkt- oder Vertragsversion |
| `document_type` | inhaltlicher Dokumenttyp; Quellsystem ist kein Typ (E42: nach dem Modell in Form und Fachtyp getrennt, [Dokumentform und Fachtyp](extraktion-dokumentform-fachtyp.md)) |
| `supersedes_reference` | Textspan einer expliziten Ersetzung/Vorgängerangabe; Versionsnummer allein genügt nicht |

Feldnamen und Semantik der Goldannotation bleiben; nur der dem Modell
gezeigte Definitionstext ändert sich.

`tf1-v1` entspricht den bisherigen Descriptions aus Schema 1.0.0 für dieselben
neun Felder (kein inhaltlicher Rewrite).

## Verdrahtung

- `load_labels_pack(name)` in `extraction_schema.py` (Packs: `tf1-v1`, `tf1-v2`).
- `extract_document` lädt Labels über das Pack; Default `tf1-v2`.
- CLI: `--labels-pack` an `scripts/extract_documents.py` und
  `scripts/extract_documents_slm.py`; Default `tf1-v2`.
- Manifest: `labels_pack`, SHA-256 der Pack-Datei.
- Docs: Verweis in Extraktion-/Evaluationstexten; dieser Designstand bleibt
  die Spezifikation.

## Tests

- Pack lädt; Default ist `tf1-v2`.
- `--labels-pack tf1-v1` liefert Schema-1.0.0-Texte der Kernfelder.
- Beide Extractor-Pfade bekommen dieselben Label-Dicts für dasselbe Pack.
- Bestehende Extraktionstests bleiben grün.

## Nicht-Ziele

- Keine Server-Läufe und keine neuen F1-Zahlen in diesem Änderungssatz.
- Keine Änderung an Gold, Fenstern, globaler Schwelle 0.5 oder Feldregeln.
- Kein GLiNER-only Schema (Relations/Structures/Attributes).

## Ablauf nach Implementierung

1. Code und Docs hier prüfen.
2. PR öffnen.
3. Später (getrennt): Dev-Lauf GLiNER+SLM mit `tf1-v2`, Pack einfrieren, Test.
