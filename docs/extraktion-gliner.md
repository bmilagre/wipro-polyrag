# TF1: GLiNER-Extraktion (Vorbereitung)

Stand: 12.11.2026. Gegenstück zur [SLM-Extraktion](extraktion-slm-e4b.md). Die Testläufe auf
dem Projektserver stehen noch aus.

## Konfiguration

| Punkt | Wert |
|---|---|
| Checkpoint | `fastino/gliner2.5-multi-v1`, Revision `cf5593a5d45e3bbf204b9df621b13b1c0cf25ee3`, Boundary-Architektur, 1.1 GB |
| Laufzeit | GLiNER2 2.1.0, torch 2.15.0 (CPU), transformers 5.22.2 (Extra `extraction`, `uv.lock`) |
| Fenster | 384 Wörter, 64 Überlappung, Batchgrösse 1 (wie SLM) |
| Feldbeschreibungen | Label-Paket `tf1-v2` (Default), identisch mit SLM; TF1-v1: `--labels-pack tf1-v1` (siehe [extraktion-labels-tf1-v2.md](extraktion-labels-tf1-v2.md)) |
| `document_type` | `classify_text_long` über das ganze Dokument, ein Label aus derselben Liste mit 19 Labels wie beim SLM |
| Schwelle | 0.5 (auf Entwicklung gewählt, siehe unten) |
| Prozessor | `extract_document` mit `field-context-v1` |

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

## Läufe auf dem Server (vorbereitet, nicht gestartet)

Erst nach dem CUAD-Lauf des SLM, damit die Laufzeiten nicht durch geteilte CPU verfälscht werden.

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
