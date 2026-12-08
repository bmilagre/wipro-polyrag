# Annotationsanleitung Goldstandard

Zwei Aufgaben auf denselben Dokumenten:

1. **Testkatalog** (`testkatalog/`, TF2/H1): pro Frage Muss, Darf-nicht und Referenzdatum festlegen.
2. **Extraktion** (`extraktion/`, TF1): bei den Z1-Dokumenten die Kernfelder von Hand annotieren.

Regeln: [docs/annotationsschema.md](../docs/annotationsschema.md). Klassen und Testfallfelder:
Bericht, Anhang „Testkatalog fachliche und zeitliche Gültigkeit".

## Einrichten

```powershell
uv run python scripts/annotation_worklist.py $env:USERPROFILE\wipro-data\enterpriserag-full\questions.raw.jsonl $env:USERPROFILE\wipro-data\enterpriserag-full\corpus.jsonl
```

Das Skript legt 20 Z1-Fälle (`conflicting_info`), 30 F-Fälle (`constrained`), die Dokumenttexte unter
`texte/` und 39 Extraktionsvorlagen an. Bestehende Dateien werden nie überschrieben. `texte/` ist nicht
versioniert, weil die Texte jederzeit aus dem Korpus neu erzeugt werden können.

## Reihenfolge

1. **Z1-Fälle** (20): pro Fall beide Kandidaten lesen.
2. **Extraktion** derselben Z1-Dokumente: Die Texte sind dann schon bekannt.
3. **F-Fälle** (30).
4. **Gemeinsame Teilmenge**: Z1-01 bis Z1-05 annotieren beide Personen unabhängig.
   Danach Unterschiede vergleichen und die Auflösung in `begruendung` festhalten.

Nach jeder Sitzung `uv run python scripts/check_annotations.py --write` ausführen.

## Teil 1: Testfall (`testkatalog/Z1-xx.json`)

1. `frage`, `benchmark_antwort` und `answer_facts` lesen. Die Antwort nennt oft den alten und den neuen Wert.
2. Beide Dateien unter `kandidaten[].text` lesen. Prüfen: Welches Dokument enthält den **gültigen** Wert,
   welches den **abgelösten**? Belegt wird das durch Datum, Formulierungen wie „updated/applied" oder einen
   ausdrücklichen Verweis. Es zählt die Textstelle, nicht der Dateiname und nicht die Reihenfolge.
3. Ausfüllen:

```json
"muss": ["dsid_…neu"],
"darf_nicht": [{"doc_id": "dsid_…alt", "grund": "zeitlich"}],
"referenzdatum": "2026-01-01",
"erwartete_antwort": {"kernfakt": "30% reserviert für priority=high", "ausgeschlossener_wert": "20%"},
"begruendung": "Drive-Notiz nennt 30% als angewendeten Wert; Jira-Ticket enthält frühere 20%-Empfehlung (Abschnitt …).",
"review_status": "present",
"reviewer": ["CE"],
"review_datum": "2026-10-29"
```

- `referenzdatum` nur setzen, wenn die Frage keinen Stichtag nennt. Es muss für alle Läufe gleich bleiben.
- Wenn beide Dokumente zu Recht gelten, oder nicht entscheidbar ist, welches gilt: `review_status: "ambiguous"`
  und in `begruendung` erklären. Solche Fälle werden nicht als Z1-Testfall gezählt.
- **F-Fälle:** `muss` sind die benötigten Dokumente. `darf_nicht` bleibt leer, ausser ihr kennt ein ähnliches
  Dokument zu einer anderen Entität (Grund `fachlich`). Kandidaten dafür liefern falsche Treffer aus den V1-Läufen.

## Teil 2: Extraktion (`extraktion/dsid_….json`)

Nur diese **Kernfelder** bearbeiten. Alle anderen bleiben `unreviewed`:

`document_type`, `document_identifier`, `document_version`, `effective_date`, `expiration_date`,
`organization_name`, `customer_name`, `product_name`, `supersedes_reference`

Pro Feld genau einen Status setzen:

| Status | Wann | `values` |
|---|---|---|
| `present` | mindestens ein belegter Wert im Text | alle Werte des Feldes, nicht nur einer |
| `not_stated` | ganzes Dokument gelesen, nichts dazu | `[]` |
| `ambiguous` | Zuordnung oder Vollständigkeit unklar | `[]` plus `"note": "…"` |

Ein Wert:

```json
{
  "raw_value": "Streamly AI",
  "subject": "dsid_5f3a…",
  "origin": "text",
  "assertion_status": "stated",
  "evidence": [{"text": "Streamly AI"}]
}
```

- `evidence.text` **exakt aus der .txt-Datei kopieren**, nicht abtippen. `start`/`end` ergänzt
  `check_annotations.py --write`.
- Kommt der Text mehrmals vor, meldet das Skript es. Dann die Position der gemeinten Stelle von Hand als
  `"start"` setzen. VS Code zeigt Zeile/Spalte, nicht den Zeichenoffset; den Offset liefert
  `open(p, encoding='utf-8', newline='').read().find('…', ab)`. Die Evidenz bleibt dabei genau der Wert,
  nicht ein längerer Satz, sonst stimmt der strikte Spanvergleich nicht.
- `origin`: `text` (steht im Text), `classification` (bei `document_type`: eigenes Label, keine Textstelle
  nötig, aber eine stützende Stelle angeben), `derived` (abgeleitet, mit Regel).
- `assertion_status`: `stated`, `planned`, `conditional` oder `completed`.
- Zeitfelder zusätzlich `"precision": "day" | "month" | "year"`. Kein Jahr ergänzen, das nicht im Text steht.
- `supersedes_reference`: nur bei ausdrücklicher Ablösung. `subject` ist das neue Dokument,
  zusätzlich `"target": "…"` als Verweis im Wortlaut des Texts.
- `source_type` (jira, slack …) ist **kein** `document_type`.
- **Alle Vorkommen belegen:** Bei Entitätsfeldern (`organization_name`, `customer_name` …) jede Textstelle
  als eigene Evidenz erfassen, sonst zählt ein korrekter Modelltreffer beim strikten Spanvergleich als Fehler.
  Bei Rollenfeldern nur Stellen, an denen die Rolle ausdrücklich steht.
- **Kurzformen** (z. B. „Streamly" für „Streamly AI") als eigenen Wert mit `"note": "Short form of …"`.
- **Rollen** ohne Zusatz schreiben (`"role": "customer"`, nicht „customer (dedicated tier)").
- **Notizen und Begründungen auf Englisch.**
- `review_status` ist nur `present`, `not_stated`, `ambiguous` oder `unreviewed`; `stated` gehört zu
  `assertion_status`. `start` ist ein Zeichenoffset, keine Zeilennummer.
- Dateien in `texte/` nie speichern. Ein geänderter Text bricht Hash und Offsets.

**Nie** Werte aus GLiNER- oder SLM-Ausgaben übernehmen. Erst annotieren, dann extrahieren lassen.

## Protokoll

Wer, wann, welcher Umfang, offene Fragen: in `reviewer`/`review_datum` der Testfälle und in
`protokoll.md` (Datum, Person, bearbeitete Dateien, Unklarheiten).
