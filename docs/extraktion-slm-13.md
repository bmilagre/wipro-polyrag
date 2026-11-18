# SLM-Extraktion mit 13 Attributen

Das Profil `slm-v3-v1` ergänzt die bisherigen neun Kernfelder um:

| Feld | Bedeutung |
|---|---|
| `supplier_name` | Anbieter / Lieferant mit belegter Rolle |
| `contract_identifier` | Kennung eines erwähnten Vertrags |
| `amends_reference` | Verweis auf ein geändertes oder ergänztes Dokument |
| `references_document` | Verweis auf ein anderes identifizierbares Dokument |

## Extraktion starten

Im Projektverzeichnis, bei laufendem Ollama mit verfügbarem Modell:

```sh
uv run python scripts/extract_documents_slm.py \
  ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl \
  --model gemma4:e4b --no-think --labels-pack slm-v3-v1 \
  --gold ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion \
  --split development --output runs/slm-13-dev/candidates.jsonl
```

Ein neues Ausgabeverzeichnis verwenden. Das Skript verhindert das Fortsetzen mit einem anderen Feldprofil. Die Ausgabe enthält das Profil, seinen Hash und alle angefragten Felder, auch wenn keine Werte gefunden wurden. Das neue Profil nutzt standardmässig 8192 Kontext- und 1024 Antworttokens; anpassbar über `--num-ctx` und `--num-predict`. Diese Budgets sind Startwerte, keine bereits gemessene Qualitätsgarantie.

Die Vergleichs-App zeigt die zusätzlichen Felder mit deutschen Bezeichnungen an. Dort den neuen Run-Ordner auswählen. Vorhandene Runs werden nicht nachträglich um neue Extraktionen ergänzt.

Die Ergebnisse können [zusammen mit den Embeddings oder nachträglich nach JSONB importiert werden](extraktion-jsonb-import.md).

## Bewerten

```sh
uv run python scripts/score_extraction.py runs/slm-13-dev/candidates.jsonl \
  ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion \
  --split development --out runs/slm-13-dev/score.json
```

Das Feldprofil wird aus der Ausgabe erkannt; alternativ explizit `--labels-pack slm-v3-v1` angeben. Neue Felder ohne Gold-Annotation werden nicht als falsch gewertet, sondern als nicht bewertet ausgewiesen. Für belastbare Resultate müssen sie zuerst annotiert werden.

Die bisherigen `tf1-*`-Profile und die GLiNER-Strategien behalten ihre neun Felder. Die Standardauswahl bleibt `tf1-v2`; das 13-Felder-Profil wird explizit gewählt. Die bisherigen TF1-Bootstrap- und Schwellen-Sweeps bleiben auf die neun Kernfelder beschränkt. Ein Vergleich über 13 Felder ist kein direkter Ersatz für die bisherigen TF1-Ergebnisse.

Für alle neuen Werte gilt die bestehende Belegprüfung. Fachlich ungeklärte Werte bleiben Kandidaten. Für AGE-Kanten ist der separate Schritt [Graphen erstellen](graph-erstellung.md) erforderlich.

Für grosse Korpora: [Extraktion auf mehreren Rechnern](extraktion-verteilt.md) mit `--shard`, `--workers` und `scripts/merge_shards.py`.
