# GLiNER `optimized-twopass`: Hypothese und VM-Test (Redwood + CUAD)

Stand: 14.11.2026. Ergänzt [extraktion-gliner.md](extraktion-gliner.md). Kompakte Stufe-A-Zahlen:
[manifeste/gliner-optimized-twopass-redwood-test-stage-a.json](manifeste/gliner-optimized-twopass-redwood-test-stage-a.json),
[manifeste/gliner-optimized-twopass-cuad-test-stage-a.json](manifeste/gliner-optimized-twopass-cuad-test-stage-a.json).

## Hypothese

Die eingefrorene Zwei-Pass-Methode aus Experiment 6 (Diagnostik Redwood development,
Macro-F1 ≈ **0.499 → 0.592**, siehe lokale `runs/gliner-diagnostics`) soll auf dem
**Redwood-Test** (235 Dokumente) die Stufe-A-Wert-Metrik gegenüber dem originalen
Single-Pass verbessern, ohne den Default `--strategy original` zu ersetzen. CUAD50
(Span/Name) dient als separater Realtext-Check derselben fixierten Konfiguration.

Wichtig: Original-GLiNER und optimiertes GLiNER nutzen **nicht** dasselbe Eingabeschema
wie das SLM mit gemeinsamem `tf1-v2`. Label-Vergleiche Original vs. Optimized gehören
zur GLiNER-Methodenstudie; SLM ist Referenz, kein identisches Setup.

## Fixierte Strategie `optimized-twopass`

| Punkt | Wert |
|---|---|
| Pass 1 | Originales TF1-v1 Neun-Feld-Schema + `classify_text_long`; nur `document_type` behalten |
| Pass 2 | Acht Kernfelder + vier Distraktoren; ohne Classify / ohne `document_type` |
| Schwelle / Fenster | 0.5; 384 Wörter, Überlappung 64; Batch 1 |
| Nachverarbeitung | Gemeinsamer Prozessor / Evidence-Scoring (Distraktoren vor Bewertung entfernt) |
| Checkpoint | `cf5593a5d45e3bbf204b9df621b13b1c0cf25ee3` (`fastino/gliner2.5-multi-v1`) |
| VM-Deps | gliner2 **2.1.0**, torch **2.15.0+cpu**, transformers **5.22.2**; `torch_threads` **8** (Manifest) |

## Attribution: ausgeführter Commit vs. PR-Rewrite

Der unveränderliche VM-Lauf

`~/wipro-runs/gliner/opt-twopass-20261114T101009Z-ea6a4134c10c`

wurde mit Commit **`ea6a4134c10cbc53c1bce8dff0c3d719ee7a9b93`** gestartet (git-archive unter
`~/wipro-runs/src/wipro-polyrag-ea6a4134c10c`). Ein späterer PR-History-Rewrite entfernt
nur `Co-authored-by`-Trailer (Autorenschaft); **Bäume/Code der Extraktions-Commits bleiben
identisch**. Neue PR-SHAs ändern nicht die ausgeführte Quelle — Attribution bleibt am
ausgeführten SHA `ea6a4134c10c`.

Status (VM): `phase=done`, `finished_at=2026-11-14T12:04:22Z`, Redwood und CUAD
`exit_code=0` / `score_exit_code=0`.

## Redwood Test — Stufe A (`test/value`)

Vollständig: **235** Dokumente, **0** fehlende Predictions. Schema Stufe A = Wertgleichheit;
CUAD span/name-Felder bleiben separat und hier unbewertet.

| Lauf | Macro-F1 |
|---|---|
| GLiNER original (Single-Pass) | **0.422916** |
| GLiNER `optimized-twopass` | **0.514936** |
| SLM-Referenz (Gemma4-E4B) | **0.630977** |

Lokale Score-Kopien (gitignored): `runs/vm-tf1/optimized-redwood-test/tf1.json`,
`runs/vm-tf1/optimized-redwood-test/slm-reference.json`, Baseline
`runs/vm-tf1/gliner-redwood-test/tf1.json`.

### Hervorhebungen (Original → Optimized)

| Feld | Änderung |
|---|---|
| `effective_date` | TP **30→33**, FP **183→22** (stark weniger Falschalarme) |
| `organization_name` | TP **379→363**, F1 **0.9002→0.8875** (leichter Rückgang) |
| `customer_name` | F1 **0.0245→0.128** |
| `supersedes_reference` | bleibt **0** |
| `product_name` | F1 **0.0113** (weiter schwach) |

### Stufe-A-Tabelle (P / R / F1, TP/FP/FN)

**Optimized `optimized-twopass`**

| Feld | P | R | F1 | TP | FP | FN |
|---|---:|---:|---:|---:|---:|---:|
| customer_name | 0.109 | 0.156 | 0.128 | 21 | 172 | 114 |
| document_identifier | 0.773 | 1.000 | 0.872 | 201 | 59 | 0 |
| document_type | 0.804 | 0.749 | 0.775 | 176 | 43 | 59 |
| document_version | 0.529 | 1.000 | 0.692 | 18 | 16 | 0 |
| effective_date | 0.600 | 0.971 | 0.742 | 33 | 22 | 1 |
| expiration_date | 0.357 | 1.000 | 0.526 | 15 | 27 | 0 |
| organization_name | 0.912 | 0.864 | 0.888 | 363 | 35 | 57 |
| product_name | 0.012 | 0.011 | 0.011 | 1 | 81 | 94 |
| supersedes_reference | 0.000 | 0.000 | 0.000 | 0 | 35 | 24 |

**Original single-pass** (Auszug der gleichen Felder): Macro **0.423**; `effective_date`
TP30/FP183; `organization_name` TP379 F1 0.900; `customer_name` F1 0.025; `product_name` 0;
`supersedes_reference` 0. Volle Zahlen im Manifest-JSON.

## CUAD Test — Stufe A (`test/span`, 50 Dokumente)

Abgeschlossen im selben VM-Lauf (`cuad-test/`), **50** Dokumente, **0** fehlende
Predictions. Kein gemischtes Macro über bewertete und unbewertete Felder — nur die
annotierten Span-/Name-Felder zählen. Die übrigen sechs Kernfelder bleiben unbewertet
(eingeschränkte CUAD-Annotationsabdeckung); Predictions dort erscheinen nur als
`unscored_predictions`.

Lokale Score-Kopien (gitignored): `runs/vm-tf1/gliner-cuad-test/tf1.json`,
`runs/vm-tf1/optimized-cuad-test/tf1.json`,
`runs/vm-tf1/optimized-cuad-test/slm-reference.json`,
`runs/vm-tf1/optimized-cuad-test/candidates.manifest.json`
(SHA-256 Manifest `03ed1f44…`, tf1 `181fb48d…`, identisch zur VM).

### Span / Name — F1 (Original → Optimized vs SLM)

| Feld | Original | Optimized | SLM |
|---|---:|---:|---:|
| `effective_date` | 0.109929 | 0.134199 | 0.232727 |
| `expiration_date` | 0.141844 | 0.164440 | 0.289474 |
| `organization_name` (span) | 0.025651 | 0.025083 | 0.129070 |
| `organization_name:names` | 0.267615 | 0.280453 | 0.529537 |

### P / R / F1 und Zähler (Stufe A)

**`effective_date`**

| Lauf | P | R | F1 | Pred | Hits | Gold | Gold-Hits | False Pred |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Original | 0.058935 | 0.815789 | 0.109929 | 526 | 31 | 38 | 31 | 495 |
| Optimized | 0.073113 | 0.815789 | 0.134199 | 424 | 31 | 38 | 31 | 393 |
| SLM | 0.135021 | 0.842105 | 0.232727 | 237 | 32 | 38 | 32 | 205 |

**`expiration_date`**

| Lauf | P | R | F1 | Pred | Hits | Gold | Gold-Hits | False Pred |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Original | 0.095238 | 0.277778 | 0.141844 | 168 | 16 | 54 | 15 | 152 |
| Optimized | 0.116788 | 0.277778 | 0.164440 | 137 | 16 | 54 | 15 | 121 |
| SLM | 0.500000 | 0.203704 | 0.289474 | 22 | 11 | 54 | 11 | 11 |

**`organization_name` (span)**

| Lauf | P | R | F1 | Pred | Hits | Gold | Gold-Hits | False Pred |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Original | 0.013132 | 0.548872 | 0.025651 | 10813 | 142 | 266 | 146 | 10671 |
| Optimized | 0.012843 | 0.533835 | 0.025083 | 10667 | 137 | 266 | 142 | 10530 |
| SLM | 0.076095 | 0.424812 | 0.129070 | 1393 | 106 | 266 | 113 | 1287 |

**`organization_name:names`**

| Lauf | P | R | F1 | Pred | Hits | Gold | Gold-Hits | False Pred |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Original | 0.162470 | 0.758475 | 0.267615 | 1231 | 200 | 236 | 179 | 1031 |
| Optimized | 0.172474 | 0.750000 | 0.280453 | 1148 | 198 | 236 | 177 | 950 |
| SLM | 0.420091 | 0.716102 | 0.529537 | 438 | 184 | 236 | 169 | 254 |

Original → Optimized: **102** weniger False Predictions bei `effective_date` und **31**
weniger bei `expiration_date` bei unveränderten Hits (31 bzw. 16). Organisation: leichter
Span-Verlust, leichter Gewinn bei Names. Volle exakte Floats im CUAD-Manifest-JSON.

### Unbewertete sechs Felder (nur `unscored_predictions`, Optimized)

| Feld | unscored_predictions |
|---|---:|
| customer_name | 2321 |
| document_identifier | 793 |
| document_type | 5588 |
| document_version | 641 |
| product_name | 2088 |
| supersedes_reference | 166 |

## Kurzfazit TF1 (Redwood + CUAD)

Das SLM (Gemma4-E4B) bleibt insgesamt stärker. `optimized-twopass` verbessert Redwood
Stufe-A Macro-F1 klar (**0.422916 → 0.514936**, SLM **0.630977**). Auf CUAD50 sind die
Gewinne bescheiden und gemischt (Datumsfelder präziser bei gleichen Hits; Organisation
span leicht schwächer, names leicht besser) und bleiben unter der SLM-Referenz. Kein
Anspruch, TF1 sei damit universell gelöst.

## Limitationen

- Unterschiedliche Modelleingaben: Optimized friert `tf1-v1` + Zwei-Pass ein; SLM nutzt
  gemeinsames `tf1-v2` — Vergleiche Original/Optimized vs. SLM sind Referenz, kein
  identisches Setup.
- Konfiguration auf Entwicklung gewählt und für den Testlauf fixiert (Schwelle 0.5,
  Fenster, Distraktoren); kein Nachziehen nach Testeinblick.
- Synthetisches Redwood (Wertmetrik) vs. echte CUAD-Verträge (Span/Name) mit
  eingeschränkter Annotationsabdeckung — getrennte Ergebnisblöcke, kein gemischtes Macro.

## Reproduktion (VM, unveränderlicher Lauf)

```sh
# Quelle: git archive des ausgeführten Commits (nicht der aktive Checkout)
RUN=~/wipro-runs/gliner/opt-twopass-20261114T101009Z-ea6a4134c10c
SRC=~/wipro-runs/src/wipro-polyrag-ea6a4134c10c
CK=~/wipro-data/gliner/cf5593a5d45e3bbf204b9df621b13b1c0cf25ee3
PY=~/wipro-polyrag/.venv/bin/python
L=~/wipro-data/cuad/document_type_labels.txt

# Redwood test (bereits score=0 abgeschlossen)
$PY $SRC/scripts/extract_documents.py \
  ~/wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl \
  --checkpoint $CK --model-id fastino/gliner2.5-multi-v1 --labels $L \
  --gold ~/wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion \
  --split test --strategy optimized-twopass --threshold 0.5 \
  --output $RUN/redwood-test/candidates.jsonl

# Bewertung Redwood
$PY $SRC/scripts/score_extraction.py \
  --predictions $RUN/redwood-test/candidates.jsonl \
  --gold ~/wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion \
  --output $RUN/redwood-test/tf1.json

# CUAD test (50, span; bereits score=0 abgeschlossen)
$PY $SRC/scripts/extract_documents.py \
  ~/wipro-rag-datasets/datasets/cuad/build/corpus.jsonl \
  --checkpoint $CK --model-id fastino/gliner2.5-multi-v1 --labels $L \
  --gold ~/wipro-rag-datasets/datasets/cuad/build/extraktion \
  --split test --strategy optimized-twopass --threshold 0.5 \
  --output $RUN/cuad-test/candidates.jsonl

$PY $SRC/scripts/score_extraction.py \
  --predictions $RUN/cuad-test/candidates.jsonl \
  --gold ~/wipro-rag-datasets/datasets/cuad/build/extraktion \
  --output $RUN/cuad-test/tf1.json
```

Rohdaten / Manifeste auf der VM: `$RUN/{redwood,cuad}-test/candidates.{jsonl,raw.jsonl,full.jsonl,manifest.json}`,
`$RUN/launch_manifest.json`, `$RUN/COMMIT` (= `ea6a4134c10c…`), `$RUN/status.json`. Kein Korpus und keine
Geheimnisse im Git — nur diese Doku und die kompakten Manifeste unter `docs/manifeste/`.
