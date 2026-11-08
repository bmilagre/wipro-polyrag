# V2 starten: BM25 + Vektorsuche mit RRF

Stand: 08.11.2026. V2 ist die ergänzende starke Baseline. Sie verwendet denselben
Korpus, dieselben Chunks, Embeddings und Fragen wie V1. Der primäre Vergleich bleibt
V1 vs V3.

## Implementierter Umfang

- **BM25-Komponente:** ParadeDB `pg_search` 0.26.3 als PostgreSQL-18-Erweiterung im
  selben Datenbankserver; Index `chunks_bm25_idx` über `chunks.chunk_text`
  ([database/bm25.sql](../database/bm25.sql)).
- **Vektorkomponente:** unverändert die exakte V1-Cosine-Suche, nur mit 50 statt 5 Treffern.
- **Fusion:** Reciprocal Rank Fusion über `chunk_id` ([src/wipro/fusion.py](../src/wipro/fusion.py)).
- **Lexikalische Kontrolle B:** BM25-only, top-k 5, als optionale Zusatzmessung.
- Kein Reranker, keine Attribute, keine Zeitfilter, kein Graph.

## Festgelegte Parameter

| Parameter | Wert |
|---|---|
| BM25-Implementierung | `pg_search` 0.26.3 (Tantivy), Access Method `paradedb` |
| Tokenisierung | `unicode_words` (Unicode-Wortgrenzen nach UAX #29), Kleinschreibung |
| Stoppwörter / Stemming | englische Stoppwortliste, englischer Snowball-Stemmer |
| BM25 k1 / b | 1.2 / 0.75 (Standardwerte von `pg_search`, explizit gesetzt) |
| Queryform | `chunk_text ||| $frage`: ODER-Verknüpfung der analysierten Terme, keine Abfragesprache |
| BM25-Sortierung | `pdb.score` absteigend, dann `chunk_id` aufsteigend (`COLLATE "C"`) |
| Kandidaten | je 50 aus Vektor- und BM25-Liste |
| RRF | `score = Σ 1 / (60 + Rang)`, Ränge ab 1, gleiche Gewichte, fehlender Treffer = 0 |
| Finale Sortierung | RRF absteigend, dann `chunk_id` aufsteigend; final 5 Chunks |

Englische Analyse, weil EnterpriseRAG-Bench englischsprachig ist. Die Werte sind
vorab festgelegt und **nicht** auf den 500 Benchmarkfragen optimiert. Ein späteres
Tuning ist nur auf separat festgelegten Entwicklungsfragen zulässig und erzeugt eine
neue Konfigurationskennung.

## macOS, Windows und Linux

Alle Systeme verwenden dasselbe Dockerfile und dieselbe Compose-Datei. Unter
Windows muss Docker im Linux-Container-Modus laufen (z. B. mit WSL2).
Unter macOS und Windows läuft PostgreSQL damit innerhalb der Linux-Umgebung von Docker.

Der Build erkennt die Architektur des Zielcontainers über `dpkg --print-architecture`:

| Zielarchitektur | Typische Systeme | Paket |
|---|---|---|
| `arm64` | Apple Silicon, ARM-Linux-Server | `bookworm_arm64.deb` |
| `amd64` | Intel-Mac, Windows oder Linux auf Intel/AMD | `bookworm_amd64.deb` |

Für beide Pakete sind separate SHA-256-Prüfsummen aus dem offiziellen
[ParadeDB-Release 0.26.3](https://github.com/paradedb/paradedb/releases/tag/v0.26.3)
fest hinterlegt. Andere Architekturen werden mit einer Fehlermeldung abgewiesen.
Bei einem Versionswechsel müssen auch beide Prüfsummen aktualisiert werden.
Ein festes `platform: linux/amd64` ist in Compose nicht erforderlich; standardmässig
wird für die Architektur der jeweiligen Docker-Umgebung gebaut.

```sh
docker compose build db
```

Dieser Befehl baut nur das Image. Er ersetzt oder startet keinen vorhandenen
Datenbankcontainer. Für das anschliessende Aktualisieren siehe unten.
Latenzvergleiche weiterhin auf derselben Hardware und Runtime durchführen.

## Bestehende V1-Datenbank erweitern

Das neue Image basiert auf demselben `pgvector/pgvector:0.8.2-pg18` (PostgreSQL 18.4),
daher bleibt das bestehende Volume `wipro_pgdata` samt V1-Daten nutzbar. Es wird
nichts neu eingebettet; V1-Tabellen und `v1_manifest` bleiben unverändert.

```sh
docker compose up -d --build --wait   # baut docker/Dockerfile, lädt pg_search vor
uv run wipro init-bm25                # einmalig; nur bei corpus_ready = true
```

Vor `init-bm25` empfiehlt sich ein Dump. `init-bm25` läuft in einer Transaktion und
sperrt währenddessen Importe. Es legt `pg_search` und den Index an und schreibt
`v2_bm25_manifest`: Erweiterungsversion, kanonische Indexdefinition,
SHA-256 der DDL-Datei, Korpus-Hash und Bauzeit. Die Bauzeit über 1,66 Mio. Chunks
ist für den Bericht festzuhalten (Ausgabe `build_seconds`).

Erster Indexbau auf dem Vollkorpus (28.10.2026, lokaler Rechner mit RTX 3060 Laptop GPU,
Volume aus dem V1-Restore): `build_seconds` 166,7 s (ca. 2 min 47 s), BM25-`config_id`
`cd0baefacd3d0620434034debb8d1f612ac296daf9b5bb098f413d8650b15447`, Korpus-SHA-256
`0ace0e3947f08cfbe89bfb2fb0cd8088586c5dc02aec927b1c6fda5613f90588` (identisch mit V1).
Die Ollama-Versionswarnung (0.40.7 gegenüber 0.40.11) trat wie bei V1 auf.

Jede V2- oder BM25-Suche prüft danach: Korpus vollständig, Korpus-Hash wie beim
Indexbau, Index gültig, Indexdefinition und Erweiterungsversion unverändert.
Eine abweichende Ollama-Version wird wie bei V1 nur für Retrieval mit Warnung zugelassen.

## Suche und Evaluation

```sh
uv run wipro search --variant v2 "Wann findet die Wartung statt?"
uv run python scripts/run_evaluation.py data/enterpriserag-full/questions.jsonl
```

`scripts/run_evaluation.py` läuft unter Windows, macOS und Linux gleich. Standardmässig
werden `v2` und `bm25` nacheinander ausgeführt (`--variants v1 v2 bm25` wählt andere).
Pro Variante entsteht `runs/<variante>-<zeit>/` mit:

| Datei | Inhalt |
|---|---|
| `environment.txt` | Ollama-, PostgreSQL- und Erweiterungsversionen, GPU (falls vorhanden) |
| `git.txt` | Commit und ungesicherte Änderungen |
| `preflight.json` | Ausgabe von `wipro preflight` |
| `retrieval.jsonl`, `evaluation.log` | Ergebnis von `wipro evaluate` und Fehlerausgabe |
| `time.txt` | Exitcode und Gesamtdauer in Sekunden |
| `summary/` | Auswertung mit `scripts/summarize_retrieval.py` |

`DATABASE_URL` wird übernommen, falls gesetzt, sonst aus `POSTGRES_PASSWORD` in `.env`
gebildet (`127.0.0.1:55432`). `PYTHONUTF8=1` und UTF-8-Ausgabedateien setzt das Skript
selbst. Bricht `evaluate` ab, stoppt das Skript mit Verweis auf `evaluation.log`.
Einzeln von Hand bleibt möglich:

```sh
uv run wipro evaluate --variant v2 data/enterpriserag-full/questions.jsonl > runs/v2-<zeit>/retrieval.jsonl
```

Ohne `--variant` läuft weiterhin V1. Jede Ergebniszeile enthält zusätzlich:

- `variant` und `retrieval_config_id` (Hash aus BM25-Manifest und RRF-Konfiguration);
  `config_id` bleibt die Embedding-/Chunking-Konfiguration wie bei V1.
- pro Treffer `rrf_score`, `vector_rank`, `bm25_rank`, `cosine_similarity`, `bm25_score`;
  `null` heisst: nicht in dieser Kandidatenliste.
- `candidates.vector` und `candidates.bm25`: alle 50 Kandidaten mit `chunk_id`, `doc_id`, Score.
- `timings`: Queryembedding, Vektorsuche, BM25-Suche und Fusion getrennt.
  Die Komponenten laufen sequenziell auf einer Verbindung; `elapsed_seconds`
  enthält zusätzlich die Manifestprüfungen.

Bei manuellem Aufruf unter Windows (PowerShell 5.1; `run_evaluation.py` erledigt das selbst):

- `DATABASE_URL` mit `127.0.0.1` statt `localhost` setzen; `localhost` versucht zuerst
  IPv6, der Port ist aber nur an IPv4 gebunden, und die Verbindung kann hängen.
- `$env:PYTHONUTF8 = '1'` setzen. Sonst schreibt Python mit cp1252, und Chunktexte mit
  Emojis oder CJK-Zeichen brechen die Ausgabe ab.
- Ausgabe über `cmd /c "... > retrieval.jsonl 2> evaluation.log"` umleiten; das
  PowerShell-`>` schreibt UTF-16.
- Der lokale Fragebestand liegt ausserhalb von OneDrive, z. B.
  `C:\Users\cyril\wipro-data\enterpriserag-full\questions.jsonl`
  (SHA-256 `c48061f0…7070f`, gleich dem Exportmanifest).

`scripts/summarize_retrieval.py` wertet V2-Läufe unverändert aus (Recall@5, MRR@5,
Fragetypen). Für einen fairen Latenzvergleich V1 und V2 mit derselben Ollama-Version
und auf derselben Hardware messen.

## Neue Datenbank

```sh
uv run wipro init-db
uv run wipro ingest <korpus.jsonl>
uv run wipro init-bm25
```

Der Index wird erst nach dem Import gebaut. Später importierte Chunks desselben
Korpusstands nimmt `pg_search` automatisch in den Index auf.

## Grenzen

- `|||` liefert nur Chunks mit mindestens einem gemeinsamen Term. Besteht eine Frage
  nur aus Stoppwörtern, ist die BM25-Liste leer und V2 entspricht der Vektorreihenfolge.
- BM25-Scores hängen von Korpusstatistiken ab. Tote Tupel vor `VACUUM` können sie
  beeinflussen; nach einem Restore oder Import vor der Messung `VACUUM ANALYZE chunks` ausführen.
- Die technische Koexistenz mit Apache AGE 1.7.0 ist in der gemeinsamen
  [Datenbankumgebung](v3-start.md) geprüft. Die vollständige V3-Pipeline und ihr
  Verhalten auf dem Benchmarkbestand sind weiterhin zu implementieren und zu testen.
