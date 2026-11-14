# GLiNER `optimized-twopass`: Hypothese und VM-Test (Redwood)

Stand: 14.11.2026. Ergänzt [extraktion-gliner.md](extraktion-gliner.md). Kompakte Stufe-A-Zahlen:
[manifeste/gliner-optimized-twopass-redwood-test-stage-a.json](manifeste/gliner-optimized-twopass-redwood-test-stage-a.json).

## Hypothese

Die eingefrorene Zwei-Pass-Methode aus Experiment 6 (Diagnostik Redwood development,
Macro-F1 ≈ **0.499 → 0.592**, siehe lokale `runs/gliner-diagnostics`) soll auf dem
**Redwood-Test** (235 Dokumente) die Stufe-A-Wert-Metrik gegenüber dem originalen
Single-Pass verbessern, ohne den Default `--strategy original` zu ersetzen.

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

## CUAD Test

Sequenziell nach Redwood gestartet; zum Stand **2026-11-14T10:39Z** noch laufend
(Logfortschritt im VM-Laufverzeichnis, typisch wenige von 50). Kein Abschlussclaim und
kein Neustart der laufenden Jobs.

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

# Bewertung
$PY $SRC/scripts/score_extraction.py \
  --predictions $RUN/redwood-test/candidates.jsonl \
  --gold ~/wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion \
  --output $RUN/redwood-test/tf1.json
```

Rohdaten / Manifeste auf der VM: `$RUN/redwood-test/candidates.{jsonl,raw.jsonl,full.jsonl,manifest.json}`,
`$RUN/launch_manifest.json`, `$RUN/COMMIT` (= `ea6a4134c10c…`). Kein Korpus und keine
Geheimnisse im Git — nur diese Doku und das kompakte Manifest unter `docs/manifeste/`.
