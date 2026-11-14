# TF1: GLiNER-Extraktion (Vorbereitung)

Stand: 14.11.2026. Gegenstück zur [SLM-Extraktion](extraktion-slm-e4b.md).

## Konfiguration

| Punkt | Wert |
|---|---|
| Checkpoint | `fastino/gliner2.5-multi-v1`, Revision `cf5593a5d45e3bbf204b9df621b13b1c0cf25ee3`, Boundary-Architektur, 1.1 GB |
| Laufzeit | GLiNER2 2.1.0, torch 2.15.0 (CPU), transformers 5.22.2 (Extra `extraction`, `uv.lock`) |
| Fenster | 384 Wörter, 64 Überlappung, Batchgrösse 1 (wie SLM) |
| Strategie | `--strategy original` (Default, Single-Pass) oder opt-in `--strategy optimized-twopass` |
| Feldbeschreibungen | Bei `original`: Label-Paket `tf1-v2` (Default), identisch mit SLM; TF1-v1: `--labels-pack tf1-v1`. Bei `optimized-twopass`: **immer** eingefrorene `tf1-v1`-Kernbeschreibungen (Experiment 6); Kombination mit `tf1-v2` wird abgelehnt (siehe [extraktion-labels-tf1-v2.md](extraktion-labels-tf1-v2.md)) |
| `document_type` | `original`: `classify_text_long` über das ganze Dokument, ein Label aus derselben Liste mit 19 Labels wie beim SLM. `optimized-twopass`: Classify nur in Pass1 (volles 9-Feld-Schema; nicht Typ allein) |
| Schwelle | 0.5 (auf Entwicklung gewählt, siehe unten) |
| Prozessor | gemeinsamer `field-context-v1` / `validate_fields` nach dem Strip der Distraktoren |

### Opt-in: `optimized-twopass` (Experiment 6)

Zwei-Pass-GLiNER, **nicht** stillschweigend Default. Diagnostik auf Redwood development:
Macro-F1 (None→0) Baseline9 ≈ **0.499** → Two-pass ≈ **0.592**; CUAD gemischt (separater
Diagnostiklauf). Das ist eine **GLiNER-Methodenverbesserung**, kein Anspruch auf identisches
Eingabeschema wie beim SLM mit gemeinsamem `tf1-v2`.

1. **Pass1:** volles originales Neun-Feld-Schema + `classify_text_long` (frozen19-Vokabular);
   nur `document_type`-Kandidaten behalten. Label-Isolation (Typ allein) verändert die Ausgabe —
   deshalb kein vereinfachter Typ-Aufruf.
2. **Pass2:** übrige acht Kernfelder mit denselben `tf1-v1`-Beschreibungen plus vier
   Distraktoren (exakt Experiment 5: `contact person`, `invoice date`, `payment due date`,
   `software version`); ohne `document_type` / ohne Classify. Roh-Distraktorausgaben bleiben
   in `.raw.jsonl` / `.full.jsonl`; vor dem gemeinsamen Prozessor und der Bewertung werden
   Distraktoren entfernt und die Passes gemerged.

```sh
# Opt-in optimized (labels-pack weglassen oder explizit tf1-v1)
uv run --extra extraction python scripts/extract_documents.py ... \
  --strategy optimized-twopass --threshold 0.5 --output runs/gliner-opt-.../candidates.jsonl
```

## Schwelle auf Entwicklung

46 Dokumente (NFC, KLD), Gold 0.4.1, Stufe A, F1. Lokal gerechnet (Laufzeiten daher nicht
berichtet); die Wahl hängt nur von den Extraktionswerten ab. Regel: höchstes Makro-F1.

| Feld | 0.3 | 0.5 | 0.7 |
|---|---|---|---|
| customer_name | 0.000 | 0.000 | 0.000 |
| document_identifier | 0.696 | 0.709 | 0.776 |
| document_type | 0.742 | 0.759 | 0.767 |
| document_version | 0.571 | 0.727 | 0.750 |
| effective_date | 0.259 | 0.275 | 0.267 |
| expiration_date | 0.375 | 0.400 | 0.429 |
| organization_name | 0.952 | 0.952 | 0.951 |
| product_name | 0.833 | 0.674 | 0.257 |
| supersedes_reference | 0.000 | 0.000 | 0.000 |
| **Makro-F1** | 0.492 | **0.500** | 0.466 |

0.5 ist gewählt; der Abstand zu 0.3 ist klein (product_name besser bei 0.3, die übrigen Felder
bei 0.5). Beobachtungen auf Entwicklung:

- `customer_name`: GLiNER nennt Personen (Absender, Unterzeichnende) statt der Kundenfirma.
- `supersedes_reference`: 8 Funde, keiner trifft.
- `document_type`: die Klassifikation ist bei gefundenem Textbeleg meist richtig; bei 5 von 46
  Dokumenten fehlt ein `document_type`-Textfund, das Label entfällt (gleiche Regel wie beim SLM).

## VM-Test `optimized-twopass` (Redwood + CUAD abgeschlossen)

Unveränderlicher Lauf `~/wipro-runs/gliner/opt-twopass-20261114T101009Z-ea6a4134c10c`
(ausgeführter Commit `ea6a4134c10c…`, `phase=done` 2026-11-14T12:04:22Z). Redwood Test
Stufe-A Macro-F1 original **0.422916** → optimized **0.514936** (SLM **0.630977**). CUAD50
Span/Name: modest/mixed (z. B. `effective_date` **0.109929→0.134199**, SLM **0.232727**);
SLM insgesamt stärker. Details, Limitationen und Reproduktion:
[extraktion-gliner-optimized-twopass-vm.md](extraktion-gliner-optimized-twopass-vm.md);
Manifeste:
[manifeste/gliner-optimized-twopass-redwood-test-stage-a.json](manifeste/gliner-optimized-twopass-redwood-test-stage-a.json),
[manifeste/gliner-optimized-twopass-cuad-test-stage-a.json](manifeste/gliner-optimized-twopass-cuad-test-stage-a.json).

## Läufe auf dem Server (Baseline original, historisch)

Für den historischen Single-Pass-Default erst nach dem CUAD-Lauf des SLM, damit die
Laufzeiten nicht durch geteilte CPU verfälscht werden.

1. Checkpoint auf den Server kopieren (vom PC, 1.1 GB):

   ```sh
   scp -r ~/.cache/huggingface/hub/models--fastino--gliner2.5-multi-v1/snapshots/cf5593a5d45e3bbf204b9df621b13b1c0cf25ee3 wipro:wipro-data/gliner/
   ```

2. Auf dem Server Code holen und Extra installieren:

   ```sh
   cd ~/wipro-polyrag && git pull && uv sync --inexact --extra extraction
   ```

3. Läufe (Redwood Entwicklung und Test, CUAD Entwicklung und Test), Schwelle 0.5, Labelliste
   wie beim SLM (`~/wipro-data/cuad/document_type_labels.txt`):

   ```sh
   export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
   CK=~/wipro-data/gliner/cf5593a5d45e3bbf204b9df621b13b1c0cf25ee3
   L=~/wipro-data/cuad/document_type_labels.txt
   R=../wipro-rag-datasets/datasets/redwood-contracts-ext/build
   C=~/wipro-data/cuad/build
   X="uv run --extra extraction python scripts/extract_documents.py --checkpoint $CK --model-id fastino/gliner2.5-multi-v1 --labels $L --threshold 0.5"
   $X $R/corpus.jsonl --gold $R/extraktion --split development --output runs/gliner-dev/candidates.jsonl
   $X $R/corpus.jsonl --gold $R/extraktion --split test --output runs/gliner-test/candidates.jsonl
   $X $C/corpus.jsonl --gold $C/extraktion --split development --output runs/gliner-cuad-dev/candidates.jsonl
   $X $C/corpus.jsonl --gold $C/extraktion --split test --output runs/gliner-cuad-test/candidates.jsonl
   ```

4. Bewertung wie beim SLM mit `scripts/score_extraction.py` (Redwood nach Wert, CUAD nach
   Textstellen, E34).
