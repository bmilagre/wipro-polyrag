# Performance der Datenbankzugriffe

Stand 2026-12-07. Analyse auf dem Server in `wipro_v3` (50'281 Dokumente, 162'910 Chunks,
768-dim-Embeddings, PostgreSQL 18.4, pgvector 0.8.2) mit `EXPLAIN ANALYZE` an temporären Kopien;
Umsetzung und Prüfung lokal an einer physischen Kopie des Server-Clusters (`pg_basebackup`).
Die Massnahmen sind nach den Hauptmessungen und Ablationen entstanden und verändern deren
Ergebnisse nicht: Ohne `--vector-index` bleibt die Suche exakt, alle Konfigurationskennungen
bleiben gleich.

## Ausgangslage

Eine V3-Anfrage brauchte im Mittel 47 s (51 Fragen, `results/v3-dev-20261127/v3`):

| Phase | Mittel |
|---|---|
| Interpretation (SLM auf CPU) | 44.8 s |
| Ausschlüsse (`filter_seconds`) | 1.2 s |
| Vektorsuche (`vector_seconds`) | 0.8 s |
| Auflösung, Graph, Embedding | zusammen 0.5 s |

Der Datenbankanteil (ca. 2 s) entfiel fast ganz auf zwei Ursachen:

- **Embeddings in TOAST.** Ein 768-dim-Vektor ist 3 KB gross und liegt damit über der TOAST-Schwelle
  von 2 KB. Jede exakte Suche las pro Chunk mehrere TOAST-Seiten (ca. 700'000 Puffer statt 80'000).
- **JSONB-Ausschlüsse ohne Index.** Die Ausschlüsse nach Kunde und Leistungsperiode entpackten bei
  jeder Anfrage `extraction_candidates` aller Dokumente, obwohl nur 95 bzw. 189 Dokumente einen
  bestätigten Wert haben.

`shared_buffers` stand auf dem Docker-Default von 128 MB (Server: 15 GB RAM).

## Massnahmen (`database/performance.sql`, `compose.yaml`)

- **Spalten von `chunks` inline** (`SET STORAGE PLAIN` + `VACUUM FULL`): das Embedding und alle kurzen
  Spalten; nur `chunk_text` wird weiter ausgelagert. Nur das Embedding umzustellen reicht nicht: Die
  Zeile bleibt mit dem Vektor über der Schwelle, PostgreSQL lagert dann auch `doc_id` und `chunk_id`
  aus, und jeder `doc_id`-Filter (V3-Ausschlüsse) liest pro Zeile TOAST (gemessen: 734'000 statt
  81'000 Puffer).
- **GIN-Index `extraction_candidates jsonb_path_ops`** und in `store.py` ein Vorfilter
  `extraction_candidates @> '[{"field": …, "status": "confirmed"}]'` vor den unveränderten
  Bedingungen (Ausschlüsse Kunde und Leistungsperiode, Parteien, Katalog); der Kundenfilter von
  `/documents` prüft das bestätigte Element direkt per `@>`.
- **Teilindizes** auf bestätigte Gültigkeit und `document_type`, Index auf `document_identifier`.
- **Exakte Suche** schaltet weiterhin `enable_indexscan` ab (kein ANN-Index darf die Ordnung liefern),
  aber nicht mehr `enable_bitmapscan`: HNSW und IVFFlat erzeugen keine Bitmap-Scans, der B-Baum auf
  `doc_id` kann damit eine V3-Kandidatenliste eingrenzen.
- **`compose.yaml`**: `shared_buffers=2GB`, `effective_cache_size=8GB`, `random_page_cost=1.1`,
  `maintenance_work_mem=1GB`, `shm_size: 2g` (parallele Abfragen und Indexaufbauten nutzen `/dev/shm`,
  Docker-Default 64 MB).
- **Graph** (`database/graph-indexes.sql`): die bisher nur auf dem Server vorhandenen Indizes
  (GIN auf `properties`, `owner_doc_id` je Kantenlabel) im Repo; die doppelten B-Bäume
  `<Label>_start_id`/`_end_id` werden entfernt (AGE legt `<Label>_start_id_idx`/`_end_id_idx` selbst an).
  Die Graphabfragen brauchen 0.12 s pro Anfrage, dort gab es nichts zu beschleunigen.

### Wirkung

Lokal, gleiche Daten, gleiche 796 Fragen (Entwicklung, Test, E-RAG), Mittel pro Aufruf:

| Abfrage | vorher (`main`) | nachher |
|---|---|---|
| exakte Top 50 über alle Chunks (V1/V2) | 383 ms | 92 ms |
| V3-Ausschlüsse (192 Kombinationen) | 517 ms | 10 ms |
| V3-Auffüllung (Top 10 ohne ausgeschlossene Dokumente) | 531 ms | 99 ms |
| V3-Suche in einer Kandidatenliste | 79 ms | 5 ms |

Einzelabfragen auf dem Server (vorher, `EXPLAIN ANALYZE`) und lokal (nachher): Ausschluss Kunde
670 → 4 ms, Leistungsperiode 280 → 5 ms, `/documents?customer=` 745 → 0.5 ms, Intervall- und
Typausschluss je ca. 30 → < 0.2 ms, `/documents?document_identifier=` 34 → 0.05 ms.

### Gleichheit der Ergebnisse

Vor der Migration mit dem Code von `main`, danach mit diesem Stand erfasst und verglichen: exakte
Top 50 aller 796 Fragen, 192 Ausschlusskombinationen, Leistungsperioden, Parteien, Katalog,
V3-Auffüllung und Kandidatensuche (je 100 Fragen) sowie sechs Dokumentfilter. **Alles identisch.**
`tests/test_v3_retrieval.py` prüft zusätzlich Ausschlüsse, Parteien, Katalog und Kundenfilter mit
erzwungenen Indexplänen.

Nebenwirkung auf V2: `VACUUM FULL` baut auch den BM25-Index (pg_search) neu auf, mit gleicher
Definition. Die BM25-Scores sind gleich bis auf Gleitkommarauschen (< 1e-5); bei inhaltsgleichen
Chunks mit praktisch gleichem Score kann sich deshalb die Reihenfolge innerhalb der Kandidatenliste
ändern (Vergleich mit dem V2-Lauf `results/v3-dev-20261127/v2`: 40 von 51 Listen gleich, bei allen
übrigen gleiche Menge mit vertauschten Gleichständen). Dasselbe tritt bei jedem Neuaufbau des
Index auf, etwa nach `ingest --extend`. Ein V2-Ergebnis ist deshalb nur innerhalb desselben
Indexaufbaus bitgenau reproduzierbar.

Nicht umgesetzt: Index auf `document_form` (zu wenig selektiv, gemessen ohne Nutzen), `halfvec`
(verändert die Scores), JIT abschalten (ohne Wirkung).

## Approximative Vektorsuche (HNSW, IVFFlat)

Optional über `--vector-index hnsw|ivfflat` bei `search`, `evaluate` und `serve`
(`--ef-search`, `--probes`); der Index wird mit `database/vector-hnsw.sql` bzw.
`database/vector-ivfflat.sql` angelegt (höchstens einer pro Datenbank). Fehlt er oder sind beide
vorhanden, bricht die Suche ab, statt still exakt zu suchen. Der Modus samt Indexdefinition und
`ef_search`/`probes` geht in die Retrieval-Konfiguration (V1/V2: `retrieval_config_id`,
V3: `config.vector_index`), damit approximative Läufe nie als exakte gelten. Gefilterte Suchen
(V3-Ausschlüsse, Kandidatenlisten) nutzen `iterative_scan = relaxed_order` (pgvector 0.8); die
Rangfolge wird danach exakt nach Distanz und `chunk_id` wiederhergestellt.

Messung lokal mit den 796 Fragen; Übereinstimmung der Chunk-Listen mit der exakten Suche (R@k),
Zeit pro Abfrage inklusive Übertragung (Median / 95. Perzentil):

| Variante | Aufbau | Grösse | V1 Top 50 | R@5 | R@50 | Auffüllung Top 10 | R@5 |
|---|---|---|---|---|---|---|---|
| exakt | – | – | 84 / 101 ms | 1.000 | 1.000 | 89 / 104 ms | 1.000 |
| HNSW `ef_search=40` | 2 min 10 s | 636 MB | 9 / 18 ms | 0.940 | 0.923 | 7 / 8 ms | 0.940 |
| HNSW `ef_search=100` | | | 8 / 10 ms | 0.984 | 0.946 | 9 / 11 ms | 0.984 |
| HNSW `ef_search=200` | | | 11 / 14 ms | 0.994 | 0.978 | 12 / 14 ms | 0.994 |
| HNSW `ef_search=400` | | | 16 / 21 ms | 0.997 | 0.992 | 17 / 22 ms | 0.997 |
| IVFFlat `probes=10` | 16 s | 639 MB | 9 / 22 ms | 0.778 | 0.764 | 9 / 11 ms | 0.777 |
| IVFFlat `probes=20` | | | 12 / 14 ms | 0.872 | 0.873 | 13 / 15 ms | 0.872 |
| IVFFlat `probes=40` | | | 19 / 22 ms | 0.933 | 0.941 | 20 / 23 ms | 0.933 |
| IVFFlat `probes=80` | | | 33 / 40 ms | 0.970 | 0.979 | 34 / 40 ms | 0.970 |

HNSW mit `m=24, ef_construction=200`, IVFFlat mit `lists=400`.

Wirkung auf die V1-Kennzahlen (Dokumentebene, `retrieval_metrics`, Top 5):

| Fragen | Variante | Recall@5 | MRR@5 | Top 5 gleich wie exakt |
|---|---|---|---|---|
| Entwicklung (100) | exakt | 0.707 | 0.722 | – |
| | HNSW 200 | 0.717 | 0.724 | 99 |
| | IVFFlat 80 | 0.692 | 0.717 | 89 |
| Test (196) | exakt | 0.699 | 0.717 | – |
| | HNSW 200 | 0.699 | 0.717 | 196 |
| | IVFFlat 80 | 0.704 | 0.732 | 136 |
| E-RAG (470) | exakt | 0.658 | 0.621 | – |
| | HNSW 200 | 0.647 | 0.611 | 455 |
| | HNSW 400 | 0.651 | 0.615 | 462 |
| | HNSW 800 | 0.653 | 0.617 | 468 |
| | IVFFlat 80 | 0.646 | 0.610 | 443 |

Lokale Nachrechnung an der Kopie des Server-Clusters, nicht die Hauptmessung. Recall@5 und MRR@5
zählen wie dort nur Fragen mit Relevanzlabels; bei E-RAG sind das 470 der 500 Fragen
([Originalbenchmark](baseline-e24-v2.md#originalbenchmark-500-fragen-470-mit-relevanzlabels)), die Werte
gleichen der Hauptmessung (0.658 / 0.621). Auf dem Redwood-Test weicht Recall@5 leicht ab (0.699
statt 0.696 in der [Hauptmessung](evaluation.md#ablation-v3-t-typfilter-mit-vertragsfamilie-e52-05122026),
MRR@5 gleich 0.717). Die Ursache ist nicht geklärt; die Fragen des Splits 0.5.0 sind seither
unverändert (Redwood 0.5.1 laut Commit bytegleich).
Massgebend für Vergleiche bleibt die Hauptmessung.

Folgerungen:

- HNSW ist IVFFlat bei gleicher Zeit klar überlegen; IVFFlat bleibt nur als Vergleich im Repo.
- Voreinstellung `ef_search=400`: ca. 5x schneller als exakt (16 statt 84 ms), 99.7 % der exakten
  Top 5; auf E-RAG weichen 8 von 470 Top-5-Listen ab (Recall@5 −0.007).
- Für Messungen bleibt exakt die Referenz. Für die Anwendung bringt HNSW gegenüber der exakten Suche
  nach `performance.sql` ca. 70 ms pro Vektorsuche, bei 45 s Interpretation pro V3-Anfrage kaum
  spürbar; lohnend wird es bei grösserem Korpus (z. B. 1.66 Mio. Chunks in `wipro`: exakte Suche ca. 10x langsamer).

## Anwenden

Nur zwischen Läufen (VACUUM FULL sperrt `chunks` ca. 1 min):

```
docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/performance.sql
docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/graph-indexes.sql
docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/vector-hnsw.sql   # optional
docker compose up -d db   # neue Speicher-Einstellungen aus compose.yaml
```

Wie diese Strukturen im Betrieb gepflegt werden (Autovacuum, pg_cron, `wipro_maintain()`), steht in
[pflege.md](pflege.md).

## Grenzen

- Die Interpretation durch das SLM (ca. 45 s auf CPU) bleibt der dominierende Anteil einer V3-Anfrage.
- Die API bedient Anfragen über eine Verbindung und einen globalen Lock nacheinander, auch während
  der SLM-Aufrufe. Für mehrere gleichzeitige Nutzer wäre ein Verbindungspool nötig (nicht umgesetzt).
