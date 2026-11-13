# TF1: SLM-Extraktion mit Gemma 4 (e4b) auf Redwood

Stand: 11.11.2026. Laufordner auf dem Projektserver unter `runs/slm-gemma4-*`.
Teil des Extraktionsvergleichs TF1 (E33, E36). GLiNER fehlt noch; der Vergleich ist erst mit
beiden Verfahren vollständig. CUAD läuft separat (siehe unten).

## Konfiguration (eingefroren vor dem Testlauf)

| Punkt | Wert |
|---|---|
| Modell | `gemma4:e4b`, Ollama 0.40.13, Digest im Lauf-Manifest |
| Aufruf | `/api/chat`, JSON-Schema als `format`, Temperatur 0, Seed 0, `num_ctx` 4096, `num_predict` 512, `think: false` |
| Fenster | 384 Wörter, 64 Wörter Überlappung (wie GLiNER) |
| Feldbeschreibungen | damals Annotationsschema 1.0.0 (`tf1-v1`); Default jetzt `tf1-v2` für neue Läufe (identisch mit GLiNER, siehe [extraktion-labels-tf1-v2.md](extraktion-labels-tf1-v2.md)) |
| `document_type` | Label aus 19 Redwood-Labels (Liste im Manifest), Klassifikation |
| Nachbearbeitung | Wert im Fenster suchen (exakt, dann Gross/Klein und Leerraum tolerant); nicht gefundene Werte gelten als ungültiger Beleg |
| Prozessor | `extract_document` mit `field-context-v1`, wie GLiNER |
| Code | `247206a` (`main`) |
| Gold | Redwood 0.4.1 (Korpus und Fragen byte-identisch zu 0.4.0) |
| Bewertung | `scripts/score_extraction.py`, Wertvergleich, Stufen A, B, B_confirmed (E36) |

## Modellwahl auf den Entwicklungsfamilien

46 Dokumente (NFC, KLD). Stufe A, F1 pro Feld. Gewählt wurde am 11.11. auf Gold 0.4.0
(Makro-F1 e2b 0.32, e4b 0.54); die Werte unten sind auf Gold 0.4.1 nachgerechnet.

| Feld | e2b | e4b |
|---|---|---|
| customer_name | 0.684 | **0.935** |
| document_identifier | 0.700 | **0.905** |
| document_type | 0.761 | **0.901** |
| document_version | 0.093 | **1.000** |
| effective_date | 0.261 | **0.292** |
| expiration_date | 0.143 | **0.462** |
| organization_name | **0.789** | 0.646 |
| product_name | 0.836 | **0.949** |
| supersedes_reference | 0.062 | **0.429** |
| Makro-F1 | 0.481 | **0.724** |
| Werte ohne Fundstelle | 84 von 393 | 0 von 300 |
| Laufzeit 46 Dokumente | 1'627 s | 1'513 s |

Regel vorab: e4b nur bei mehr als etwa 0.05 Makro-F1 Vorsprung, sonst e2b. e4b ist gewählt;
e2b wurde vom Server gelöscht. Thinking-Modus ausgeschaltet, weil er auf der CPU-VM etwa
eine Minute pro kurze Antwort kostete.

## Befunde auf Entwicklung, die vor dem Test behoben wurden

1. **Bewertungsfehler Stufe B** (`247206a`): von den Feldregeln übernommene Werte wurden nicht
   wie das Gold normalisiert; customer_name fiel auf Stufe B auf 0.
2. **Gold-Lücken, Redwood 0.4.1** (mit Bruno abgestimmt): Hardware als `product_name`
   (Felddefinition nennt Hardware), „Bill to:“ in Rechnungen als `customer_name`, sofern die
   Partei in der Familie als Kunde markiert ist.
3. **Nicht geändert:** „Invoice date“ als `effective_date` ist ein Modellfehler; Prompt und
   Feldbeschreibungen bleiben gleich, damit GLiNER und SLM dieselben Eingaben erhalten.

## Ergebnis auf Test

235 Dokumente aus elf Familien, ein Durchlauf.

| Feld | P | R | F1 (A) | F1 (B) | Vorhersagen | Gold |
|---|---|---|---|---|---|---|
| customer_name | 0.634 | 1.000 | 0.776 | 0.776 | 213 | 135 |
| document_identifier | 0.869 | 0.960 | 0.913 | 0.928 | 222 | 201 |
| document_type | 0.896 | 0.847 | 0.871 | 0.871 | 222 | 235 |
| document_version | 1.000 | 1.000 | 1.000 | 1.000 | 18 | 18 |
| effective_date | 0.178 | 1.000 | 0.302 | 0.302 | 191 | 34 |
| expiration_date | 0.455 | 1.000 | 0.625 | 0.625 | 33 | 15 |
| organization_name | 0.919 | 0.517 | 0.662 | 0.662 | 236 | 420 |
| product_name | 0.093 | 0.042 | 0.058 | 0.058 | 43 | 95 |
| supersedes_reference | 0.419 | 0.542 | 0.473 | 0.473 | 31 | 24 |
| **Makro-F1** | | | **0.631** | | | |

P und R gelten für Stufe A. B_confirmed: nur document_identifier (13 Werte, P 1.000,
R 0.065) und document_version (2 Werte, P 1.000, R 0.111); die konservativen Feldregeln
bestätigen fast nichts.

Laufzeit 6'898 s für 235 Dokumente (29.4 s pro Dokument, ein Fenster pro Dokument).
3 Fenster ohne gültiges JSON, 1 Wert ohne Fundstelle.

## Fehleranalyse Test

- **effective_date:** 143 der 157 Fehltreffer sind „Invoice date:“ in Rechnungen, wie auf
  Entwicklung. Der Recall ist vollständig; das Modell trennt Ausstellungs- und Gültigkeitsdatum nicht.
- **customer_name:** 53 der 78 Fehltreffer sind „Bill to:“ in Rechnungen von Leasing-, Miet- und
  Lizenzfamilien (ARC, ZRH, ORR), deren Partei laut 0.4.1 keine Kundenrolle trägt. Das ist eine
  Folge der Goldregel, nicht eindeutig ein Modellfehler.
- **product_name:** Gold sind vor allem Redwoods eigene Angebote „Hosted API“ (38) und
  „Dedicated pools“ (37), die das Modell fast nie nennt. Hardware nennt es mit Zusatz
  („L40S servers“ statt „L40S“), was beim Wertvergleich nicht trifft. Ausserdem nennt es
  Modellnamen (`Orrery-34B`), die laut Felddefinition Produkte wären, im Gold aber fehlen.
- **organization_name:** hohe Precision (0.919), tiefer Recall (0.517); das Modell nennt eine
  Organisation oft nur unter customer_name und nicht zusätzlich als Organisation.

**Nach dem Test nicht geändert.** Die Befunde zu product_name (Modellnamen, Wortgrenzen) und
customer_name (Leasing/Miete) wurden erst auf Test sichtbar. Gold, Prompt und Bewertung bleiben
für diesen Lauf unverändert; die Punkte gehören in die Diskussion und Limitationen.

## CUAD (läuft)

60 Verträge, `prepare.py` 1.1.0 auf dem Server (Ausgabe identisch mit lokal, `corpus.jsonl`
`2a9a1445…`). `document_type`-Labels aus dem Redwood-Lauf (`--labels`, wird auf CUAD nicht
bewertet). 170 Fenster auf Entwicklung, 1'189 auf Test. Bewertung nach E34 über Textstellen.

**Abweichung CUAD-Test.** Entwicklung lief wie Redwood mit `num_ctx 4096`. Der Testlauf brach
mit 4096 ab (HTTP-Wartezeit 600 s bei überlastetem Server) und lief danach in drei Abschnitten
(Fortsetzungsmodus, `585a789`) vollständig mit `--timeout 7200 --num-ctx 2048`. Folgen:

- Ob Prompt und Antwort in 2048 Tokens passten, prüft
  `scripts/audit_slm_run.py prompt-tokens` an den längsten Fenstern (`context-audit.json`).
- Das Lauf-Manifest beschreibt nur den letzten Abschnitt;
  `scripts/audit_slm_run.py manifest` baut es über die ganze Ausgabe nach
  (`candidates.manifest.full.json`; am Redwood-Test geprüft: identische Statistik).
- Laufzeiten auf CUAD sind durch Überlast, Neustarts von Ollama und Abbrüche verzerrt und
  werden höchstens beschreibend berichtet; der Laufzeitvergleich stützt sich auf Redwood.
