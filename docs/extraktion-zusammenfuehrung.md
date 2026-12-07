# E24-Extraktion: Modal-Lauf plus Nacharbeit zusammenführen

Stand: 21.11.2026. Entscheidung [E40](entscheidungen.md). Ausgangslage und Übergabepaket: [Nacharbeit](extraktion-nacharbeit.md), Hauptlauf: [Modal](extraktion-modal.md).

## Ausgangslage

Der Modal-Lauf `full-e24-v2b` (vLLM 0.33.0, `google/gemma-4-E4B-it` BF16, Revision `4ecc2ba6…`) hat alle 50'281 Dokumente verarbeitet. Bei 761 Dokumenten sind Fenster fehlgeschlagen:

| Job | Dokumente | Fenster | Zustand im Modal-Lauf |
|---|---:|---:|---|
| Attribute | 489 | 489 | Zeile vorhanden, Funde des fehlgeschlagenen Fensters fehlen (bei einem einzigen Fenster: keine Kandidaten) |
| Beziehungen | 277 | 281 | Zeile `complete: false`; 167 von 256 Shards dadurch unvollständig |

Fünf Dokumente sind in beiden Gruppen. Ohne Nacharbeit sind die Beziehungen nicht importierbar (`sync-graph` lehnt unvollständige Läufe ab), und 489 Dokumente hätten keine oder zu wenige Attribute.

## Entscheidung

Importiert wird der Modal-Lauf **plus** die Nacharbeit. Für die 761 betroffenen Dokumente ersetzt der geprüfte Nacharbeitsdatensatz die Modal-Zeile. Damit stammen bei rund 1.5 % der Dokumente die zuvor fehlgeschlagenen Fenster aus einer anderen Laufzeit (Ollama, quantisiert). Alle übrigen Fenster und Dokumente sind unveränderte Modal-Ergebnisse. Die Regel „Modal und Ollama nie mischen“ ([Modal](extraktion-modal.md)) gilt weiterhin für den Vergleichslauf `full-e24-v2b-onprem`; diese Ausnahme ist bewusst, auf die Nacharbeit beschränkt und pro Dokument nachvollziehbar.

Alternative „nur Modal“: rein vLLM/BF16, aber 489 Dokumente ohne vollständige Attribute und kein Beziehungsimport ohne Codeänderung. Verworfen.

## Nacharbeitslauf (20.11.2026)

| Punkt | Wert |
|---|---|
| Gerät | Laptop RTX 3060 (6 GB) |
| Laufzeit | Ollama 0.40.16, `gemma4:e4b` Q4_K_M, Digest `dc35e8d9c6061baa6f0fa870975ab6932e2542b579b13ea0f199fa4bb7300c9c` (identisch mit dem Registry-Tag `gemma4:e4b` und den On-Prem-Shards) |
| Code | `scripts/nacharbeit_review.py`, Profil `nacharbeit-v1` |
| Änderungen gegenüber Modal | Attribute: `maxLength` für kopierte Texte im JSON-Schema (`document_type` 200, sonst 300 Zeichen), Antwortgrenze 2048 statt 1024. Beziehungen: Prompt, Schema und Grenze 4096 unverändert |
| Eingaben | Originaltexte und Fensterpositionen aus dem Paket, unverändert |
| Ergebnis | 766 von 766 Aufgaben `resolved`, 0 `blocked`; 54 Beziehungsfenster offline neu geparst (`reparse`), 716 Fenster neu gerechnet |
| Dauer | ca. 1.5 h; alle Antworten mit `done_reason: stop` (Attribute ca. 150–250, Beziehungen ca. 1500–2200 Tokens) |

BF16 über Ollama (`gemma4:e4b-it-bf16`, 16 GB) wurde nicht verwendet: passt nicht in 6 GB VRAM. Die Ergebnisse haben den Status `resolved_not_reviewed`: technisch geprüft (Schema, Quellenbindung, Regeln), fachlich nicht freigegeben.

Stichprobe (24 Werte von Hand gegen den Quelltext): alle Belegspannen exakt, Werte plausibel. Schwachpunkt ist `document_type`: korrekte Labels werden verworfen, weil das Label nicht im Text steht, und angenommene Werte sind oft kopierte Textausschnitte. Das Muster besteht bereits im Modal- und On-Prem-Lauf und ist keine Folge der Nacharbeit.

## Zusammenführen

`run_shards.py merge` lehnt diesen Lauf aus zwei dokumentierten Gründen ab: Die Labels-Pack-Prüfsumme unterscheidet sich zwischen Shard 1–206 (CRLF, `a90f2f…`) und 207–256 (LF, `16b50a…`), und 167 Beziehungs-Shards sind unvollständig. Dafür gibt es `scripts/merge_nacharbeit.py`:

```bash
uv run python scripts/merge_nacharbeit.py runs/full-e24-v2b --job attributes
uv run python scripts/merge_nacharbeit.py runs/full-e24-v2b --job relations
```

Voraussetzungen: `runs/full-e24-v2b/` (Originaldownload, gegen `FINAL-DOWNLOAD-MANIFEST.json` geprüft), `runs/nacharbeit-20261119/` (Paket) und `runs/nacharbeit-20261119-review/` (Journal, Konfiguration, `ergebnisse/`).

Das Skript prüft und bricht sonst ab:

- jede Shard-Ausgabe gegen ihr Manifest; gleiche Konfiguration aller Shards;
- Labels-Pack: nur die CRLF- und LF-Form der Pack-Datei dieses Checkouts; das Manifest nennt dann beide Varianten (`labels_pack_sha256_variants`) statt einer Prüfsumme;
- jede Ersetzung gegen die Paketaufgabe (Dokument, Text-Hash, Shard), gegen den Digest der ursprünglichen Modal-Zeile und gegen das Journal (Aufgabe `resolved` mit genau diesen Versuchen);
- jede Aufgabe hat eine Ersetzung, jede Ersetzung eine Aufgabe; danach sind alle Beziehungsdokumente vollständig.

Ausgabe je Job unter `runs/full-e24-v2b/<job>/merged/`:

| Datei | Inhalt |
|---|---|
| `candidates.jsonl` / `relations.jsonl` | 50'281 Zeilen; 489 bzw. 277 aus der Nacharbeit (mit Feld `nacharbeit`), sonst Modal unverändert |
| `*.manifest.json` | Konfiguration des Modal-Laufs, `nacharbeit` (Anzahl, Ollama-Modell mit Digest, Profil, Prüfsummen von Review-Konfiguration, Paket und Ersetzungsliste), `nul_repairs`, Verweis auf `shards.json` |
| `nacharbeit-ersetzungen.json` | pro Dokument: Fall, Shard, Versuche, Modell je Versuch, Digest der Modal-Zeile und der Ersetzung |
| `shards.json` | die 256 Shard-Ausgaben mit Manifest- und Ausgabeprüfsummen |

Die Shardliste steht in `shards.json` (per Prüfsumme im Manifest gebunden), weil beide Importe das Manifest in jedes Dokument kopieren: Mit der Liste wären es rund 75 KB pro Dokument (≈ 3.8 GB), so 5.6 KB (Attribute) bzw. 3.4 KB (Beziehungen).

### NUL-Zeichen

PostgreSQL-JSONB kann kein NUL speichern. Im Korpus gibt es keins; das Modell hat aber in einem Modal-Dokument (`dsid_3b4aba67cea243faaeb0be8ae6a1ab24`, Shard 2) den wörtlichen Text `\u0000` aus einem Chat als echtes NUL ausgegeben. Der Kandidat (`document_type`) ist bereits `rejected`. Ohne Reparatur scheitert der gesamte Attributimport (eine Transaktion). Das Skript ersetzt NUL **nur** in bereits verworfenen Kandidaten durch U+FFFD und listet jede Ersetzung mit dem Digest des Originalkandidaten unter `nul_repairs`; jedes andere NUL bricht ab. Der wörtliche Text `\u0000` als Ersatz scheidet aus, weil die NUL-Prüfung des Imports auch ihn ablehnt.

### Identische Kandidaten-Duplikate (nur Attribute)

`import-extractions` lehnt Kandidaten mit gleicher Import-Identität (Dokument, Feld, Wert, Label, Subjekt, Scope, Belegtext und -spanne) ab. Im Modal-Lauf haben 8'065 Dokumente solche Duplikate, insgesamt 10'007 überzählige Kopien: `document_type` 9'852, `customer_name` 73, `product_name` 38, `organization_name` 32, `supplier_name` 12. Ursache: Bei mehreren Fenstern liefert jedes Fenster dasselbe verworfene Label ohne Belegspanne (bzw. denselben Wert an derselben Stelle im Überlappungsbereich). Das Muster besteht auch im On-Prem-Lauf und ist keine Folge der Nacharbeit.

`merge_nacharbeit.py` behält von byte-identischen Kandidaten nur die erste Kopie und listet jede Entfernung in `merged/identische-duplikate.json` (Dokument, Identität, Feld, Anzahl); das Manifest fasst sie unter `identical_duplicates` zusammen. Haben zwei Kandidaten dieselbe Identität, aber unterschiedlichen Inhalt (z. B. Status oder Score), bricht das Skript ab. Es geht dadurch keine Information verloren.

## Prüfung ohne Datenbank (21.11.2026)

Auf dem Laptop mit `data/search-corpus-e24-v2/corpus.jsonl`:

- Attribute: Nachverarbeitung wie dokumentiert (`role-context-v1`, `supersedes-trigger-v1`, danach `date-cue-v1`). `ExtractionRun.load` und `validate_corpus` für `merged` und `final`: 50'281 Dokumente, Text-Hashes und Belegspannen stimmen. Herkunft: `gemma4:e4b`, Revision `vllm:google/gemma-4-E4B-it@4ecc2ba6…`, Manifestkette 3.
- Beziehungen: `RelationRun.load`: 50'281 Dokumente, alle vollständig, keine Text-Hash-Abweichung zum Korpus.

Nicht geprüft (braucht die Datenbank): Chunk-Zuordnung der Belege und Endpunktauflösung im Graph. Das zeigt der `--dry-run` auf dem Server.

## Import auf dem Server

Den Ordner `runs/full-e24-v2b/` (mit `merged/`, `rules/`, `final/`) und das Skript auf den Server bringen, oder das Zusammenführen dort mit denselben drei Ordnern wiederholen (deterministisch, gleiche Prüfsummen). Dann:

```bash
C=data/search-corpus-e24-v2/corpus.jsonl; R=runs/full-e24-v2b/attributes
uv run python scripts/postprocess_candidates.py $R/merged/candidates.jsonl $C \
  --rule role-context-v1 --rule supersedes-trigger-v1 --output $R/rules/candidates.jsonl
uv run python scripts/postprocess_candidates.py $R/rules/candidates.jsonl $C \
  --rule date-cue-v1 --output $R/final/candidates.jsonl
uv run wipro import-extractions $R/final/candidates.jsonl --dry-run
uv run wipro import-extractions $R/final/candidates.jsonl
uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl --dry-run
uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl
```

Die Nachverarbeitung entfällt, wenn `rules/` und `final/` mitkopiert werden. Vorhandene, abweichende JSONB-Extraktionen werden nur mit `--replace` ersetzt.

### Laufzeit von `sync-graph`: Indizes nötig

Der erste echte `sync-graph`-Lauf (21.11.2026, 00:19) war nach 1 h 54 min erst bei rund 18 % der Dokumente und wurde quadratisch langsamer (Hochrechnung > 2 Tage), während alle Dokumentzeilen per `FOR UPDATE` gesperrt blieben. Ursache: Der Graph ist leer angelegt, AGE erzeugt die Label-Tabellen erst beim ersten `MERGE` innerhalb der Importtransaktion, und es gibt keine Indizes auf den Eigenschaften. Jede Abfrage pro Dokument (`MATCH ()-[r]->() WHERE r.owner_doc_id = …`, `MERGE (n:Kind {entity_id: …})`, `MERGE (s)-[r:TYPE {edge_id: …}]->(t)`) liest deshalb alle bisher geschriebenen Knoten bzw. Kanten. Der Lauf wurde abgebrochen (vollständiges Rollback, eine Transaktion).

Behebung ohne Codeänderung, auf dem Server einmalig in `wipro_v3` (SQL in `runs/full-e24-v2b/import-logs/graph-indexes.sql` auf dem Server; seit 07.12.2026 als [database/graph-indexes.sql](../database/graph-indexes.sql) im Repo, ohne die doppelten B-Bäume auf `start_id`/`end_id`, die AGE selbst anlegt, siehe [performance.md](performance.md)):

- alle Labels aus `relation_schema` vorab angelegt (`create_vlabel` für die 9 Entitätsarten, `create_elabel` für die 8 Beziehungstypen);
- je Label ein GIN-Index auf `properties` (für die Eigenschafts-Maps in `MATCH`/`MERGE`), je Kantenlabel zusätzlich ein Ausdrucksindex auf `owner_doc_id` sowie B-Baum-Indizes auf `start_id` und `end_id` (41 Indizes);
- `sync-graph` mit `PGOPTIONS='-c enable_seqscan=off -c enable_mergejoin=off -c enable_hashjoin=off'` gestartet, nur für diese Verbindung. Ohne das wählt der Planer weiter Seq Scans, weil die Tabellen innerhalb der laufenden Transaktion leer erscheinen (keine Statistik für noch nicht committete Zeilen); ein zweiter Lauf nur mit Indizes wurde deshalb nach wenigen Minuten ebenfalls abgebrochen.

Mit erzwungenen Indexplänen dauerte der Lauf 2 h 29 min statt hochgerechnet über 2 Tage. Er wurde gegen Ende trotzdem langsamer (von etwa 1.7 % auf 0.5 % der Dokumente pro Minute). Für künftige Importe gehören das Anlegen von Labels und Indizes in `wipro init-graph` und die Planereinstellung (`SET LOCAL`) in `GraphStore.sync`. Zusätzlich sollte `_existing_edges` die vorhandenen Kanten einmal vorab statt einmal pro Dokument lesen. Das ist noch nicht umgesetzt.

Nach dem Import sind die typisierten Spalten noch leer; Bestätigung und Projektion: [extraktion-bestaetigung.md](extraktion-bestaetigung.md) (E41), Dokumentform und Fachtyp: [extraktion-dokumentform-fachtyp.md](extraktion-dokumentform-fachtyp.md) (E42).

## Importergebnis `wipro_v3` (21.11.2026)

Server `wipro`, Checkout `~/wipro-polyrag` (Branch `feat/slm-parallel-sharding`, `7ff48f8`), Datenbank `wipro_v3` im Container `wipro-polyrag-db-1`. Logs unter `runs/full-e24-v2b/import-logs/`. Nachverarbeitung (`rules/`, `final/`) auf dem Server neu gerechnet, weil das lokale Manifest einen Windows-Pfad enthielt; Inhalt bis auf die Zeilenenden identisch.

| Schritt | Zeit | Ergebnis |
|---|---|---|
| Backup | 20.11., 23:41 | `backups/wipro_v3-before-e24-import-20261121.dump` (860 MB, `pg_dump -Fc`, 7 Tabellen) |
| `init-graph` | 00:04 | Spalte `documents.relation_candidates`, Graph `wipro_knowledge` |
| `sync-graph --dry-run` | 00:04–00:06 | 1:40 min, gleiche Zahlen wie Lauf 3 |
| `import-extractions --dry-run` | 00:15–00:17 | 50'281 würden aktualisiert, kein `--replace` nötig |
| `import-extractions` | 00:17–00:19 | 50'281 aktualisiert, `run_id` `ca466e4a05fcdaa43d8262e1d2c1946184c6ea8a039f3b46b6e53693c6c11b26` |
| `sync-graph` (Läufe 1 und 2) | 00:19–02:21 | abgebrochen, Rollback (siehe oben); Logs `relations-import-1-abgebrochen.log`, `-2-abgebrochen.log` |
| `sync-graph` (Lauf 3) | 02:21–04:50 | 50'281 Dokumente, 150'184 Kanten eingefügt, 0 aktualisiert/gelöscht, 124'074 ungelöste Kandidaten, 50'281 JSONB aktualisiert |

Kontrolle danach (nur lesend, danach `ANALYZE` auf `documents` und die Graph-Tabellen):

- `documents`: 50'281 Zeilen, alle mit Attribut-Run `ca466e4a…` und mit `relation_candidates`.
- Graph: 150'184 Kanten (`MENTIONS` 150'173, `DESCRIBES` 10, `APPLIES_TO` 1) und 121'077 Knoten (`Product` 53'692, `Organization` 26'500, `Service` 19'005, `Document` 12'099, `Project` 6'883, `Location` 1'458, `Pool` 1'399, `Contract` 41).
- Datenbankgrösse danach: 3.0 GB.

Fast alle Kanten sind `MENTIONS` (Dokument nennt eine Entität). Typisierte Beziehungen zwischen Entitäten bleiben fast alle ungelöst, als Kandidaten mit Status in `relation_candidates`. Das entspricht dem Dry-run und ist eine Eigenschaft der Endpunktauflösung, keine Folge des Imports.

## Für den Bericht

- Die Extraktion beruht für 49'520 Dokumente vollständig auf vLLM/BF16; bei 761 Dokumenten (1.5 %) stammen die zuvor fehlgeschlagenen Fenster aus Ollama/Q4_K_M mit Profil `nacharbeit-v1`. Ollama und vLLM liefern ähnliche, nicht identische Ergebnisse ([Modal](extraktion-modal.md)).
- Ursache der Ausfälle: Tokenlimit bei kopierten Textausschnitten (Attribute) und Whitespace-Schleifen in der vLLM-JSON-Grammatik (Beziehungen); 54 Beziehungsfenster nur wegen eines wörtlichen Zeilenumbruchs im JSON-String.
- Eine NUL-Reparatur in einem verworfenen Kandidaten; kein angenommener Kandidat betroffen.
- Alle Kandidaten bleiben unbestätigt (`candidate`/`rejected`); keine fachliche Freigabe durch die Nacharbeit.
