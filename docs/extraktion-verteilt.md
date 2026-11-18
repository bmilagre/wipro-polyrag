# SLM-Extraktion des E24-Bestands auf mehreren Geräten

Diese Anleitung beschreibt den grossen Lauf: Attribute (13 Felder, `slm-v3-v1`) und Relationen mit `gemma4:e4b` für den gemeinsamen Suchbestand **E24 v2** (50'000 EnterpriseRAG- + 281 Redwood-Dokumente, ≈120'000 Fenster). Gemäss E37 wird alles mit dem SLM extrahiert. Der Lauf ist auf **vier lokale Geräte** verteilt (on-prem).

Die Methode bleibt dieselbe wie im TF1-Vergleich: Prompt, Fenster 384/64 Wörter, Belegprüfung und Feldregeln sind unverändert. Neu sind nur Aufteilung, Fortsetzen und Zusammenführen.

## Grundprinzipien

- **Jederzeit unterbrechbar.** Ctrl+C, Absturz, Stromausfall, Neustart: denselben Befehl nochmals ausführen. Fertige Dokumente bleiben erhalten. Eine halb geschriebene letzte Zeile wird verworfen und neu gerechnet, ebenso ein Dokument ohne Rohantwort.
- **Jeder Teil auf jedem Gerät.** Der Bestand ist fest in 24 Teile (Shards) aufgeteilt, über den SHA-256-Hash der `doc_id`. Die Zuteilung zu Geräten in `plan.json` ist nur ein Vorschlag. Jeder Teil kann auf jedem Gerät laufen, auch halb fertig weitergeführt.
- **Schutz vor Vermischung.** Pro Teil hält `.run.json` die Konfiguration fest: Korpus-Hash, Modell-Digest, Optionen, Prompt-/Code-Hash, Labels und Auswahl. Ein Fortsetzen mit anderer Konfiguration wird abgelehnt, egal auf welchem Gerät. `.lock.json` verhindert, dass zwei Geräte gleichzeitig am selben Teil arbeiten.
- **Nachvollziehbar.** Jede Sitzung, auch eine abgebrochene, wird in `.segments.jsonl` festgehalten: Gerät, Start/Ende, Dauer, Dokumente, Status. Das Manifest eines Teils entsteht erst, wenn alle seine Dokumente vorliegen. Es enthält die Summe aller Sitzungen und alle beteiligten Geräte. Diese Werte sind die Grundlage für die Laufzeit- und Pflegeaufwand-Auswertung.

## 1. Vorbereitung (einmal)

Auf **allen** Geräten gleich:

1. **Repo:** derselbe Commit. Zuerst `git pull`, dann `uv sync --frozen`.
2. **Ollama:** dieselbe Version, wenn möglich, und das Modell mit **gleichem Digest**:

   ```sh
   ollama pull gemma4:e4b
   uv run wipro inspect-model    # Digest vergleichen
   ```

3. **Korpus** E24 v2 auf einem Gerät erzeugen und auf die anderen kopieren (Ablauf siehe [Erweiterung](erweiterung.md)):

   ```sh
   uv run python scripts/prepare_search_corpus.py \
     --redwood ../wipro-rag-datasets/datasets/redwood-contracts-ext/build \
     --redwood-count 281 --format wipro-e24-v2 --output data/search-corpus-e24-v2
   ```

   Der Hash von `corpus.jsonl` muss mit [manifeste/search-corpus-e24-v2.json](manifeste/search-corpus-e24-v2.json) übereinstimmen.

4. **Dokumenttyp-Labels einfrieren.** Das ist dieselbe Liste wie im TF1-Lauf: alle Labels aus dem Redwood-Gold.

   ```sh
   uv run python -c "import json,pathlib; g=pathlib.Path('../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion'); print('\n'.join(sorted({v['raw_value'] for p in g.glob('*.json') for v in json.loads(p.read_text(encoding='utf-8'))['fields']['document_type']['values']})))" > runs/document-type-labels.txt
   ```

## 2. Plan anlegen (einmal, auf einem Gerät)

Aufteilung nach gemessener bzw. geschätzter Leistung (siehe [Laufzeitschätzung](#laufzeit)):

```sh
uv run python scripts/run_shards.py init runs/full-e24-v2 \
  --corpus data/search-corpus-e24-v2/corpus.jsonl --labels runs/document-type-labels.txt \
  --shards 24 \
  --device gpu-5060ti=1-14 --device laptop-3060=15-22 --device cpu16=23 --device cpu8=24
```

Das legt `runs/full-e24-v2/plan.json` und eine Kopie der Labels an. Den Ordner `runs/full-e24-v2` auf alle Geräte kopieren. Der Plan wird danach **nicht mehr geändert**. Ändern lässt sich nur, welches Gerät welche Teile rechnet.

## 3. Rechnen (auf jedem Gerät)

```sh
uv run python scripts/run_shards.py run runs/full-e24-v2 --device laptop-3060
```

- Zuerst kommen alle Attribut-Teile des Geräts (Priorität 1), danach die Relations-Teile. Fertige Teile werden übersprungen.
- **Unterbrechen:** Ctrl+C. Der Runner wartet, bis die laufende Anfrage abgeschlossen ist, und hält die Sitzung fest. **Fortsetzen:** genau derselbe Befehl.
- Liegt der Korpus auf einem Gerät an einem anderen Ort: `--corpus <pfad>`. Der Hash wird trotzdem geprüft.
- Hängt eine Anfrage länger als `--timeout` (Standard 900 s) oder bricht sie ab, setzt der Runner den Teil nach `--retry-wait` (30 s) automatisch fort, bis zu `--retries` (3) Mal. Auf dem Projektserver hingen zweimal einzelne CPU-Anfragen über eine Stunde. Ist Ollama gar nicht erreichbar, stoppt der Runner nach den Neuversuchen mit einem Hinweis. Dann Ollama starten (`curl http://localhost:11434/api/version` prüfen) und denselben Befehl ausführen.
- Bei Relationen werden unvollständige Dokumente (z.B. abgeschnittene Antwort) beim nächsten Start automatisch neu versucht.
- Parallele Anfragen (`--workers K`, Ollama mit `OLLAMA_NUM_PARALLEL` ≥ K) bringen nur auf GPUs mit genug freiem VRAM etwas. Auf der RTX 3060 Laptop (6 GB) waren sie langsamer, dort `--workers 1` verwenden. Auf der 5060 Ti vorher 1, 2 und 4 kurz vergleichen.
- Gerätename: Standard ist der Rechnername. Mit der Umgebungsvariable `WIPRO_HOST` lässt er sich setzen, z.B. `$env:WIPRO_HOST = "laptop-3060"`.

### Fortschritt

```sh
uv run python scripts/run_shards.py status runs/full-e24-v2
```

Zeigt pro Job und Teil: erledigt/total, Zustand (`fertig`, `unterbrochen`, `läuft/gesperrt: <gerät>`, `offen`), geplantes und tatsächlich arbeitendes Gerät sowie den Durchsatz. Jedes Gerät sieht nur seine lokalen Ordner.

## 4. Teile auf ein anderes Gerät verschieben

Jeder Teil liegt in einem eigenen Ordner, z.B. `runs/full-e24-v2/attributes/shard-07-of-24/`.

| Situation | Vorgehen |
|---|---|
| Teil noch nicht begonnen | Auf dem anderen Gerät einfach `run … --shards 7`. |
| Teil halb fertig, Ordner kopierbar | Ordner (alle Dateien) auf das andere Gerät kopieren, dort `run runs/full-e24-v2 --shards 7 --takeover`. |
| Teil halb fertig, Gerät nicht mehr verfügbar | Auf dem anderen Gerät `run … --shards 7`, der Teil startet dort neu. Den alten Ordner **nicht** mehr verwenden. |
| Mehrere Teile | `--shards 7,9-11` |

- `--takeover` braucht es nur, wenn der kopierte Ordner noch die Sperre eines anderen Geräts enthält. Ohne die Option bricht der Runner ab und nennt das sperrende Gerät. So wird ein Teil nicht versehentlich doppelt bearbeitet.
- Auf demselben Gerät wird eine Sperre nach einem Absturz automatisch übernommen. Ein noch laufender Prozess blockiert dagegen.
- Wichtig: **Pro Teil darf nur ein Ordner weiterleben.** Nach dem Verschieben das Original nicht mehr starten. Den alten Ordner am besten umbenennen, z.B. `shard-07-of-24.verschoben`.
- Das Fortsetzen prüft, ob Korpus, Modell-Digest, Optionen, Prompt und Code gleich sind. Fehlt auf dem neuen Gerät z.B. das richtige Modell, wird das Fortsetzen abgelehnt und nichts vermischt.

## 5. Zusammenführen und weiterverarbeiten (auf einem Gerät)

Alle fertigen Teil-Ordner in denselben Run-Ordner kopieren, z.B. mit einem gemeinsamen Netzlaufwerk oder per USB. Danach:

```sh
uv run python scripts/run_shards.py merge runs/full-e24-v2 --job attributes
uv run python scripts/run_shards.py merge runs/full-e24-v2 --job relations
```

Das Zusammenführen bricht ab, wenn:

- ein Teil fehlt oder unfertig ist,
- ein Dokument doppelt oder im falschen Teil liegt,
- sich die Teile in Modell, Optionen, Prompt, Code, Labels oder Korpus unterscheiden.

Ergebnis:

- `runs/full-e24-v2/attributes/merged/candidates.jsonl`
- `runs/full-e24-v2/relations/merged/relations.jsonl`

Je mit Manifest, das unter `merged_from` jeden Teil mit Hashes, Geräten und Laufzeit aufführt.

Nachbearbeitung der Attribute mit denselben Regeln wie im Hauptvergleich (E37): erst Rolle und Ersetzung, dann `date-cue-v1`.

```sh
uv run python scripts/postprocess_candidates.py runs/full-e24-v2/attributes/merged/candidates.jsonl \
  data/search-corpus-e24-v2/corpus.jsonl --rule role-context-v1 --rule supersedes-trigger-v1 \
  --output runs/full-e24-v2/attributes/rules/candidates.jsonl
uv run python scripts/postprocess_candidates.py runs/full-e24-v2/attributes/rules/candidates.jsonl \
  data/search-corpus-e24-v2/corpus.jsonl --rule date-cue-v1 \
  --output runs/full-e24-v2/attributes/final/candidates.jsonl
```

Danach [nach JSONB importieren](extraktion-jsonb-import.md) (`import-extractions` mit `final/candidates.jsonl`) und [Graph erstellen](graph-erstellung.md) (`sync-graph` mit `relations/merged/relations.jsonl`).

## Laufzeit

Gemessen am 18.11.2026 auf RTX 3060 Laptop (6 GB), `gemma4:e4b`, Ollama 0.40.16, kurze Redwood-Dokumente, 1 Worker:

- Attribute: 3.1 s pro Fenster
- Relationen mit `relation-output-v2` (Commit `290f791`): 6.4 s pro Fenster. Mit dem früheren Prompt waren es 4.4 s. Auf denselben 8 Dokumenten entstehen 43 statt 13 Kandidaten, vor allem `MENTIONS`.
- Nur CPU (Ryzen 7 5800H, 16 Threads), Attribute: 14.9 s pro Fenster
- Projektserver (8 CPU, ohne GPU), Attribute, echte EnterpriseRAG-Fenster aus Teil 4/256: 29.2 s pro Fenster

Der Lauf mit 256 Teilen (lokaler PoC und Modal), das Zusammenführen und die Auswertung sind in [E24-Extraktion mit Modal](extraktion-modal.md) beschrieben.

Schätzung für die vier Geräte, mit der 5060 Ti als 1.3- bis 2.5-fache 3060 (nicht gemessen):

| Umfang | Dauer |
|---|---|
| Attribute | ≈ 35 h |
| Relationen | ≈ 73 h |
| Attribute + Relationen | ≈ 108 h ≈ 4.5 Tage (83–121 h) |

**Relationen (behoben mit E39):** Mit `relation-output-v2` liefen Antworten ins Limit von 2048 Tokens, auf EnterpriseRAG 16 von 50 Dokumenten. `relation-output-v3` begrenzt jede Antwort im Antwortschema und verwendet 4096 Tokens; im Test waren 50 von 50 Dokumenten vollständig (siehe [Prompt-Tests](#prompt-tests-18112026)).

Echte EnterpriseRAG-Fenster sind länger als die gemessenen Redwood-Texte. Realistisch ist deshalb das 1- bis 1.5-Fache.

Die tatsächlichen Werte stehen nach dem Lauf in den Manifesten (`seconds_total`, `segments`, `hosts`). Sie gehören in die Auswertung von Latenz und Pflegeaufwand.

## Prompt-Tests (18.11.2026)

Laptop (RTX 3060, Ollama `gemma4:e4b`), Profil `slm-v3-v1`. Vier Stichproben: Redwood-Development (99 Dokumente, Gold), 40 vorher leere EnterpriseRAG-Dokumente ([Durchsicht](manifeste/review-empty-40-e24.md)), 40 EnterpriseRAG-Dokumente mit Kandidaten, 50 EnterpriseRAG-Dokumente für Relationen. Skripte und Ausgaben lokal unter `runs/prompt-tests/`.

| Messung | Alter Prompt (`c49ba35`) | Bruno `658eee6` | Endfassung (E39) |
|---|---|---|---|
| Redwood-Dev, Stufe A, Makro-F1 9 Kernfelder | – | 0.796 | **0.824** |
| Leere Dokumente mit Kandidaten danach | 0/40 | 18/40 | **40/40** |
| Davon übersehene Namen gefunden | – | 2/11 | **10/11** |
| Kandidaten auf 40 Dokumenten (abgelehnt) | 316 | 373 (33) | 577 (38) |
| Attribut-Antworten am Limit | 72 von 1'437 Fenstern | 0 | 0 |
| Relationen: vollständige Dokumente | – | 34/50 | **50/50** |
| Relationen: Fenster am Limit/ungültig | – | 24 | **0** |
| Relationen: s/Fenster | – | 7.0 | 5.2 |

Lesart:

- Die Endfassung verbessert die Redwood-Qualität und holt die übersehenen Namen in Chats und Tickets zurück. Die zusätzlichen Kandidaten sind teils schwach: allgemeine Verweise wie „the sheet“ oder allgemeine Produkte wie „re-ranker“. Das gehört in eine spätere Regel, nicht in den Prompt.
- Der Dokumenttyp fehlt bei Chats weiterhin oft (15/40). Das deckt eine geplante Strukturregel ab (Kopfzeilen `From:`/`To:`/`Subject:`, Chatzeilen), ebenso `role-context-v2` (Rollen nicht aus Signaturen oder Kopfzeilen). Beide laufen nach dem Merge, ohne neuen Modelllauf.
- Relationen: Abgeschnitten wurde nicht wegen Schleifen. Jede Relation braucht mit Beleg etwa 120 Tokens, und Teilnehmerlisten erzeugten viele Personen. Die Obergrenzen im Antwortschema machen jede Antwort endlich.

## Reproduzierbarkeit

`temperature 0` und `seed 0` gelten unverändert. Bei `OLLAMA_NUM_PARALLEL > 1` und auf verschiedenen GPUs sind einzelne Antworten nicht garantiert bitgleich mit einem Lauf mit einem Worker. Die Konfiguration pro Teil (Geräte, Worker, Ollama-Version) ist im Manifest festgehalten.

## Einzelne Skripte ohne Runner

Der Runner ruft nur die beiden Extraktoren auf. Für Tests lassen sie sich direkt mit denselben Optionen starten:

```sh
uv run python scripts/extract_documents_slm.py <corpus> --model gemma4:e4b --no-think \
  --labels-pack slm-v3-v1 --all-documents --labels <labels> --shard 7/24 --output <ordner>/candidates.jsonl
uv run wipro extract-relations <corpus> --model gemma4:e4b --no-think --shard 7/24 --resume \
  --output <ordner>/relations.jsonl
```

Beide setzen nach einem Abbruch fort. Bei den Relationen braucht es dafür `--resume`. `--takeover` übernimmt einen Ordner von einem anderen Gerät. `scripts/merge_shards.py` führt Teile auch ohne Plan zusammen.
