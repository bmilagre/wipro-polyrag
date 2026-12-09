-- Optionaler ANN-Index (HNSW) für die Vektorsuche. Approximativ: Ergebnisse weichen von der exakten
-- Referenz ab, mit der alle Messungen (V1/V2/V3, Ablationen) gemacht wurden. Genutzt nur mit
-- `--vector-index hnsw`; ohne die Option bleibt die Suche exakt, auch wenn der Index existiert.
-- Pro Datenbank höchstens ein ANN-Index (nicht zusammen mit vector-ivfflat.sql).
-- Messung und Parameterwahl: docs/performance.md. Zuerst database/performance.sql anwenden.
--   docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/vector-hnsw.sql

\set ON_ERROR_STOP on
SET maintenance_work_mem = '1GB';   -- Graph (ca. 650 MB) muss für einen schnellen Aufbau hineinpassen
SET max_parallel_maintenance_workers = 4;

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
    ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m = 24, ef_construction = 200);
