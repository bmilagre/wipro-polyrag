# Reproduktion: von Null zum gemessenen Stand

Stand: 08.12.2026. Diese Anleitung führt in der tatsächlichen Reihenfolge von einer leeren
Umgebung bis zur Hauptmessung (E51) und ihren Ablationen V3-T (E52) und V3-G (E53). Sie
sammelt die Schritte und verweist für Details auf die jeweiligen Dokumente, statt sie zu
wiederholen. Befehle im Repo-Stamm ausführen.

| Schritt | Ergebnis | Details |
|---|---|---|
| [1](#1-voraussetzungen)–[4](#4-modelle-tokenizer-und-wiprotoml) | Werkzeuge, Datenbankcontainer, Modelle, `wipro.toml` | [V1 starten](v1-start.md), [V3 starten](v3-start.md) |
| [5](#5-datensätze) | EnterpriseRAG-Export, Datensatz-Repo mit Redwood | [Benchmark](benchmark.md), [Erweiterung](erweiterung.md) |
| [6](#6-suchkorpus-e24-v2) | `data/search-corpus-e24-v2/corpus.jsonl` (50'281 Dokumente) | [Evaluation, E24](evaluation.md#gemeinsamer-suchkorpus-e24) |
| [7](#7-import-in-wipro_v3-und-bm25) | Dokumente, Chunks, Embeddings und BM25 in `wipro_v3` | [Erweiterung](erweiterung.md#2-importieren) |
| [8](#8-extraktion-attribute-und-relationen) | Attribut- und Relationskandidaten für alle Dokumente | [Modal](extraktion-modal.md), [Zusammenführung](extraktion-zusammenfuehrung.md) |
| [9](#9-attribute-bestätigen-projizieren-und-graph-synchronisieren) | bestätigte Attribute, Filterspalten, Graph `wipro_knowledge` | [Bestätigung](extraktion-bestaetigung.md), [Graph](graph-erstellung.md) |
| [10](#10-spätere-datenbankmigrationen-e54-e55) | Performance- und Pflegemigrationen (nach den Messungen) | [Performance](performance.md), [Pflege](pflege.md) |
| [11](#11-hauptmessung-und-ablationen) | Läufe unter `~/wipro-runs/` | [Hauptmessung](evaluation.md#hauptmessung-ablauf-02122026) |
| [12](#12-auswertung) | zusammengeführte Läufe, Bootstrap, Vergleiche | [Evaluation](evaluation.md) |

Die Messungen liefen auf dem Projektserver (Linux, 8 CPU-Kerne, keine GPU). Die Extraktion lief
auf Modal (GPU). Was davon im Repo liegt, steht unter [Was im Repo liegt](#was-im-repo-liegt).

## 1. Voraussetzungen

- Git, Docker mit Linux-Containern (unter Windows z. B. WSL2), [uv](https://docs.astral.sh/uv/)
  und Python 3.11 oder neuer.
- **Ollama 0.40.13**, die Version der Hauptmessung (E50). Mit älteren Versionen (getestet
  0.12.6) bricht `wipro preflight` mit `TokenCountMismatch` ab, weil die gemeldete Tokenzahl
  nicht zur lokalen Zählung passt ([Hintergrund](troubleshooting-token-counts.md)).
- Modelle mit den Digests der Messung:

  ```sh
  ollama pull embeddinggemma:latest   # Digest 85462619ee72…
  ollama pull gemma4:e4b              # Digest dc35e8d9c606…
  uv run wipro inspect-model          # installierte Namen und Digests anzeigen
  ```

  Ein anderer Digest von `embeddinggemma` ergibt einen anderen Experimentbestand; ein anderer
  Digest von `gemma4:e4b` lässt die Prüfung der Antwortkonfiguration
  (`scripts/check_answer_config.py --ollama`) scheitern.
- Hugging-Face-Konto mit akzeptierten Nutzungsbedingungen für `google/embeddinggemma-300m`
  (Tokenizer, siehe Schritt 4).
- Zugriff auf das private Datensatz-Repo `wipro-rag-datasets` (Schritt 5).
- Für die Messskripte unter `scripts/hauptmessung/`: Linux mit bash, Checkout unter
  `~/wipro-polyrag` (der Containername `wipro-polyrag-db-1` folgt aus dem Ordnernamen),
  EnterpriseRAG-Export unter `~/wipro-data/enterpriserag-full/`, Ausgaben unter `~/wipro-runs/`.

## 2. Repository und Python-Umgebung

```sh
git clone <URL dieses Repos> wipro-polyrag
cd wipro-polyrag
uv sync --frozen --extra benchmark --extra dev
cp wipro.example.toml wipro.toml
```

`--extra extraction` (GLiNER2, PyTorch CPU) wird nur für den GLiNER-Vergleich in TF1 benötigt,
nicht für die Hauptmessung.

## 3. Datenbank

`.env` im Repo-Stamm:

```dotenv
POSTGRES_PASSWORD=hier-ein-lokales-passwort-eintragen
```

```sh
docker compose up -d --build --wait
```

Das Image enthält PostgreSQL 18.4, pgvector 0.8.2, `pg_search` 0.26.3, AGE 1.7.0 und pg_cron 1.6.7
([Dockerfile](../docker/Dockerfile)). Bei einem leeren Volume legt
[docker/init/databases.sql](../docker/init/databases.sql) die Datenbank `wipro_v3` samt
Erweiterungen an. Bei einem vorhandenen Volume einmal von Hand ausführen:

```sh
docker compose exec -T db psql -U wipro -d wipro -X -f /docker-entrypoint-initdb.d/10-databases.sql
docker compose exec -T db psql -U wipro -d wipro_v3 -X -f /checks/database.sql   # Infrastrukturtest
```

Alle weiteren Schritte arbeiten auf `wipro_v3`:

```sh
export DATABASE_URL='postgresql://wipro:<passwort>@127.0.0.1:55432/wipro_v3'
```

## 4. Modelle, Tokenizer und `wipro.toml`

Nach [V1 starten, Abschnitt 2](v1-start.md#2-lokales-modell-und-tokenizer):

1. In `wipro.toml` `model = "embeddinggemma:latest"` und den Digest aus `wipro inspect-model`
   als `model_digest` eintragen.
2. Tokenizer herunterladen (`cl100k_base` für das Chunking lädt tiktoken selbst):

   ```sh
   uv run hf auth login
   uv run hf download google/embeddinggemma-300m --include tokenizer.json --local-dir models/embeddinggemma
   ```

3. Prüfen:

   ```sh
   uv run wipro preflight
   ```

## 5. Datensätze

### EnterpriseRAG-Bench

Vollständiger, bereinigter Export der festen Revision ([Benchmark](benchmark.md)):

```sh
uv run wipro download-benchmark \
  --revision 69916e31c68aa5963c00248fd7f0bc12d04fd235 \
  --out data/enterpriserag-full \
  --duplicate-policy keep-first --nul-policy quarantine
```

Erwartet: 511'921 Dokumente und 500 Fragen. SHA-256 von `corpus.jsonl` `0ace0e39…`, von
`questions.jsonl` `c48061f0…` (vollständig in
[manifeste/search-corpus-e24-v2.json](manifeste/search-corpus-e24-v2.json), Schlüssel
`input_sha256`). Für die Messskripte den Ordner zusätzlich unter `~/wipro-data/enterpriserag-full/`
bereitstellen.

### Datensatz-Repo `wipro-rag-datasets` (Redwood, CUAD)

Privates Repo [cyrillettlin/wipro-rag-datasets](https://github.com/cyrillettlin/wipro-rag-datasets),
neben diesem Repo auschecken. Die Hauptmessung verwendet Commit `6f4dc66f7d7fbdb4ed28f01794560fbc8ba28eee`
(Redwood 0.5.0, Split mit 100 Entwicklungs- und 196 Testfragen):

```sh
git clone https://github.com/cyrillettlin/wipro-rag-datasets ../wipro-rag-datasets
git -C ../wipro-rag-datasets checkout 6f4dc66f7d7fbdb4ed28f01794560fbc8ba28eee
```

Die 281 Redwood-Dokumente in `datasets/redwood-contracts-ext/build/corpus.jsonl` sind bei diesem
Commit byteweise gleich wie beim Bau von E24-v2 (SHA-256 `451ac736…`, Schlüssel
`redwood/corpus.jsonl` im Manifest); die Dokumente tragen weiterhin die Version 0.4.0. CUAD wird nur
für den Extraktionstest (E25) gebraucht; Download und Umwandlung beschreibt
`datasets/cuad/README.md` im Datensatz-Repo.

## 6. Suchkorpus E24-v2

50'000 EnterpriseRAG-Dokumente (794 Pflichtdokumente plus Hash-Auswahl) und 281 Redwood-Dokumente
([E24/E32](evaluation.md#gemeinsamer-suchkorpus-e24)). Liest `data/enterpriserag-full/` und
`annotations/testkatalog/`:

```sh
uv run python scripts/prepare_search_corpus.py \
  --redwood ../wipro-rag-datasets/datasets/redwood-contracts-ext/build \
  --redwood-count 281 --format wipro-e24-v2 \
  --output data/search-corpus-e24-v2
```

SHA-256 von `data/search-corpus-e24-v2/corpus.jsonl` muss
`91ee5827902f70505a745e9e01bc4c042c289cefc2ebc3bfb732b3da9bec7f2b` sein
([Manifest](manifeste/search-corpus-e24-v2.json), `output_sha256`).

## 7. Import in `wipro_v3` und BM25

```sh
uv run wipro init-db
uv run wipro ingest data/search-corpus-e24-v2/corpus.jsonl --batch-size 32
uv run wipro init-bm25
```

Auf einem Rechner ohne GPU dauerte der volle Import rund 37 Stunden. Der Messbestand wurde deshalb
anders erzeugt ([Erweiterung](erweiterung.md#2-importieren), [Baseline E24-v2](baseline-e24-v2.md)):
Die Embeddings der 50'000 EnterpriseRAG-Dokumente wurden aus der Vollkorpus-Datenbank `wipro`
(gleiche `config_id`, Ollama 0.40.7) mit `scripts/reuse_embeddings.py` übernommen, nur die übrigen
Dokumente wurden mit Ollama 0.40.13 eingebettet. So lässt sich derselbe gemischte Bestand erzeugen,
wenn `wipro` vorliegt (z. B. aus `dump.sql.gz`, siehe [Dumps](#dumps-und-restore)):

```sh
uv run wipro init-db
uv run python scripts/reuse_embeddings.py data/search-corpus-e24-v2/corpus.jsonl \
  --source-dsn postgresql://wipro:<passwort>@127.0.0.1:55432/wipro --allow-ollama-version
uv run wipro ingest data/search-corpus-e24-v2/corpus.jsonl
uv run wipro init-bm25
```

Erwartet: 50'281 Dokumente, 162'910 Chunks ([V3-Entwicklung](v3-entwicklung.md#aufbau)).
Kontrolle der Baselines: [V1, V2 und BM25 auf E24-v2](baseline-e24-v2.md) (Vorstudie mit
Redwood 0.4.0).

## 8. Extraktion (Attribute und Relationen)

Die Extraktion mit `gemma4:e4b` (E37) lief als Hauptlauf `full-e24-v2b` auf Modal (vLLM, H100,
`google/gemma-4-E4B-it` BF16) über alle 50'281 Dokumente, plus Nacharbeit für 761 Dokumente mit
fehlgeschlagenen Fenstern (E40). Die Ergebnisse liegen auf dem Projektserver unter
`runs/full-e24-v2b/` bzw. als Download in `modal-results/`, **nicht im Repo**. Für eine
Reproduktion ohne diese Dateien muss die Extraktion neu laufen; mit Ollama statt vLLM sind die
Ergebnisse ähnlich, aber nicht identisch, und dürfen nicht mit dem Modal-Lauf gemischt werden.

| Teil | Anleitung |
|---|---|
| Plan, Modell, Hauptlauf auf Modal, Ergebnisse holen | [extraktion-modal.md](extraktion-modal.md) |
| Alternative auf eigenen Geräten mit Ollama (`scripts/run_shards.py`) | [extraktion-verteilt.md](extraktion-verteilt.md) |
| Nacharbeit der fehlgeschlagenen Dokumente | [extraktion-nacharbeit.md](extraktion-nacharbeit.md) |
| Zusammenführen mit Nacharbeit, Nachverarbeitung | [extraktion-zusammenfuehrung.md](extraktion-zusammenfuehrung.md) |

Zusammenführen und Nachverarbeitung des Hauptlaufs (setzt `runs/nacharbeit-20261119/` und
`runs/nacharbeit-20261119-review/` voraus):

```sh
uv run python scripts/merge_nacharbeit.py runs/full-e24-v2b --job attributes
uv run python scripts/merge_nacharbeit.py runs/full-e24-v2b --job relations
C=data/search-corpus-e24-v2/corpus.jsonl; R=runs/full-e24-v2b/attributes
uv run python scripts/postprocess_candidates.py $R/merged/candidates.jsonl $C \
  --rule role-context-v1 --rule supersedes-trigger-v1 --output $R/rules/candidates.jsonl
uv run python scripts/postprocess_candidates.py $R/rules/candidates.jsonl $C \
  --rule date-cue-v1 --output $R/final/candidates.jsonl
```

## 9. Attribute bestätigen, projizieren und Graph synchronisieren

Auf dem Server wurde `wipro_v3` schrittweise aufgebaut (21.11. bis 01.12.2026), jeweils nach
Backup und mit Probelauf: Import von `final/` und erster `sync-graph` (E40), danach
Bestätigungsregeln und Projektion (E41, E42, Kunde, E46) und Graphregeln (E44/E48, E47, E49).
Massgeblich für die Hauptmessung ist der letzte Stand. Die folgende Abfolge führt direkt dorthin;
sie ist als Ganzes nicht neu durchgespielt worden. Deshalb nach jedem Schritt die erwarteten
Zahlen aus den verlinkten Dokumenten prüfen.

1. **Graph anlegen und indizieren.** `init-graph` legt `wipro_knowledge` an. Ohne die Indizes aus
   [database/graph-indexes.sql](../database/graph-indexes.sql) wird `sync-graph` quadratisch
   langsam ([Begründung](extraktion-zusammenfuehrung.md#laufzeit-von-sync-graph-indizes-nötig)):

   ```sh
   uv run wipro init-graph
   docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/graph-indexes.sql
   ```

2. **Attribute bestätigen und importieren.** Letzter Regelstand `confirmed-v5`
   ([Rechnungen und Vertragsfamilien](extraktion-rechnungen-vertragsfamilien.md#ausführen-nach-dem-merge-auf-dem-server)):

   ```sh
   C=data/search-corpus-e24-v2/corpus.jsonl; R=runs/full-e24-v2b/attributes
   uv run python scripts/postprocess_candidates.py $R/final/candidates.jsonl $C \
     --rule field-context-v2 --rule document-category-v1 --rule customer-bill-to-v1 --rule invoice-header-v1 \
     --output $R/confirmed-v5/candidates.jsonl
   uv run wipro import-extractions $R/confirmed-v5/candidates.jsonl --dry-run
   uv run wipro import-extractions $R/confirmed-v5/candidates.jsonl
   ```

   Auf einem Bestand, der schon andere Extraktionen enthält, ist `--replace` nötig. Die Spalte
   `document_form` ist im aktuellen Schema enthalten; [database/document-form.sql](../database/document-form.sql)
   braucht es nur für ältere Bestände.

3. **Filterspalten füllen** (E41, E42):

   ```sh
   uv run wipro project-attributes --dry-run
   uv run wipro project-attributes
   ```

4. **Relationen synchronisieren** mit den Regeln des Messstands: `version-edges-v2` (E44, ersetzt
   durch E48), `contract-family-v1` (E47) und `ticket-references-v1` (E49). Die Regeln lesen die
   bestätigten Spalten, deshalb erst nach Schritt 3. Die Planereinstellungen gelten nur für diese
   Verbindung:

   ```sh
   export PGOPTIONS='-c enable_seqscan=off -c enable_mergejoin=off -c enable_hashjoin=off'
   uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl \
     --rule version-edges-v2 --rule contract-family-v1 --rule ticket-references-v1 --dry-run
   uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl \
     --rule version-edges-v2 --rule contract-family-v1 --rule ticket-references-v1
   unset PGOPTIONS
   ```

   Ältere Anleitungen nennen `version-edges-v1`; diese Regel ist durch v2 ersetzt und in der CLI
   nicht mehr wählbar.

5. **Statistiken aktualisieren:** `ANALYZE` auf `documents`, `chunks` und die Graph-Tabellen
   (wie nach dem Import vom 21.11.2026).

Kontrolle: Die Hauptmessung schreibt Dokument-, Chunk- und Kantenzahl je Auftrag in
`environment.txt`. Beschreibung des Graphen zum Messzeitpunkt:
[Evaluation, Einordnung V3-G](evaluation.md#einordnung-gegenüber-der-literatur-und-ablation-v3-g-e53-07122026-gemessen-08122026).

## 10. Spätere Datenbankmigrationen (E54, E55)

Hauptmessung und Ablation V3-T liefen **ohne** diese Migrationen; sie wurden erst danach
übernommen. Nach [performance.md](performance.md#gleichheit-der-ergebnisse) liefern V1 und V3
danach dieselben Ergebnisse; bei V2 können Gleichstände inhaltsgleicher Chunks nach dem
Neuaufbau des BM25-Index die Reihenfolge tauschen. Für eine bitgenaue Wiederholung der Messung
deshalb erst danach anwenden. Reihenfolge, nur zwischen Läufen:

```sh
docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/performance.sql
docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/graph-indexes.sql   # wiederholbar
docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/maintenance.sql
docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/maintenance-jobs.sql
docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/vector-hnsw.sql     # optional, höchstens ein ANN-Index
```

Die Speichereinstellungen aus E54 und pg_cron stehen bereits in [compose.yaml](../compose.yaml) und
gelten ab dem Start in Schritt 3. Die Messungen liefen noch mit den früheren Einstellungen.

`database/schema.sql` (über `init-db`), `bm25.sql` (über `init-bm25`) und `relations.sql`
(über `init-graph`) werden von der CLI ausgeführt.

## 11. Hauptmessung und Ablationen

Ablauf, Phasen und Verlauf: [Hauptmessung](evaluation.md#hauptmessung-ablauf-02122026) (E51).
Eingefroren sind Code-Commit `d4659f673c04`, die Fragen aus Redwood `6f4dc66` und die
Antwortkonfiguration E50. Die Skripte erwarten das Layout aus [Schritt 1](#1-voraussetzungen)
und lesen `.env`, `wipro.toml` und `.venv` aus `~/wipro-polyrag`; der Code kommt aus einem
eingefrorenen Quellarchiv.

1. **Quellen einfrieren und Fragedateien bauen.** `einrichten.sh` erwartet den Datensatz unter
   `~/wipro-runs/src/wipro-rag-datasets-6f4dc66f7d7f/`:

   ```sh
   mkdir -p ~/wipro-runs/src/wipro-rag-datasets-6f4dc66f7d7f
   git -C ../wipro-rag-datasets archive 6f4dc66f7d7f | tar -x -C ~/wipro-runs/src/wipro-rag-datasets-6f4dc66f7d7f
   git archive --format=tar.gz -o ~/wipro-runs/src-d4659f673c04.tar.gz d4659f673c04
   bash scripts/hauptmessung/einrichten.sh d4659f673c04 ~/wipro-runs/src-d4659f673c04.tar.gz
   ```

   Das Skript prüft die Fragezahlen (Entwicklung 100, Test 196, EnterpriseRAG 500) und schreibt
   `SHA256SUMS` der Fragedateien.

2. **Phasen ausführen.** `probe` und `entwicklung` einzeln, danach die Kette im Hintergrund und,
   sobald sie läuft, den Speicherwächter (Grund: Prompt-Cache von llama-server, siehe Verlauf in
   der Evaluation). Fortschritt in `~/wipro-runs/haupt/progress.log`:

   ```sh
   bash ~/wipro-runs/haupt/haupt.sh probe
   bash ~/wipro-runs/haupt/haupt.sh entwicklung
   setsid nohup bash scripts/hauptmessung/kette.sh \
     test-antworten test-latenz-1 test-latenz-2 test-latenz-3 erag > /dev/null 2>&1 &
   setsid nohup bash scripts/hauptmessung/ram-waechter.sh > /dev/null 2>&1 &
   ```

   Ein Auftrag gilt erst mit `DONE` als erledigt; ein erneuter Start überspringt erledigte und
   rechnet abgebrochene vollständig neu. `ram-waechter.sh` beendet sich, sobald keine `kette.sh`
   mehr läuft; er erwartet eine Linux-Installation von Ollama (`/usr/local/lib/ollama/llama-server`)
   und erkennt das Modell am Gewichts-Blob von `gemma4:e4b`. `waechter.sh` startet die Kette
   automatisch nach `entwicklung`, ruft dafür aber `~/wipro-runs/haupt/kette.sh` auf, das
   `einrichten.sh` nicht kopiert; vorher `cp scripts/hauptmessung/kette.sh ~/wipro-runs/haupt/`.
   Technische Optionen wie `EVAL_EXTRA="--slm-timeout 1800"` landen in `command.txt`.

3. **Ablation V3-T (E52)**, Commit `99310c8f1dc4`, eigener Ordner, nur Retrieval. Setzt die
   abgeschlossene Phase `erag` voraus:

   ```sh
   git archive --format=tar.gz -o ~/wipro-runs/src-99310c8f1dc4.tar.gz 99310c8f1dc4
   bash scripts/hauptmessung/ablation-einrichten.sh 99310c8f1dc4 ~/wipro-runs/src-99310c8f1dc4.tar.gz v3t
   WIPRO_RUN=~/wipro-runs/ablation-v3t bash ~/wipro-runs/ablation-v3t/kette.sh v3t-entwicklung v3t-test v3t-erag
   ```

4. **Ablation V3-G (E53)**, gleich eingerichtet, mit drittem Argument `v3g`, Ordner `~/wipro-runs/ablation-v3g`,
   Phasen `v3g-entwicklung`, `v3g-test`, `v3g-erag`, `v3g-antworten-ohne` und `v3g-antworten`
   (mit `--version-context`). Das Quellarchiv muss `--fill-graph-only` kennen (ab Commit `27e7294`);
   die tatsächlich verwendete Commit-ID steht in `~/wipro-runs/ablation-v3g/COMMIT`. Die Messung
   läuft; Ergebnisse stehen noch aus.

Jede Phase prüft vorher den Digest des Antwortmodells, jeder Auftrag mit Antworten danach die
Konfigurations-ID (`scripts/check_answer_config.py`, bei `--version-context` mit `--own-config`).

## 12. Auswertung

```sh
# Teile je Variante zusammenführen, Retrieval und Testkatalog auswerten
bash ~/wipro-runs/haupt/zusammenfassen.sh entwicklung entwicklung
bash ~/wipro-runs/haupt/zusammenfassen.sh test-antworten test
bash ~/wipro-runs/haupt/zusammenfassen.sh erag erag
WIPRO_RUN=~/wipro-runs/ablation-v3t bash ~/wipro-runs/ablation-v3t/zusammenfassen.sh v3t-test test

# Gepaarter Bootstrap (E51): Redwood über Familien, EnterpriseRAG über Fragen
G=~/wipro-runs/haupt/test-antworten/gesamt
uv run python scripts/bootstrap_retrieval.py --cluster family --reference v1 \
  --run v1=$G/v1/retrieval.jsonl --run v2=$G/v2/retrieval.jsonl --run v3=$G/v3/retrieval.jsonl \
  --out ci-test.json
```

| Skript | Zweck |
|---|---|
| `scripts/bootstrap_retrieval.py` | gepaarter Bootstrap, `--cluster family` (Redwood) bzw. `question` (EnterpriseRAG); Ablationen mit `--reference v3` |
| `scripts/compare_v3_runs.py <basis> <fragen.jsonl> <varianten…>` | Tabelle je Variante inkl. grober Wortprüfung der Antworten (keine Bewertung nach E27) |
| `scripts/sensitivity_v3t.py` | Sensitivitätsanalyse V3-T ([Nachtrag](evaluation.md#nachtrag-sensitivitätsanalyse-zu-v3-t-06122026)) |
| `scripts/check_answer_config.py` | Modell-Digest und Konfigurations-ID der Antworten |
| `scripts/answer_rating.py` | Bewertungsbögen und Auswertung der Antwortbewertung ([Bewertungsablauf](evaluation.md#bewertungsablauf-werkzeug-01122026)) |

## Was im Repo liegt

| Ort | Inhalt | Im Repo |
|---|---|---|
| `results/server-runs/` | V1, V2, BM25 vom 29.10.2026 (Vollkorpus) und 11.11.2026 (E24-v2, Vorstudie) | ja |
| `results/v1-20261027-142756/` | erster V1-Lauf ([V1-Benchmark](v1-baseline.md)) | ja |
| `results/v3-dev-20261125/`, `results/v3-dev-20261127/` | V3-Entwicklungsdurchläufe ([V3-Entwicklung](v3-entwicklung.md)) | ja |
| `docs/manifeste/` | Korpus-, Extraktions- und Regelmanifeste | ja |
| `~/wipro-runs/haupt/`, `ablation-v3t/`, `ablation-v3g/` | Hauptmessung und Ablationen | nein, nur auf dem Projektserver |
| `runs/` | lokale Lauf- und Extraktionsordner, Backups | nein (`.gitignore`) |
| `modal-results/` | Download des Modal-Laufs | nein (`.gitignore`) |
| `data/`, `models/` | Datenexporte, Korpora, Tokenizer | nein (`.gitignore`) |

`retrieval.jsonl` unter `results/` enthält Textauszüge aus den Datensätzen, siehe
[NOTICE.md](../NOTICE.md).

## Dumps und Restore

`dump.sql.gz` (lokal, `.gitignore`, ca. 8.8 GB) ist ein Klartext-Dump von PostgreSQL 18.4 mit der
Erweiterung `vector` und den Tabellen `documents`, `chunks` und `v1_manifest`, also der
Vollkorpus-Bestand `wipro` aus V1 ([V1-Benchmark](v1-baseline.md)), nicht `wipro_v3`. Er dient als
Quelle für `reuse_embeddings.py` in Schritt 7. Einspielen in die leere Datenbank `wipro`:

```sh
gzip -dc dump.sql.gz | docker compose exec -T db psql -U wipro -d wipro -X -v ON_ERROR_STOP=1
```

Danach mit `wipro` als `DATABASE_URL` Dokument- und Chunkzahl sowie Korpus-Hash prüfen (erwartet
511'921 Dokumente, 1'659'617 Chunks, `0ace0e39…`).

Sicherungen von `wipro_v3` (`pg_dump -Fc`, z. B. die Backups vor E40–E49) enthalten den
AGE-Graphen. Nach `pg_restore` zeigt `ag_catalog.ag_graph.graphid` noch auf die Namespace-OID der
Quelldatenbank, und jede Cypher-Abfrage scheitert. Korrektur:
[Restore von `wipro_v3` mit AGE](v3-entwicklung.md#hinweis-restore-von-wipro_v3-mit-age).
