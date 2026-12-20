# E24-Extraktion: Modal (vLLM, H100), On-Prem-Vergleich, Zusammenführen und Auswerten

Es gibt zwei getrennte Läufe mit denselben Prompts und demselben Code:

| Lauf | Wo | Was | Zweck |
|---|---|---|---|
| `full-e24-v2b` | Modal, vLLM auf H100 | alle 256 Teile, Attribute + Relationen | **Hauptlauf** für JSONB-Import und Graph |
| `full-e24-v2b-onprem` | Laptop (RTX 3060) + Projektserver (CPU), Ollama | Teile 1–3 komplett, Teil 4 nur Attribute | Laufzeit on-prem (Latenz, Pflegeaufwand) und Vergleich Ollama gegen vLLM auf denselben Dokumenten |

vLLM rechnet `google/gemma-4-E4B-it` in BF16 mit Revision `4ecc2ba6…`, Ollama `gemma4:e4b` quantisiert. Die Ergebnisse sind ähnlich, aber nicht identisch. Darum werden die beiden Läufe **nie gemischt**: Jeder Teil hält Modell-Digest und Laufzeitumgebung fest, und das Zusammenführen lehnt gemischte Teile ab. Einzige Ausnahme ist die Nacharbeit der 761 fehlgeschlagenen Dokumente des Hauptlaufs ([E40](entscheidungen.md), [Zusammenführung](extraktion-zusammenfuehrung.md)). Vor dem Hauptlauf prüft `validate`, ob vLLM auf Redwood-Development die TF1-Qualität erreicht.

Der Bestand umfasst 50'281 Dokumente mit 120'024 Fenstern (384/64 Wörter).

## Kosten und Dauer (Schätzung)

Annahmen:

- pro Fenster zwei Modellaufrufe (Attribute, Relationen), zusammen ≈ 240'000 Aufrufe;
- ≈ 1'000–1'500 Eingabe-Tokens und ≈ 150–400 Antwort-Tokens pro Aufruf;
- vLLM mit 48 parallelen Anfragen pro H100.

Daraus ergeben sich **≈ 5–8 H100-Stunden** (H100 $3.95/h plus CPU/RAM). Mit 4 Containern dauert der Lauf **≈ 1.5–2.5 h**, die Kosten liegen bei **≈ $25–45**. Dazu kommen `prepare` und `validate`, zusammen < $5. Der tatsächliche Durchsatz steht nach `validate` und den ersten Teilen im Bericht (`summarize_extraction_run.py`).

## Für Bruno: Modal ausführen

Alles läuft auf dem Projektserver in der herdr-Sitzung `wipro`.

### 1. Code und Modal-CLI

```bash
cd ~/wipro-polyrag
git fetch origin && git switch feat/slm-parallel-sharding && git pull --ff-only
uv sync --frozen
uv tool install modal && modal setup          # einmalig
```

Den Commit nicht wechseln, solange Modal läuft. Jeder Teil prüft den Code-Hash. Im Modal-Dashboard ein Ausgabenlimit setzen, z.B. $100.

### 2. Plan und Eingaben

Den Plan einmal auf dem Server anlegen. Er enthält die Labels mit den drei EnterpriseRAG-Typen `meeting_transcript`, `issue_ticket` und `pull_request`.

```bash
uv run python scripts/run_shards.py init runs/full-e24-v2b --corpus data/search-corpus-e24-v2/corpus.jsonl \
  --labels docs/manifeste/document-type-labels-e24-v2.txt --shards 256 --device modal=1-256
modal volume create wipro-e24
modal volume put wipro-e24 data/search-corpus-e24-v2/corpus.jsonl /data/corpus.jsonl
modal volume put wipro-e24 ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion /data/extraktion
modal volume put wipro-e24 runs/full-e24-v2b/plan.json /runs/full-e24-v2b/plan.json
modal volume put wipro-e24 runs/full-e24-v2b/document-type-labels.txt /runs/full-e24-v2b/document-type-labels.txt
```

### 3. Modell vorbereiten und validieren

```bash
modal run scripts/modal_extract.py::prepare      # lädt google/gemma-4-E4B-it@4ecc2ba6 ins Volume
modal run scripts/modal_extract.py::validate     # Redwood development: Attribute + Relationen, Score
```

`validate` gibt am Ende den Score aus (Stufe A, Makro-F1 über die 9 Kernfelder). **Weiterfahren nur, wenn er nicht deutlich unter dem Ollama-Wert auf dem Laptop liegt.** Referenz: Ollama auf dem Laptop 0.824 ([Prompt-Tests](extraktion-verteilt.md#prompt-tests-18112026)); unter etwa 0.79 nicht weiterfahren. Bei grösseren Abweichungen Cyrill melden. Die Ausgabe liegt im Volume unter `/validation/vllm/dev/`.

### 4. Hauptlauf

```bash
modal run --detach scripts/modal_extract.py::main --shards 1-256 --containers 4
modal run scripts/modal_extract.py::status
```

- Jeder Container startet vLLM einmal. Dann rechnet er seine Teile ab, zuerst die Attribute, danach die Relationen.
- Fortschritt landet alle 5 Minuten im Volume. Bricht Modal einen Container ab, wird er wiederholt und setzt fort.
- Derselbe Befehl nochmals überspringt fertige Teile. Für einen Pilot vorher z.B. `--shards 1-8 --containers 1` laufen lassen und mit `summarize_extraction_run.py` das Tempo prüfen.
- Relationen: Unvollständige Dokumente, etwa wegen abgeschnittener Antworten, werden pro Teil bis zu dreimal neu versucht. Was dann noch fehlt, erscheint als `NOT FINISHED`.
- Ollama statt vLLM (langsamer, teurer, identisch mit dem lokalen Lauf): `WIPRO_MODAL_BACKEND=ollama modal run …`.

Kleinere Läufe auf einem anderen Korpus (z. B. `rel36-e24`, E44): Plan, Labels und Korpus ins Volume laden, dann `modal run scripts/modal_extract.py::main --shards 1 --containers 1 --run <name> --corpus /vol/data/<datei>`. Seit 25.11.2026 startet vLLM mit `VLLM_USE_FLASHINFER_SAMPLER=0`, weil ein neu gebautes Image eine FlashInfer-Version mit Kompilierschritt ohne `nvcc` enthielt ([Versionskanten](extraktion-versionskanten.md)).

### 5. Ergebnisse holen (auf dem Server)

```bash
modal volume get wipro-e24 /runs/full-e24-v2b modal-results/
ls modal-results/full-e24-v2b/attributes | head
rsync -a --ignore-existing modal-results/full-e24-v2b/ runs/full-e24-v2b/
```

Vor dem `rsync` mit `ls` prüfen, wo die `shard-*`-Ordner liegen.

## Nacharbeit des abgeschlossenen Hauptlaufs

Für die separat als ZIP übergebenen 761 Nacharbeitsdokumente gibt es eine
[Anleitung mit Agent-Auftrag und lokaler Paketprüfung](extraktion-nacharbeit.md).
Der Vollbestand und die Nacharbeitsunterlagen werden nicht in Git gespeichert.

## Für Cyrill: On-Prem-Lauf

Plan auf dem Server anlegen, Ordner und Korpus auf den Laptop kopieren:

```bash
uv run python scripts/run_shards.py init runs/full-e24-v2b-onprem --corpus data/search-corpus-e24-v2/corpus.jsonl \
  --labels docs/manifeste/document-type-labels-e24-v2.txt --shards 256 --device laptop=1-3 --device server=4 --device rest=5-256
WIPRO_HOST=server uv run python scripts/run_shards.py run runs/full-e24-v2b-onprem --device server --job attributes
```

```powershell
$env:WIPRO_HOST = "laptop"; uv run python scripts/run_shards.py run runs/full-e24-v2b-onprem --device laptop --corpus data/search-corpus-e24-v2/corpus.jsonl
```

Die Teile 5–256 wurden on-prem nicht gerechnet. Der Lauf dient nur der Messung und dem Vergleich, nicht dem Import; importiert ist `full-e24-v2b` (E40).

## Zusammenführen (Hauptlauf, auf dem Server)

```bash
uv run python scripts/run_shards.py status runs/full-e24-v2b
uv run python scripts/run_shards.py merge runs/full-e24-v2b --job attributes
uv run python scripts/run_shards.py merge runs/full-e24-v2b --job relations
C=data/search-corpus-e24-v2/corpus.jsonl; R=runs/full-e24-v2b/attributes
uv run python scripts/postprocess_candidates.py $R/merged/candidates.jsonl $C \
  --rule role-context-v1 --rule supersedes-trigger-v1 --output $R/rules/candidates.jsonl
uv run python scripts/postprocess_candidates.py $R/rules/candidates.jsonl $C \
  --rule date-cue-v1 --output $R/final/candidates.jsonl
```

## Auswerten

```bash
uv run python scripts/summarize_extraction_run.py runs/full-e24-v2b --corpus data/search-corpus-e24-v2/corpus.jsonl --out runs/full-e24-v2b/report
uv run python scripts/summarize_extraction_run.py runs/full-e24-v2b-onprem --corpus data/search-corpus-e24-v2/corpus.jsonl --out runs/full-e24-v2b-onprem/report
```

Der Bericht enthält pro Gerät (`modal-h100`, `laptop`, `server`):

- Durchsatz (s/Fenster, Dokumente/h) und Modal-Kosten zum Listenpreis (Untergrenze; massgeblich ist die Rechnung im Dashboard),
- Vollständigkeit,
- Kandidaten pro Feld bzw. Typ und Quelle.

Zusammen ergibt das den Vergleich **on-prem (Ollama, GPU und CPU) gegen Cloud (vLLM)** für Latenz und Pflegeaufwand.

Qualität auf den Redwood-Gold-Dokumenten im Hauptlauf:

```bash
G=../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion; F=runs/full-e24-v2b/attributes/final/candidates.jsonl
uv run python scripts/score_extraction.py $F $G --split development --out runs/full-e24-v2b/score-development.json
uv run python scripts/score_extraction.py $F $G --split test --out runs/full-e24-v2b/score-test.json
```

Der Test-Split wurde im TF1-Vergleich schon mehrfach angesehen. Die Werte bestätigen nur, dass der Hauptlauf die TF1-Qualität erreicht; ein neues Testergebnis sind sie nicht.

Danach [nach JSONB importieren](extraktion-jsonb-import.md) (`final/candidates.jsonl`) und [Graph erstellen](graph-erstellung.md) (`relations/merged/relations.jsonl`).
