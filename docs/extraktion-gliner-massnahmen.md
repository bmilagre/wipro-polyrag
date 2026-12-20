# TF1: GLiNER-Massnahmen (Diagnose, Umsetzung, Ergebnisse)

Stand: 14.11.2026. Ergänzt [extraktion-gliner.md](extraktion-gliner.md) und
[extraktion-gliner-optimized-twopass-vm.md](extraktion-gliner-optimized-twopass-vm.md).
Lauf auf dem Projektserver: `~/wipro-runs/gliner/measures-20261114T134444Z`
(Checkpoint `cf5593a5…`, `optimized-twopass`, Fenster 384/64, 8 Threads).

## Diagnose (Redwood Test, Rohausgaben des VM-Laufs)

| Befund | Zahl |
|---|---|
| Gold-Kunden, die GLiNER mit **gleicher Textstelle als `organization_name`** ausgibt | 85 von 135 |
| Gold-Kunden, die GLiNER als `customer_name` ausgibt | 21 von 135 |
| Häufigste `customer_name`-Falschfunde | Personen (Absender, Owner), Konfidenz meist ≥ 0.9 |
| `supersedes_reference`-Funde | Kennungen ohne Ersetzungsbezug (z. B. `RWC-MSA-2025-0688`), teils über Zeilenumbrüche |
| `product_name`-Funde | andere Spannenschnitte als das Gold (`48 × L40S servers`, `EU-West Dedicated pool`) |
| Fenster | `chunk_size` zählt Wörter, `max_len` 4096, mDeBERTa mit relativen Positionen: kein Abschneiden |

Ein Span-Modell vergibt pro Textstelle ein Label. Eine Rolle (Kunde) ist aber eine Eigenschaft
zusätzlich zur Entität (Organisation). Darum verliert `customer_name` gegen `organization_name`.

## Umgesetzt

1. **`tf1-v1-en`** ([extraktion-labels-tf1-v1-en.md](extraktion-labels-tf1-v1-en.md)):
   wörtlich übersetzte tf1-v1-Beschreibungen, opt-in für `optimized-twopass`.
2. **`src/wipro/candidate_postprocess.py`**: versionierte, methodenneutrale Nachverarbeitung,
   gleich anwendbar auf GLiNER- und SLM-Kandidaten:
   - `role-context-v1`: Kunde nur mit Rollenmarker in derselben Zeile (`Customer:`,
     `Bill to:`, `Client:`, `("Customer")` …); markierte Organisationsspannen werden zu
     `customer_name`; unmarkierte Kundenfunde nur, wenn derselbe Name anderswo markiert ist.
   - `supersedes-trigger-v1`: Ersetzungsverweis nur mit vorangehendem Ersetzungswort in derselben
     Zeile; Spanne am Zeilenumbruch gekürzt.
   - Schwellen pro Feld (Filter auf `score`).
3. **`scripts/postprocess_candidates.py`**: wendet Regeln und Schwellen auf eine
   Kandidatendatei an (Manifest mit Hashes und Zählern).
4. **`scripts/sweep_field_thresholds.py`**: wählt pro Feld die Schwelle mit dem besten
   Stufe-A-F1, **nur auf Entwicklung** (bricht bei `test` ab). Gewählte Werte:
   [manifeste/gliner-field-thresholds-tf1-v1.json](manifeste/gliner-field-thresholds-tf1-v1.json),
   [manifeste/gliner-field-thresholds-tf1-v1-en.json](manifeste/gliner-field-thresholds-tf1-v1-en.json).
5. **`scripts/gliner_measures/`**: Lauf-Skripte (Extraktion mit Schwelle 0.3, Bewertung,
   CUAD-Kontrolle, Zusammenfassung).

Kontrolle: Schwelle 0.3 und nachträglich auf 0.5 gefiltert ergibt exakt den VM-Lauf
(Makro-F1 0.515). Der Sweep über gefilterte Kandidaten ist also gleichwertig zu Einzelläufen.

## Ergebnisse Redwood (Stufe A, Wert-F1, Makro über neun Felder)

| Variante | Kunde | Kenn. | Typ | Vers. | Beginn | Ende | Org. | Prod. | Ers. | **Makro Test** | Makro Dev |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GLiNER opt. tf1-v1, 0.5 (bisher) | 0.13 | 0.87 | 0.78 | 0.69 | 0.74 | 0.53 | 0.89 | 0.01 | 0.00 | **0.515** | 0.592 |
| + Regeln | 0.71 | 0.87 | 0.78 | 0.69 | 0.74 | 0.53 | 0.89 | 0.01 | 0.16 | **0.598** | 0.748 |
| + Feldschwellen + Regeln | 0.71 | 0.90 | 0.78 | 0.79 | 0.76 | 0.59 | 0.89 | 0.01 | 0.20 | **0.626** | 0.789 |
| GLiNER opt. tf1-v1-en, 0.5 | 0.13 | 0.87 | 0.77 | 0.58 | 0.82 | 0.29 | 0.89 | 0.01 | 0.14 | **0.501** | 0.555 |
| tf1-v1-en + Feldschwellen + Regeln | 0.72 | 0.91 | 0.77 | 0.79 | 0.82 | 0.58 | 0.89 | 0.01 | 0.34 | **0.648** | 0.768 |
| SLM (Gemma4-E4B), bisher | 0.78 | 0.91 | 0.87 | 1.00 | 0.30 | 0.62 | 0.66 | 0.06 | 0.47 | **0.631** | 0.724 |
| SLM + Regeln | 0.84 | 0.91 | 0.87 | 1.00 | 0.30 | 0.62 | 0.66 | 0.06 | 0.62 | **0.654** | 0.750 |

## Ergebnisse mit repräsentativem Split (Redwood 0.5.0)

Ab `redwood-contracts-ext` 0.5.0 gehören HALV, MARI und ORR zur Entwicklung (99 Dokumente, Test
182). Dieselben Kandidaten wie oben, neu bewertet (`run_resplit.sh`, keine neue Extraktion).
Feldschwellen jetzt auf der neuen Entwicklung **nach** den Regeln gewählt und eingefroren:
[manifeste/gliner-field-thresholds-tf1-v1.json](manifeste/gliner-field-thresholds-tf1-v1.json),
[manifeste/gliner-field-thresholds-tf1-v1-en.json](manifeste/gliner-field-thresholds-tf1-v1-en.json)
(ersetzen die Werte aus dem alten Split).

| Variante | Kunde | Kenn. | Typ | Vers. | Beginn | Ende | Org. | Prod. | Ers. | **Makro Test** | Makro Dev |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GLiNER opt. tf1-v1, 0.5 (bisher) | 0.16 | 0.88 | 0.78 | 0.68 | 0.76 | 0.52 | 0.90 | 0.01 | 0.00 | **0.521** | 0.563 |
| + Regeln | 0.77 | 0.88 | 0.78 | 0.68 | 0.76 | 0.52 | 0.90 | 0.01 | 0.19 | **0.611** | 0.674 |
| tf1-v1 + Feldschwellen + Regeln | 0.75 | 0.91 | 0.78 | 0.76 | 0.90 | 0.60 | 0.79 | 0.02 | 0.19 | **0.633** | 0.716 |
| tf1-v1-en, 0.5 | 0.16 | 0.87 | 0.78 | 0.57 | 0.86 | 0.33 | 0.90 | 0.00 | 0.13 | **0.511** | 0.521 |
| tf1-v1-en + Feldschwellen + Regeln | 0.77 | 0.92 | 0.78 | 0.79 | 0.87 | 0.59 | 0.90 | 0.00 | 0.36 | **0.663** | 0.710 |
| SLM (Gemma4-E4B) | 0.78 | 0.92 | 0.87 | 1.00 | 0.30 | 0.65 | 0.67 | 0.00 | 0.47 | **0.629** | 0.696 |
| SLM + Regeln | 0.84 | 0.92 | 0.87 | 1.00 | 0.30 | 0.65 | 0.67 | 0.00 | 0.60 | **0.651** | 0.722 |

- Die Rollenregel wirkt jetzt auch auf der Entwicklung nachweisbar (Kunde 0.01 → 0.78 mit HALV
  und MARI) und überträgt sich auf den Test (0.16 → 0.77).
- Bester GLiNER-Stand: `tf1-v1-en` + Feldschwellen + Regeln, Test 0.663, knapp vor SLM + Regeln
  (0.651). Der Abstand ist klein; ohne Konfidenzintervall nicht als Überlegenheit zu lesen.
- `tf1-v1` mit Feldschwellen verliert bei Organisation (0.90 → 0.79): die Schwelle 0.95 ist auf
  der Entwicklung überangepasst. `tf1-v1-en` wählt 0.55 und bleibt stabil.
- Englische Beschreibungen sind bei fester Schwelle 0.5 schlechter, mit Feldschwellen besser. Sie
  verschieben die Konfidenzen; ohne Kalibrierung ist der Sprachwechsel kein Gewinn.
- Produkt bleibt im Test bei 0 (beide Verfahren), auf der Entwicklung 0.45–0.75: Spannenschnitt
  und Wertvergleich, siehe oben.

## Offizieller Lauf (Redwood 0.5.0 Test, 14.11.2026)

Unveränderlicher Lauf `~/wipro-runs/gliner/official-redwood-0.5.0-20261114T142936Z-8ed503b463c1`,
kompakt: [manifeste/gliner-measures-official-redwood-0.5.0-test.json](manifeste/gliner-measures-official-redwood-0.5.0-test.json).

| Punkt | Wert |
|---|---|
| Code | `wipro-polyrag` `8ed503b463c1…` (git-archive unter `~/wipro-runs/src/wipro-polyrag-8ed503b463c1`) |
| Daten | `wipro-rag-datasets` `6f4dc66f7d7f…`, Redwood **0.5.0**, Split `test` (182 Dokumente, 0 fehlend) |
| Modell | `fastino/gliner2.5-multi-v1` `cf5593a5…`, gliner2 2.1.0, torch 2.15.0+cpu, 8 Threads |
| Methode | `optimized-twopass`, Extraktionsschwelle 0.3, danach eingefrorene Feldschwellen + `role-context-v1` + `supersedes-trigger-v1` |
| Hauptvariante | **`tf1-v1`**: auf der 0.5.0-Entwicklung besser (0.716 gegen 0.710 für `tf1-v1-en`); vor dem Lauf festgelegt |
| SLM-Referenz | bestehende `gemma4:e4b`-Testkandidaten (Lauf vor den Label-Packs, Beschreibungen = tf1-v1), **nicht neu gerechnet**, gleiche 182 Dokumente |
| Hinweis | Das Archiv wurde unter Windows mit `core.autocrlf` erzeugt (CRLF in Textdateien); ohne Einfluss auf Python/JSON, der Launcher ist ein eigenes LF-Skript im Run-Ordner |

| Lauf (Stufe A, Wert-F1) | Kunde | Kenn. | Typ | Vers. | Beginn | Ende | Org. | Prod. | Ers. | **Makro** |
|---|---|---|---|---|---|---|---|---|---|---|
| **GLiNER tf1-v1 + Schwellen + Regeln (Hauptvariante)** | 0.761 | 0.907 | 0.784 | 0.759 | 0.902 | 0.600 | 0.788 | 0.016 | 0.187 | **0.634** |
| GLiNER tf1-v1-en + Schwellen + Regeln (Nebenvariante) | 0.768 | 0.916 | 0.780 | 0.786 | 0.868 | 0.585 | 0.900 | 0.000 | 0.364 | **0.663** |
| SLM gemma4:e4b (Referenz) | 0.782 | 0.924 | 0.873 | 1.000 | 0.304 | 0.649 | 0.667 | 0.000 | 0.465 | **0.629** |
| SLM gemma4:e4b + Regeln | 0.841 | 0.924 | 0.873 | 1.000 | 0.304 | 0.649 | 0.667 | 0.000 | 0.600 | **0.651** |

Laufzeit auf demselben Server (8 CPU): GLiNER 316 s für 182 Dokumente (≈1.7 s/Dokument, beide
Passes, Modell laden 6 s); SLM 5304 s für dieselben Dokumente (≈29 s/Dokument), also rund 17-mal
langsamer.

Lesart: Die Hauptvariante liegt mit 0.634 gleichauf mit dem SLM ohne Regeln (0.629) und knapp
unter dem SLM mit Regeln (0.651). Die Nebenvariante wäre höher (0.663), wurde aber auf der
Entwicklung nicht gewählt und gilt deshalb nicht als offizielles Ergebnis. Gegenüber der
Neubewertung (`run_resplit.sh`, Kandidaten aus der früheren Extraktion) weicht die Hauptvariante um
0.0009 ab (0.6338 gegen 0.6329); die Extraktion wurde neu gerechnet, kleine Unterschiede zwischen
CPU-Läufen sind zu erwarten. Die Nebenvariante und die SLM-Zahlen sind gleich.

### Fazit GLiNER gegen SLM (Stand 17.11.2026)

Massgeblich ist der Hauptvergleich mit gleichen Beschreibungen (`tf1-v1-en`), gleicher
Nachverarbeitung (Rolle, Ersetzung, `date-cue-v1`), Gold 0.5.1 und offizieller Produktbewertung
product-v2 (Abschnitt „Hauptvergleich mit gleichen Beschreibungen“):

- **SLM 0.818 gegen GLiNER 0.730 Makro-F1 (Stufe A, Test), Differenz +0.088, 95 %-Intervall
  [+0.050, +0.122]**; in keiner der 2000 Bootstrap-Ziehungen ist GLiNER gleich gut oder besser.
  Gegen die GLiNER-Hauptvariante `tf1-v1` (0.697) beträgt der Abstand +0.12.
- Das SLM ist in **8 von 9 Feldern** besser, deutlich bei Version (0.96 gegen 0.79), Produkt
  (0.69 gegen 0.41) und Ersetzungsverweis (0.60 gegen 0.36). GLiNER liegt nur bei Organisation
  vorne (0.90 gegen 0.68).
- Der Vorsprung stammt nicht aus Redwood-spezifischen Hinweisen: `tf1-v2` bringt dem SLM nur noch
  +0.017 (0.835).
- GLiNERs Argument bleibt der Aufwand: ≈17-mal schneller (1.7 s gegen 29 s je Dokument), nur CPU.

Formulierung für die Arbeit: **Das SLM wird für die Extraktion eingesetzt (Entitäten,
Dokumentattribute und Relationen, siehe E37 in den [Entscheidungen](entscheidungen.md)). GLiNER
ist eine günstigere, aber in der Qualität gesichert schwächere Alternative; einzig bei
Organisation ist es besser.** Vorbehalte: Rollen-, Datums- und Produktregel sind teils aus
Testfehlern abgeleitet, der Test wurde mehrfach angesehen, und Relationen wurden nur über den
Ersetzungsverweis gemessen, nicht gegen GLiREL.

Früherer Stand (14.11.2026, ohne gemeinsame Datumsregel): gleicher Makro-F1 (0.634 gegen 0.629),
der fast nur auf GLiNERs Konfidenzfilter beim Gültigkeitsbeginn beruhte; dieser Gleichstand war
ein Verfahrensunterschied, kein Modellvorteil (Abschnitt „Fairer Vergleich“).

## Fairer Vergleich: gemeinsame Datumsregel (14.11.2026)

GLiNER hatte bis hier mehr Optimierung als das SLM (Two-Pass, Feldschwellen, mehrere
Fehleranalysen). Beim Gültigkeitsbeginn filtern die Feldschwellen GLiNERs falsche Datumsfunde über
die Konfidenz weg; das SLM liefert keine Konfidenz und behält sie. Auf der **Entwicklung** stammen
64 von 72 SLM-Falschfunden bei `effective_date` von `Invoice date:`, weitere von `Date:`-Kopfzeilen
und `Proposed with effect from`; alle Treffer beider Verfahren haben einen Gültigkeitshinweis davor.

Zwei methodenneutrale Varianten in `candidate_postprocess.py`, nur auf der Entwicklung verglichen:

- `date-role-v1`: verwirft Daten mit anderer Rolle (Rechnungs-, Kopf-, Unterschrifts-,
  Fälligkeits-, Veröffentlichungsdatum, `proposed`).
- `date-cue-v1`: behält Daten nur mit passendem Gültigkeitshinweis davor (`effective`,
  `with effect from`, `takes effect` … / `ends on`, `expires`, `valid until` …).

Wahlregel vorab: höchster mittlerer Makro-F1 beider Verfahren auf der Entwicklung (Stufe A).
Ergebnis Entwicklung: ohne 0.719, `date-role-v1` 0.754, **`date-cue-v1` 0.779** → gewählt und
eingefroren, danach einmal auf dem Test gemessen (`run_daterule.sh`, Kandidaten aus der
Neubewertung; GLiNER = Hauptvariante tf1-v1 + Schwellen + Regeln).

| Test 0.5.0, Stufe A | Beginn | Ende | **Makro** | Makro Stufe B |
|---|---|---|---|---|
| GLiNER ohne Datumsregel | 0.902 | 0.600 | **0.633** | 0.636 |
| GLiNER + `date-cue-v1` | 0.902 | 0.750 | **0.650** | 0.652 |
| SLM + Regeln, ohne Datumsregel | 0.304 | 0.649 | **0.651** | 0.652 |
| SLM + Regeln + `date-cue-v1` | 0.963 | 0.800 | **0.741** | 0.742 |

- Mit gleicher Nachverarbeitung liegt das SLM **0.09 Makro-F1 vor GLiNER**. Der Gleichstand vorher
  war ein Verfahrensunterschied (Konfidenzfilter nur bei GLiNER), kein Modellvorteil.
- Beim Gültigkeitsbeginn ist das SLM mit Regel besser als GLiNER (0.96 gegen 0.90).
- Stufe B ändert kaum etwas (+0.002): Die bestehenden Feldregeln (`_date_role`) kennen
  Rechnungsdaten nicht und verwerfen nur Unterschrifts- und Veröffentlichungsdaten.
- Vorbehalt: Datumshinweise sind englisch- und Redwood-nah; die Regel wurde nur auf der Entwicklung
  entworfen, der Test wurde vorher aber schon für andere Diagnosen angesehen.

## SLM neu mit tf1-v2 und Gesamtvergleich (14.11.2026)

Offizieller SLM-Lauf auf dem Test 0.5.0 mit Label-Pack `tf1-v2` (englisch, mit Redwood-Hinweisen),
gemma4:e4b, sonst wie bisher (`~/wipro-runs/slm/official-redwood-0.5.0-tf1-v2-20261114T144707Z-8ed503b463c1`,
Commit 8ed503b, 182 Dokumente, unverändert gelaufen). Danach dieselbe Nachverarbeitung wie GLiNER:
Rollen- und Ersetzungsregel, dann `date-cue-v1` (`run_slm_v2_daterule.sh`). Zum Vergleich auch
GLiNER `tf1-v1-en` mit Datumsregel (`run_gliner_en_daterule.sh`).

| Test 0.5.0, Stufe A | Kunde | Kennung | Typ | Version | Beginn | Ende | Org. | Produkt | Ersetzt | **Makro** | Stufe B |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GLiNER tf1-v1 offiziell + Datum | 0.753 | 0.907 | 0.784 | 0.759 | 0.902 | 0.750 | 0.788 | 0.016 | 0.187 | **0.650** | 0.652 |
| GLiNER tf1-v1-en + Datum | 0.768 | 0.916 | 0.780 | 0.786 | 0.902 | 0.750 | 0.900 | 0.000 | 0.364 | **0.685** | 0.688 |
| SLM tf1-v1 + Regeln + Datum | 0.841 | 0.924 | 0.873 | 1.000 | 0.963 | 0.800 | 0.667 | 0.000 | 0.600 | **0.741** | 0.742 |
| SLM tf1-v2 roh | 0.803 | 0.966 | 0.868 | 0.929 | 0.912 | 0.649 | 0.711 | 0.414 | 0.564 | **0.757** | – |
| SLM tf1-v2 + Regeln + Datum | 0.841 | 0.966 | 0.868 | 0.929 | 0.963 | 0.800 | 0.711 | 0.414 | 0.600 | **0.788** | 0.788 |

- Mit tf1-v2 löst das SLM den Gültigkeitsbeginn schon ohne Regel (0.30 → 0.91) und erreicht als
  einziges Verfahren Punkte beim Produkt (0.41). Version sinkt leicht (1.00 → 0.93).
- Bester Stand je Verfahren mit gleicher Nachverarbeitung: **SLM 0.788 gegen GLiNER 0.685**
  (+0.10). GLiNER ist nur bei Organisation klar besser (0.90 gegen 0.71) und beim Gültigkeitsbeginn
  knapp darunter; das SLM liegt in 7 von 9 Feldern vorne oder gleich.
- Vorbehalt: `tf1-v2` enthält Redwood-spezifische Hinweise und ist für GLiNER nicht zugelassen
  (Beschreibungen fliessen dort nicht gleich ein). Der Abstand von 0.741 auf 0.788 ist
  Prompt-Arbeit am SLM, also ungleicher Optimierungsaufwand in die andere Richtung. Der faire
  Kern bleibt: gleiche Beschreibungen und Regeln → SLM 0.741 gegen GLiNER 0.650/0.685.
- GLiNER `tf1-v1-en` ist nach Entwicklung nicht die Hauptvariante; die Zeile zeigt die obere
  Grenze, nicht den eingefrorenen Stand.

## Konfidenzintervalle (gepaarter Bootstrap, 15.11.2026)

`scripts/bootstrap_extraction.py`: 2000 Ziehungen über die 182 Testdokumente, für alle Läufe
dieselben Dokumente (gepaart), Zählungen wie `score_extraction.py`, 95 %-Perzentilintervall,
Seed 0. Die Punktwerte stimmen mit den Tabellen oben überein. Ausgaben unter
`measures-20261114T134444Z/split-0.5.0/ci/` (`run_ci.sh`).

| Test 0.5.0, Stufe A | Makro | 95 %-Intervall | Differenz zu GLiNER tf1-v1 | Intervall Differenz |
|---|---|---|---|---|
| *ohne Datumsregel:* GLiNER tf1-v1 offiziell | 0.633 | [0.587, 0.673] | – | – |
| *ohne Datumsregel:* SLM tf1-v1 + Regeln | 0.651 | [0.607, 0.687] | +0.018 | [−0.021, +0.052] |
| GLiNER tf1-v1 + Datum | 0.650 | [0.603, 0.689] | – | – |
| GLiNER tf1-v1-en + Datum | 0.685 | [0.638, 0.726] | +0.036 | [+0.013, +0.062] |
| SLM tf1-v1 + Regeln + Datum | 0.741 | [0.707, 0.771] | +0.091 | [+0.056, +0.126] |
| SLM tf1-v2 + Regeln + Datum | 0.788 | [0.746, 0.823] | +0.138 | [+0.101, +0.172] |

- Ohne gemeinsame Datumsregel ist der SLM-Vorsprung **nicht gesichert** (Intervall schliesst 0
  ein, in 17 % der Ziehungen ist GLiNER gleich gut oder besser).
- Mit gemeinsamer Datumsregel ist der Vorsprung des SLM in jeder Variante gesichert (0 von 2000
  Ziehungen ≤ 0), auch gegen die bessere GLiNER-Variante tf1-v1-en.
- Die englische Übersetzung verbessert GLiNER gesichert um +0.036 (auf Test; Hauptvariante bleibt
  nach Entwicklung tf1-v1).
- Vorbehalt: Bootstrap über Dokumente erfasst nur die Stichprobe, nicht die Wahl von Regeln und
  Schwellen; die Dokumente teilen Organisationen und Vorlagen, die Intervalle sind daher eher zu eng.

## Produkt: Sensitivitätsbewertung (`product-lenient-v1`, 15.11.2026)

Opt-in in `extraction_scoring.py` / `score_extraction.py --value-norm product-lenient-v1`; Standard
bleibt `strict` (offiziell). Nur für `product_name`, für Gold und Vorhersage gleich: führende
Menge (`48 ×`), Regionspräfix (`EU-West`), Gattungswörter am Ende (`servers`, `capacity`, `GPUs` …)
und Plural-`s` fallen weg. Das Gold bleibt unverändert (fehlende Singular-Belege betreffen nur den
Spanmodus, Redwood wird im Wertmodus bewertet).

| Test 0.5.0, Stufe A, Produkt-F1 | strict | lenient | P / R lenient | Makro lenient |
|---|---|---|---|---|
| GLiNER tf1-v1 + Datum | 0.016 | 0.256 | 0.29 / 0.23 | 0.676 |
| GLiNER tf1-v1-en + Datum | 0.000 | 0.259 | 0.23 / 0.29 | 0.714 |
| SLM tf1-v1 + Regeln + Datum | 0.000 | 0.417 | 0.65 / 0.31 | 0.787 |
| SLM tf1-v2 + Regeln + Datum | 0.414 | 0.712 | 0.70 / 0.72 | 0.821 |

- Das Produktfeld war fast nur ein Bewertungsproblem: mit gleicher, toleranter Normalisierung
  erkennen beide Verfahren Produkte; das SLM deutlich besser.
- Die Rangfolge der Verfahren ändert sich nicht; der Abstand SLM tf1-v1 − GLiNER tf1-v1 wächst
  leicht (+0.111, Intervall [+0.074, +0.146]).
- Die Regel ist aus den Fehlerbildern im Test abgeleitet (Diagnose oben) und daher nur eine
  Sensitivitätsanalyse, kein offizielles Ergebnis. Offiziell wird sie erst mit einer
  Annotationsregel im Datensatz (siehe unten, Punkt 1–2).

## Produktgold 0.5.1 (Regel product-v2, 15.11.2026)

`wipro-rag-datasets` Redwood 0.5.1: Singular und Plural sind Beleg, `Dedicated pool` ist als
`aliases` akzeptierter Wert; Menge, Gattungswörter und Region gehören nicht zum Wert (Details im
Datensatz-README). Nur `product_name` ändert sich (54 Dokumente, 60 neue Belege, 16 Testdokumente
neu `present`). `extraction_scoring.gold_aliases` zählt `aliases` als richtige Werte.
Neubewertung derselben Kandidaten (`run_gold051.sh`, Ausgaben `measures-…/gold-0.5.1/`):

| Test, Stufe A, mit Datumsregel | Produkt strict 0.5.0 → 0.5.1 | Produkt lenient 0.5.0 → 0.5.1 | Makro strict 0.5.1 | Makro lenient 0.5.1 |
|---|---|---|---|---|
| GLiNER tf1-v1 | 0.016 → 0.014 | 0.256 → 0.436 | 0.649 | 0.696 |
| GLiNER tf1-v1-en | 0.000 → 0.000 | 0.259 → 0.405 | 0.685 | 0.730 |
| SLM tf1-v1 | 0.000 → 0.000 | 0.417 → 0.464 | 0.741 | 0.793 |
| SLM tf1-v2 | 0.414 → 0.372 | 0.712 → 0.838 | 0.783 | 0.835 |

- Das neue Gold allein hilft bei strenger Bewertung nicht: Die Modelle geben Produkte mit Menge
  oder Gattungswort aus (`48 × L40S servers`), was nach Regel product-v2 nicht zum Wert gehört.
  tf1-v2 verliert sogar leicht, weil 16 Testdokumente neu Produktgold haben.
- Erst Gold 0.5.1 **und** die Normalisierung `product-lenient-v1` (die genau die Regel
  product-v2 auf die Vorhersage anwendet) machen das Produkt messbar; GLiNER profitiert davon am
  meisten (0.26 → 0.44).
- Abstände bleiben gesichert (strict: SLM tf1-v1 − GLiNER tf1-v1 +0.092 [+0.056, +0.126];
  lenient +0.096 [+0.057, +0.132]).
- **Entschieden 15.11.2026:** `product-lenient-v1` ist ab jetzt die offizielle Bewertung für
  `product_name` (Standard in `score_extraction.py` und `bootstrap_extraction.py`), weil sie die
  Regel product-v2 auf die Vorhersage anwendet. In der Arbeit als nachträgliche, aus Testfehlern
  abgeleitete Regel kennzeichnen. `--value-norm strict` reproduziert alle Zahlen davor; die
  Skripte unter `scripts/gliner_measures/` setzen `strict` ausdrücklich, damit die dokumentierten
  Werte reproduzierbar bleiben.

### Offizieller Stand (Redwood 0.5.1, Test, Stufe A, product-v2, 15.11.2026)

Alle mit gleicher Nachverarbeitung (Rollen-, Ersetzungs-, Datumsregel `date-cue-v1`; GLiNER
zusätzlich Dev-Feldschwellen). Intervalle: gepaarter Bootstrap, 2000 Ziehungen.

| Variante | Makro | 95 %-Intervall | Differenz zu GLiNER tf1-v1 |
|---|---|---|---|
| GLiNER tf1-v1 (Hauptvariante) | 0.696 | [0.647, 0.738] | – |
| GLiNER tf1-v1-en | 0.730 | [0.682, 0.772] | +0.034 [+0.010, +0.060] |
| SLM tf1-v1 | 0.793 | [0.757, 0.824] | +0.096 [+0.057, +0.132] |
| SLM tf1-v2 (Redwood-Hinweise) | 0.835 | [0.796, 0.868] | +0.139 [+0.101, +0.173] |

Ausgaben: `measures-20261114T134444Z/gold-0.5.1/ci-date-lenient.json`.

### Hauptvergleich mit gleichen Beschreibungen (tf1-v1-en, 15.11.2026)

SLM-Lauf mit `tf1-v1-en` (`~/wipro-runs/slm/official-redwood-0.5.0-tf1-v1-en-20261115T091615Z-8ed503b463c1`,
Commit 8ed503b, gemma4:e4b, sonst identisch zu den früheren SLM-Läufen, 182 Dokumente). Damit
erhalten beide Verfahren wörtlich dieselben englischen Feldbeschreibungen. Gold 0.5.1, offizielle
Bewertung product-v2, gleiche Regeln (Rolle, Ersetzung, `date-cue-v1`), Stufe A
(`run_main_comparison.sh`, `gold-0.5.1/ci-main.json`).

GLiNER-Kandidaten stammen aus dem **offiziellen GLiNER-Lauf**
(`official-redwood-0.5.0-20261114T142936Z-8ed503b463c1`, `final.jsonl` + `date-cue-v1`,
`run_official_main.sh`, Ausgaben dort unter `daterule-gold-0.5.1/`). Gegenüber der Neubewertung
vom 14.11. ist tf1-v1-en identisch; tf1-v1 weicht nur beim Kunden ab (0.761 statt 0.753, Makro
0.697 statt 0.696, CPU-Nichtdeterminismus). Die Tabelle zeigt die Werte des offiziellen Laufs.

| Feld | GLiNER tf1-v1 | GLiNER tf1-v1-en | **SLM tf1-v1-en** | SLM tf1-v2 |
|---|---|---|---|---|
| Kunde | 0.761 | 0.768 | **0.841** | 0.841 |
| Kennung | 0.907 | 0.916 | **0.951** | 0.966 |
| Typ | 0.784 | 0.780 | **0.876** | 0.868 |
| Version | 0.759 | 0.786 | **0.963** | 0.929 |
| Beginn | 0.902 | 0.902 | **0.963** | 0.963 |
| Ende | 0.750 | 0.750 | **0.800** | 0.800 |
| Organisation | 0.788 | **0.900** | 0.682 | 0.711 |
| Produkt | 0.436 | 0.405 | **0.687** | 0.838 |
| Ersetzt | 0.187 | 0.364 | **0.600** | 0.600 |
| **Makro** | 0.697 | 0.730 | **0.818** | 0.835 |

- **Hauptergebnis:** SLM tf1-v1-en − GLiNER tf1-v1-en = **+0.088**, 95 %-Intervall
  [+0.050, +0.122], 0 von 2000 Ziehungen ≤ 0. Das SLM ist in 8 von 9 Feldern besser, GLiNER nur
  bei Organisation (0.90 gegen 0.68).
- Englische Beschreibungen helfen beiden: GLiNER +0.034, SLM +0.026 gegenüber tf1-v1.
- tf1-v2 (Redwood-Hinweise, nur SLM) bringt nur noch +0.017 über tf1-v1-en, vor allem beim
  Produkt; der Vorsprung des SLM kommt also nicht aus den Hinweisen.
- Verbleibende Unterschiede: Eingabeschema (GLiNER zwei Durchläufe, 12 Labels in Pass 2,
  Ablenk-Labels), Feldschwellen nur bei GLiNER, Rollen- und Produktregel aus Testfehlern
  abgeleitet, Test mehrfach angesehen; GLiNER ≈ 17-mal schneller, nur CPU.

## Zweites SLM: Qwen3-4B (Lauf 01.12.2026, Bewertung 02.12.2026)

Gleicher Extraktionstest mit einem zweiten SLM, `qwen3:4b-instruct-2507-q4_K_M` (Digest
`0edcdef34593…`, 4.0 Mrd. Parameter, Q4_K_M, Ollama 0.40.13). Eingefrorene Quelle Commit 8ed503b
und Redwood-Test 0.5.0 (182 Dokumente) wie bei den Gemma-Läufen, alle drei Label-Pakete, danach
Rollen- und Ersetzungsregel (`~/wipro-runs/slm/official-redwood-0.5.0-qwen3-4b-20261201T094658Z-8ed503b463c1`,
`launch.sh`). Bewertet wie der offizielle Stand: `date-cue-v1`, Gold 0.5.1, `product-lenient-v1`,
Stufe A, gepaarter Bootstrap mit 2000 Ziehungen (`scripts/gliner_measures/run_qwen_official.sh`,
Ausgaben im Laufordner unter `offiziell-gold-0.5.1/`). GLiNER und Gemma ergeben dabei genau die
Werte der Abschnitte oben.

| Feld | GLiNER tf1-v1-en | Gemma tf1-v1-en | Qwen tf1-v1-en | Gemma tf1-v2 | Qwen tf1-v2 |
|---|---|---|---|---|---|
| Kunde | 0.768 | 0.841 | 0.673 | 0.841 | 0.832 |
| Kennung | 0.916 | 0.951 | 0.873 | 0.966 | 0.830 |
| Typ | 0.780 | 0.876 | 0.805 | 0.868 | 0.856 |
| Version | 0.786 | 0.963 | 0.538 | 0.929 | 0.828 |
| Beginn | 0.902 | 0.963 | 0.809 | 0.963 | 0.857 |
| Ende | 0.750 | 0.800 | 0.522 | 0.800 | 0.714 |
| Organisation | 0.900 | 0.682 | 0.698 | 0.711 | 0.715 |
| Produkt | 0.405 | 0.687 | 0.490 | 0.838 | 0.723 |
| Ersetzt | 0.364 | 0.600 | 0.444 | 0.600 | 0.333 |
| **Makro** | 0.730 | **0.818** | 0.650 | **0.835** | 0.743 |

| Makro-F1, 95 %-Intervall | tf1-v1 | tf1-v1-en | tf1-v2 | Laufzeit je Paket |
|---|---|---|---|---|
| GLiNER | 0.697 [0.647, 0.739] | 0.730 [0.682, 0.772] | – | – |
| Gemma 4 E4B | 0.793 [0.757, 0.824] | 0.818 [0.784, 0.849] | 0.835 [0.796, 0.868] | 83–89 min |
| Qwen3 4B | 0.539 [0.435, 0.628] | 0.650 [0.568, 0.718] | 0.743 [0.686, 0.788] | 28–33 min |

- **Gemma bleibt gesichert vorne.** Qwen − Gemma bei gleichem Paket: tf1-v1-en −0.168
  [−0.240, −0.107], tf1-v2 −0.092 [−0.138, −0.054]; in keiner Ziehung ist Qwen gleich gut.
- **Gegen GLiNER** (tf1-v1-en) ist Qwen mit gleichen Beschreibungen schlechter (−0.080
  [−0.167, −0.007]), mit den Redwood-Hinweisen aus tf1-v2 gleichauf (+0.013 [−0.048, +0.066]).
- **Qwen hängt stark vom Prompt ab** (0.54 → 0.65 → 0.74). Mit tf1-v1 gibt es kaum Werte aus,
  etwa 22 Dokumentkennungen bei 157 im Gold (Kennung F1 0.13), bei hoher Präzision. Gemma
  schwankt zwischen den Paketen nur um 0.04.
- Qwen ist bei Organisation gleichauf mit Gemma; Version, Ende, Kennung und Ersetzungsverweis
  sind klar schwächer.
- **Laufzeit:** Qwen braucht rund ein Drittel der Zeit von Gemma (etwa 10 statt 28 s pro
  Dokument, CPU, 8 Kerne). Der Qwen-Lauf lief abends auf dem sonst unbelasteten Server; unter
  welcher Last die Gemma-Läufe liefen, ist nicht erfasst.
- Kein ungültiges JSON in allen drei Paketen; Werte ohne Textstelle: 17 (tf1-v2), 3 (tf1-v1-en)
  und 2 (tf1-v1).
- **Folgerung:** E37 bleibt, Gemma bleibt das Extraktionsmodell. Der Vorsprung gegenüber GLiNER
  hängt also vom Modell ab und ist kein Effekt jedes kleinen Sprachmodells. Qwen käme nur in
  Frage, wenn die Laufzeit wichtiger wird als die Genauigkeit.
- Vorbehalte: je ein Lauf pro Modell und Paket; die Pakete und Regeln wurden mit Gemma
  entwickelt, was Qwen benachteiligen kann; der Test war schon vorher mehrfach angesehen.

## Produkt: was fehlt (Gold und Bewertung)

Beide Verfahren liegen im Test bei ~0, auf der Entwicklung bei 0.45–0.75. Ursachen:

| Problem | Beispiel | Wirkung |
|---|---|---|
| Gold kennt nur die Pluralform aus `world.json` | Gold `Dedicated pools`; im Text 52-mal `Dedicated pool` (Singular), nicht annotiert | Singular-Funde zählen als falsch, Singular-Stellen fehlen im Gold |
| Gold-Stellen sind oft Tabellenköpfe | `Hosted API unit price per 1M tokens`, `Number of Dedicated pools` | Modelle nennen dort selten das Produkt allein |
| Wertvergleich ist exakt | Gold `L40S`, Modelle `48 × L40S servers` / `L40S servers` | Treffer im Kern, aber kein Wertgleich |
| Benannte Instanzen | `EU-West Dedicated pool`, `US-East Dedicated pool` | unklar, ob Produkt oder Produkt + Region |

Nötig wäre, getrennt im Datensatz und in der Bewertung und für beide Verfahren gleich:

1. **Annotationsregel festlegen** (Datensatz): Produktwert = kanonischer Name; jede Erwähnung im
   Singular oder Plural ist Beleg; Mengenangaben und Gattungswörter (`servers`, `capacity`) gehören
   nicht zum Wert; Region als eigenes Attribut, nicht als Produkt.
2. **Gold nachziehen** (`build.py`): Belegsuche für Singular/Plural, Version 0.5.1 o. ä.
3. **Bewertung** (`extraction_scoring.py`): für `product_name` eine Normalisierung, die Menge
   (`48 ×`), Gattungswörter und Plural-`s` entfernt, oder ein Alias-Feld im Gold, wie heute
   `target` beim Ersetzungsverweis. Gilt für GLiNER und SLM gleich.
4. Danach erst Modellmassnahmen für Produkt bewerten.

## Einordnung (alter Split)

- **Wirksam:** Rollenregel (Kunde 0.13 → 0.71) und Feldschwellen (+0.03 Makro). Mit beiden liegt
  GLiNER auf dem Niveau des bisherigen SLM; mit denselben Regeln auch für das SLM bleibt ein
  kleiner Abstand (0.648 gegen 0.654). GLiNER bleibt besser bei Organisation und Gültigkeitsbeginn.
- **Sprache (`tf1-v1-en`) unklar:** bei fester Schwelle 0.5 leicht schlechter, mit Feldschwellen
  leicht besser; Felder verschieben sich gegenläufig (Beginn besser, Ende schlechter). Kein
  belastbarer Effekt bei 46 Dev-Dokumenten.
- **Produkt bleibt bei ~0** für beide Verfahren: Gold- und Bewertungsfrage (Tabellenköpfe,
  Singular/Plural, exakter Wertvergleich), nicht durch Modelltuning lösbar.
- **Vorbehalt Rollenregel:** aus der Fehleranalyse auf dem Testsplit abgeleitet; Kunde ist auf
  Entwicklung immer Redwood (F1 1.00). Auf CUAD verwirft die Regel fast alle Kundenfunde
  (2321 → 2), weil dort `Licensee`, `Distributor` usw. statt `Customer` stehen; CUAD bewertet
  das Feld nicht, ein unabhängiger Nachweis fehlt. Die Markerliste ist Redwood-nah.
- **Vorbehalt Schwellen:** auf 46 Dev-Dokumenten gewählt, deren Verteilung vom Test abweicht
  (nur GPU-Familien). Für `customer_name` und `supersedes_reference` ist der Sweep ohne Regeln
  aussagelos (F1 0 überall, daher 0.3).

## Reproduktion (Server, herdr-Sitzung `wipro`)

```sh
RUN=~/wipro-runs/gliner/measures-$(date -u +%Y%m%dT%H%M%SZ)
scripts/gliner_measures/run_extract.sh $RUN   # Pane "lauf"
scripts/gliner_measures/run_eval.sh $RUN      # Pane "bewertung", wartet auf EXTRACT_DONE
scripts/gliner_measures/run_cuad.sh $RUN      # optional, CUAD-Kontrolle
scripts/gliner_measures/run_resplit.sh $RUN <gold-0.5.0/extraktion> split-0.5.0  # neuer Split
scripts/gliner_measures/run_daterule.sh $RUN <gold-0.5.0/extraktion>              # Datumsregel
scripts/gliner_measures/run_slm_v2_daterule.sh        # SLM tf1-v2 + Regeln + Datumsregel
scripts/gliner_measures/run_gliner_en_daterule.sh     # GLiNER tf1-v1-en + Datumsregel
scripts/gliner_measures/run_qwen_official.sh          # Qwen3-4B wie der offizielle Stand bewertet
```

## Stand bei Abschluss (Arbeit abgeschlossen am 20.12.2026)

Erledigte Punkte sind vermerkt. Die übrigen wurden nicht mehr umgesetzt und gelten als Ausblick.

- Erledigt mit Redwood 0.5.0 und offiziellem Lauf (siehe oben).
- SLM auf 0.5.0 mit `tf1-v2` gerechnet (erledigt).
- Konfidenzintervalle: erledigt (Abschnitt „Konfidenzintervalle“).
- SLM mit `tf1-v1-en`: erledigt (Abschnitt „Hauptvergleich mit gleichen Beschreibungen“).
- Zweites SLM (Qwen3-4B): erledigt (Abschnitt „Zweites SLM: Qwen3-4B“).
- GLiNER mit einzelnen Feldern oder kleinen Gruppen pro Durchlauf (Labelkonkurrenz in Pass 2):
  zuerst klären, ob Brunos Experimente 1–5 das schon geprüft haben; sonst nur auf Entwicklung.
  Nicht umgesetzt (Ausblick).
- Rollenmarker erweitern (`Licensee`, `Buyer`, …) nur zusammen mit einem bewerteten Rollenfeld
  auf CUAD. Nicht umgesetzt (Ausblick).
- Produktgold überarbeitet: Redwood 0.5.1 (Regel product-v2); `product-lenient-v1` offiziell (15.11.2026).
- Feinabstimmung (LoRA) mit synthetischen Familien, die nicht im Test vorkommen. Nicht umgesetzt
  (Ausblick).
