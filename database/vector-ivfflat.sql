-- Optionaler ANN-Index (IVFFlat) für die Vektorsuche. Approximativ: Ergebnisse weichen von der
-- exakten Referenz ab, mit der alle Messungen (V1/V2/V3, Ablationen) gemacht wurden. Genutzt nur mit
-- `--vector-index ivfflat`; ohne die Option bleibt die Suche exakt, auch wenn der Index existiert.
-- Pro Datenbank höchstens ein ANN-Index (nicht zusammen mit vector-hnsw.sql).
-- Die Listen werden aus den beim Aufbau vorhandenen Chunks gelernt: nach grösseren Importen neu bauen.
-- Messung und Parameterwahl: docs/performance.md. Zuerst database/performance.sql anwenden.
--   docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/vector-ivfflat.sql

\set ON_ERROR_STOP on
SET maintenance_work_mem = '1GB';
SET max_parallel_maintenance_workers = 4;

-- lists ~ sqrt(Anzahl Chunks) (163k -> 400).
CREATE INDEX IF NOT EXISTS chunks_embedding_ivfflat
    ON chunks USING ivfflat (embedding vector_cosine_ops) WITH (lists = 400);
