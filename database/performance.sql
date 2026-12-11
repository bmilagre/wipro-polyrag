-- Performance-Migration für bestehende Dokumentspeicher (V1/V2/V3). Additiv: keine Quell-,
-- Chunk- oder Embedding-Werte ändern sich, alle Abfragen liefern dieselben Ergebnisse.
-- Messung und Begründung: docs/performance.md.
-- Einmal pro Datenbank ausführen (nicht in einer Transaktion, VACUUM FULL verlangt das):
--   docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/performance.sql
-- VACUUM FULL sperrt chunks exklusiv (163k Chunks: ca. 1-2 min); nicht während eines Laufs anwenden.

\set ON_ERROR_STOP on
SET maintenance_work_mem = '1GB';

-- 1) Embeddings inline statt in TOAST. Ein 768-dim-Vektor (3 KB) liegt über der TOAST-Schwelle
--    (2 KB); jede exakte Suche las dadurch pro Chunk mehrere TOAST-Seiten (ca. 5x langsamer).
--    Weil die Zeile mit dem Vektor über der Schwelle bleibt, würde PostgreSQL danach alle anderen
--    Textspalten auslagern, auch doc_id und chunk_id: jeder doc_id-Filter (V3-Ausschlüsse) läse
--    dann pro Zeile TOAST. Deshalb bleiben auch die kurzen Spalten inline (zusammen < 0.5 KB);
--    nur chunk_text (bis 2.7 KB, nur für die Treffer gelesen) wird weiter ausgelagert.
--    Zeilengrösse danach ca. 3.5 KB, auch mit inline chunk_text unter dem Limit von 8 KB.
--    SET STORAGE wirkt nur auf neue Zeilen; VACUUM FULL schreibt die bestehenden um.
--    Nebenwirkung: VACUUM FULL baut auch den BM25-Index neu auf (gleiche Definition, Scores bis
--    auf Gleitkommarauschen gleich; siehe docs/performance.md).
ALTER TABLE chunks
    ALTER COLUMN embedding SET STORAGE PLAIN,
    ALTER COLUMN chunk_id SET STORAGE PLAIN,
    ALTER COLUMN doc_id SET STORAGE PLAIN,
    ALTER COLUMN chunking_tokenizer SET STORAGE PLAIN,
    ALTER COLUMN chunking_config_id SET STORAGE PLAIN,
    ALTER COLUMN embedding_model SET STORAGE PLAIN,
    ALTER COLUMN embedding_config_id SET STORAGE PLAIN,
    ALTER COLUMN embedding_input_sha256 SET STORAGE PLAIN;
VACUUM FULL chunks;

-- 2) Bestätigte Werte in extraction_candidates (V3-Ausschlüsse Kunde/Leistungsperiode, Parteien,
--    Katalog, /documents?customer=). Genutzt von Bedingungen der Form
--    extraction_candidates @> '[{"field": ..., "status": "confirmed"}]' in store.py.
CREATE INDEX IF NOT EXISTS documents_extraction_candidates_gin
    ON documents USING gin (extraction_candidates jsonb_path_ops);

-- 3) Wenige bestätigte Gültigkeiten (V3-Intervallausschluss, /documents?valid_on=).
CREATE INDEX IF NOT EXISTS documents_confirmed_validity_idx
    ON documents (valid_from, valid_to) WHERE validity_status = 'confirmed';

-- 4) Fachtyp nur für typisierte Dokumente (V3-Typ- und Entwurfsausschluss, /documents?document_type=).
CREATE INDEX IF NOT EXISTS documents_document_type_idx
    ON documents (document_type) WHERE document_type IS NOT NULL;

-- 5) Fachkennung (/documents?document_identifier=).
CREATE INDEX IF NOT EXISTS documents_document_identifier_idx
    ON documents (document_identifier) WHERE document_identifier IS NOT NULL;

ANALYZE documents;
ANALYZE chunks;
