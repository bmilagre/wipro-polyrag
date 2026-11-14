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

## Einordnung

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
```

## Offen

- Entwicklungssplit repräsentativ machen (Kunden-Familie in die Entwicklung oder
  Leave-one-family-out), dann Schwellen und Regeln dort neu einfrieren.
- Rollenmarker erweitern (`Licensee`, `Buyer`, …) nur zusammen mit einem bewerteten Rollenfeld
  auf CUAD.
- Produktgold überarbeiten (eigenes Repo `wipro-rag-datasets`).
- Feinabstimmung (LoRA) mit synthetischen Familien, die nicht im Test vorkommen.
