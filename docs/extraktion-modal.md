# E24-Extraktion: lokaler PoC + Modal, Zusammenführen und Auswerten

Run-Ordner `runs/full-e24-v2` auf dem Projektserver. Er enthält 256 Teile, angelegt am 18.11.2026. Die Grundlagen zu Teilen, Fortsetzen und Sperren stehen in [Extraktion auf mehreren Geräten](extraktion-verteilt.md).

| Wer | Teile | Job | Fenster | Dauer |
|---|---|---|---|---|
| Laptop Cyrill (RTX 3060) | 1–3 | Attribute + Relationen | 1'437 | ≈ 3.8 h |
| Projektserver (8 CPU) | 4 | Attribute | 492 | ≈ 4 h (29 s/Fenster gemessen) |
| Modal (Bruno) | 5–256 | Attribute | 118'095 | siehe unten |
| Modal (Bruno) | 4–256 | Relationen | 118'587 | siehe unten |

Insgesamt hat der Bestand 120'024 Fenster (384/64 Wörter) in 50'281 Dokumenten.

Für Modal geschätzt, mit L4 ≈ RTX 3060: Attribute ≈ 100 GPU-h, Relationen ≈ 210 GPU-h. Mit 10 GPUs gleichzeitig sind das etwa **31 h**. Die Kosten liegen bei etwa **$330–380** (L4 $0.80/h plus CPU/RAM, plus Start und Modell-Laden). Längere Antworten oder ein anderes Tempo auf der L4 verschieben das. Der Pilot in Schritt 4 liefert die echten Werte.

## Für Bruno: Modal ausführen

Alles läuft **auf dem Projektserver**, in der herdr-Sitzung `wipro`. Dort liegen Korpus und Run-Ordner schon, nichts muss kopiert werden. Wird das Terminal getrennt, laufen die Prozesse weiter.

### 1. Code und Modal-CLI

```bash
cd ~/wipro-polyrag
git fetch origin && git switch feat/slm-parallel-sharding && git pull --ff-only
uv sync --frozen
uv tool install modal          # einmalig; danach: modal --version
modal setup                    # einmalig: Browser-Login, Token wird gespeichert
```

Den Commit nicht wechseln, während Modal läuft. Alle Teile müssen mit demselben Extraktionscode laufen, das wird pro Teil geprüft.

Im Modal-Dashboard ein Ausgabenlimit setzen, z.B. $500. Für Hochschulen gibt es Credits (modal.com/academics).

### 2. Eingaben ins Volume laden

Nur Korpus, Plan und Labels hochladen, **nicht** den ganzen Run-Ordner. Teil 4 rechnet der Server gerade selbst.

```bash
modal volume create wipro-e24
modal volume put wipro-e24 data/search-corpus-e24-v2/corpus.jsonl /data/corpus.jsonl
modal volume put wipro-e24 runs/full-e24-v2/plan.json /runs/full-e24-v2/plan.json
modal volume put wipro-e24 runs/full-e24-v2/document-type-labels.txt /runs/full-e24-v2/document-type-labels.txt
```

### 3. Modell vorbereiten (einmalig, ohne GPU)

```bash
modal run scripts/modal_extract.py::prepare
```

Das lädt `gemma4:e4b` ins Volume und prüft den Digest gegen den lokalen (`dc35e8d9c606…`). Ollama auf Modal ist auf 0.40.16 festgelegt, wie auf dem Laptop. Erwartete Ausgabe: `ready: gemma4:e4b dc35e8d9c606, corpus and plan present`.

### 4. Pilot (2 Teile, ≈ 1 h, ≈ $1)

```bash
modal run scripts/modal_extract.py::main --job attributes --shards 5-6
modal run scripts/modal_extract.py::main --job relations --shards 5-6
modal run scripts/modal_extract.py::status
```

`status` zeigt die erledigten Dokumente. Für das Tempo die Segmente von Teil 5 ansehen:

```bash
modal volume get wipro-e24 /runs/full-e24-v2/attributes/shard-05-of-256 modal-pilot/
cat modal-pilot/shard-05-of-256/candidates.segments.jsonl
```

`seconds` geteilt durch die Dokumentzahl ergibt die Sekunden pro Dokument. Weicht das stark von ≈ 7 s (Attribute) bzw. ≈ 15 s (Relationen) ab, vor dem grossen Lauf melden.

Optional: Ein weiterer Teil mit `--workers 4` zeigt, ob parallele Anfragen auf der L4 (24 GB) schneller sind. Die Worker-Zahl wird pro Sitzung festgehalten, ein Wechsel ist erlaubt.

### 5. Rest starten

```bash
modal run --detach scripts/modal_extract.py::main --job attributes --shards 7-256
modal run --detach scripts/modal_extract.py::main --job relations --shards 4,7-256
```

- `--detach`: Der Lauf geht auch weiter, wenn das Terminal getrennt wird.
- Höchstens 10 GPUs gleichzeitig (Starter-Plan). Mit dem Team-Plan geht mehr, z.B. `WIPRO_MODAL_MAX_CONTAINERS=30 modal run …`.
- Jeder Teil schreibt alle 5 Minuten ins Volume. Bricht Modal einen Container ab, wiederholt Modal den Teil bis zu dreimal und setzt fort.
- Fortschritt: `modal run scripts/modal_extract.py::status` und das Modal-Dashboard (App `wipro-e24-extraction`).
- Den gleichen Befehl später nochmals starten: Fertige Teile werden übersprungen, unfertige fortgesetzt.
- **Relationen:** Manche Antworten laufen ins Tokenlimit (siehe [Laufzeit](extraktion-verteilt.md#laufzeit)). Jeder Teil versucht unvollständige Dokumente bis zu drei Mal neu. Teile, die danach noch unvollständig sind, erscheinen als `NOT FINISHED`. Sie mit `--shards <liste>` nochmals starten, oder Cyrill melden.

### 6. Ergebnisse zurückholen (auf dem Server)

```bash
cd ~/wipro-polyrag
modal volume get wipro-e24 /runs/full-e24-v2 modal-results/
ls modal-results/full-e24-v2/attributes | head        # shard-05-of-256 ... erwartet
rsync -a --ignore-existing modal-results/full-e24-v2/attributes/ runs/full-e24-v2/attributes/
rsync -a --ignore-existing modal-results/full-e24-v2/relations/ runs/full-e24-v2/relations/
```

Je nach Version legt `modal volume get` den Ordner etwas anders ab. Vor dem `rsync` mit `ls` prüfen, wo die `shard-*`-Ordner liegen. `--ignore-existing` überschreibt keine lokalen Teile, also weder Teil 4 noch die Teile vom Laptop.

Danach das Volume behalten, bis die Auswertung fertig ist. Speicher kostet $0.09 pro GiB und Monat, das erste TiB ist gratis.

## Für Cyrill: Laptop-Teile

Auf dem Laptop rechnen, wie in [Extraktion auf mehreren Geräten](extraktion-verteilt.md) beschrieben:

```powershell
$env:WIPRO_HOST = "laptop"; uv run python scripts/run_shards.py run runs/full-e24-v2 --device laptop --corpus data/search-corpus-e24-v2/corpus.jsonl
```

Danach die sechs Ordner `attributes/shard-0{1,2,3}-of-256` und `relations/shard-0{1,2,3}-of-256` auf den Server in `runs/full-e24-v2/` kopieren, zum Beispiel so:

```powershell
scp -r runs/full-e24-v2/attributes/shard-01-of-256 runs/full-e24-v2/attributes/shard-02-of-256 runs/full-e24-v2/attributes/shard-03-of-256 wipro:wipro-polyrag/runs/full-e24-v2/attributes/
scp -r runs/full-e24-v2/relations/shard-01-of-256 runs/full-e24-v2/relations/shard-02-of-256 runs/full-e24-v2/relations/shard-03-of-256 wipro:wipro-polyrag/runs/full-e24-v2/relations/
```

## Zusammenführen (auf dem Server, wenn alle 256 Teile da sind)

```bash
uv run python scripts/run_shards.py status runs/full-e24-v2          # alle Teile "fertig"?
uv run python scripts/run_shards.py merge runs/full-e24-v2 --job attributes
uv run python scripts/run_shards.py merge runs/full-e24-v2 --job relations
```

Nachbearbeitung der Attribute wie im Hauptvergleich (E37):

```bash
C=data/search-corpus-e24-v2/corpus.jsonl; R=runs/full-e24-v2/attributes
uv run python scripts/postprocess_candidates.py $R/merged/candidates.jsonl $C \
  --rule role-context-v1 --rule supersedes-trigger-v1 --output $R/rules/candidates.jsonl
uv run python scripts/postprocess_candidates.py $R/rules/candidates.jsonl $C \
  --rule date-cue-v1 --output $R/final/candidates.jsonl
```

## Auswerten

### Laufzeit, Kosten, Vollständigkeit, Inhalt

```bash
uv run python scripts/summarize_extraction_run.py runs/full-e24-v2 \
  --corpus data/search-corpus-e24-v2/corpus.jsonl --out runs/full-e24-v2/report
```

Das schreibt `runs/full-e24-v2/report.md` und `report.json`. Es funktioniert auch zwischendurch mit den Teilen, die schon vorliegen. Pro Job (Attribute, Relationen) enthält der Bericht:

- **Gerät:** `laptop`, `server`, `modal-l4`: Teile, Dokumente, Fenster, Stunden, **s/Fenster**, **Dokumente/h**, Worker, Modal-Kosten (Rechenzeit × Listenpreis). Das ist die Grundlage für **Latenz und Pflegeaufwand**: Erstaufbereitung on-prem (GPU und CPU) gegenüber Cloud, und Zeit pro neues Dokument.
- **Vollständigkeit:** fertige, teilweise und offene Teile, unvollständige Relationsdokumente.
- **Inhalt:** Kandidaten pro Feld bzw. Beziehungstyp und Status, Dokumente mit mindestens einem Wert, Aufteilung nach Quelle (slack, gmail, google_drive, … und redwood).

Die Modal-Kosten im Bericht sind eine Untergrenze: Container-Start und Modell-Laden zählen nicht dazu. Massgeblich ist die Rechnung im Modal-Dashboard. Diesen Betrag zusätzlich festhalten.

### Qualität auf den Redwood-Gold-Dokumenten

Die 281 Redwood-Dokumente sind über alle Teile verteilt. Ihre Werte lassen sich wie im TF1-Vergleich bewerten. Das 13-Felder-Profil wird erkannt, Felder ohne Gold erscheinen als „nicht bewertet“.

```bash
G=../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion
F=runs/full-e24-v2/attributes/final/candidates.jsonl
uv run python scripts/score_extraction.py $F $G --split development --out runs/full-e24-v2/score-development.json
uv run python scripts/score_extraction.py $F $G --split test --out runs/full-e24-v2/score-test.json
```

Lesart: Der Test-Split wurde schon im TF1-Vergleich mehrfach angesehen. Die Werte bestätigen nur, dass der grosse Lauf mit gleicher Konfiguration (Modell, Fenster, Regeln) die TF1-Qualität erreicht: Makro-F1 Stufe A ≈ 0.82 für die 9 Kernfelder. Ein neues Testergebnis sind sie nicht. Grössere Abweichungen deuten auf ein Problem in der Laufkonfiguration hin.

Für EnterpriseRAG-Dokumente gibt es kein Attribut-Gold. Dort zeigen Inhalt und Status im Bericht, was extrahiert wurde. Die Wirkung misst erst der Retrieval-Vergleich V1/V3.

### Importieren

Danach [nach JSONB importieren](extraktion-jsonb-import.md) (`final/candidates.jsonl`) und [Graph erstellen](graph-erstellung.md) (`relations/merged/relations.jsonl`).
