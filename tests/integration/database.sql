-- Wiederholbarer Infrastrukturtest. Alle Testdaten werden zurückgerollt.
-- Synthetische Beispiele: keine Redwood-Referenzen, keine automatische Extraktion.
\set ON_ERROR_STOP on
BEGIN;
LOAD 'age';
SET LOCAL search_path = ag_catalog, "$user", public;

SELECT version();
SELECT extname, extversion FROM pg_extension
WHERE extname IN ('vector', 'pg_search', 'age') ORDER BY extname;

DO $$
BEGIN
    IF (SELECT count(*) FROM pg_extension WHERE
        (extname = 'vector' AND extversion = '0.8.2') OR
        (extname = 'pg_search' AND extversion = '0.26.3') OR
        (extname = 'age' AND extversion = '1.7.0')) <> 3 THEN
        RAISE EXCEPTION 'Unerwartete Erweiterungsversionen';
    END IF;
    IF ('[1,0]'::public.vector <=> '[1,0]'::public.vector) <> 0 THEN
        RAISE EXCEPTION 'pgvector Cosine-Test fehlgeschlagen';
    END IF;
END $$;

-- pg_cron 1.6.7 (Dockerfile) meldet die SQL-Version 1.6. Die Erweiterung legt erst
-- database/maintenance-jobs.sql an; geprüft werden daher Image, Vorladen und, falls angelegt, die Version.
SELECT name, default_version, installed_version FROM pg_available_extensions WHERE name = 'pg_cron';
DO $$
BEGIN
    IF (SELECT default_version FROM pg_available_extensions WHERE name = 'pg_cron') IS DISTINCT FROM '1.6' THEN
        RAISE EXCEPTION 'pg_cron 1.6 nicht im Image';
    END IF;
    IF NOT 'pg_cron' = ANY (string_to_array(replace(current_setting('shared_preload_libraries'), ' ', ''), ',')) THEN
        RAISE EXCEPTION 'pg_cron fehlt in shared_preload_libraries';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_cron' AND extversion <> '1.6') THEN
        RAISE EXCEPTION 'Unerwartete pg_cron-Version';
    END IF;
END $$;

CREATE TABLE public.environment_probe_chunks (chunk_id text PRIMARY KEY, chunk_text text);
INSERT INTO public.environment_probe_chunks VALUES
    ('probe-doc-v1:0', 'Document probe-doc-v1: GPU capacity is 128 B200 from 2025-07-01.'),
    ('probe-doc-v2:0', 'Document probe-doc-v2: GPU capacity is 256 B200 from 2026-02-01. This renewal supersedes the capacity terms of probe-doc-v1.'),
    ('probe-other:0', 'office lease Zurich');
CREATE INDEX environment_probe_bm25 ON public.environment_probe_chunks USING paradedb (
    (chunk_id::pdb.literal),
    (chunk_text::pdb.unicode_words('stemmer=english', 'stopwords_language=english',
                                 'k1=1.2', 'b=0.75'))
);
DO $$
BEGIN
    IF (SELECT count(*) FROM public.environment_probe_chunks WHERE chunk_text ||| 'GPU') <> 2 THEN
        RAISE EXCEPTION 'BM25-Suche fehlgeschlagen';
    END IF;
END $$;

SELECT create_graph('wipro_environment_probe');
SELECT * FROM cypher('wipro_environment_probe', $$
    CREATE (old:Document {doc_id: 'probe-doc-v1', valid_from: '2025-07-01'}),
           (new:Document {doc_id: 'probe-doc-v2', valid_from: '2026-02-01'}),
           (new)-[:SUPERSEDES {scope: 'capacity',
                              evidence_doc_id: 'probe-doc-v2',
                              evidence_chunk_id: 'probe-doc-v2:0'}]->(old)
$$) AS (result agtype);

-- MATCH statt nur CREATE prüfen: Richtung, Original-IDs und Belegverweis.
DO $check$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n FROM cypher('wipro_environment_probe', $$
        MATCH (new:Document)-[r:SUPERSEDES]->(old:Document)
        WHERE new.doc_id = 'probe-doc-v2' AND old.doc_id = 'probe-doc-v1'
          AND r.scope = 'capacity' AND r.evidence_chunk_id = 'probe-doc-v2:0'
        RETURN new.doc_id
    $$) AS (doc_id agtype);
    IF n <> 1 THEN
        RAISE EXCEPTION 'AGE-Versionsbeziehung fehlgeschlagen: % Treffer', n;
    END IF;
END $check$;

-- Der Belegverweis der Kante muss auf einen existierenden Text zeigen.
DO $check$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
    FROM cypher('wipro_environment_probe', $$
        MATCH (:Document)-[r:SUPERSEDES]->(:Document)
        RETURN r.evidence_chunk_id
    $$) AS edge(evidence_chunk_id agtype)
    JOIN public.environment_probe_chunks chunk
      ON edge.evidence_chunk_id::text = chunk.chunk_id
    WHERE chunk.chunk_text LIKE '%supersedes the capacity terms of probe-doc-v1%';
    IF n <> 1 THEN
        RAISE EXCEPTION 'AGE-Belegverweis ist nicht zum erwarteten Quelltext aufloesbar';
    END IF;
END $check$;

SELECT * FROM cypher('wipro_environment_probe', $$
    MATCH (new:Document)-[r:SUPERSEDES]->(old:Document)
    RETURN new.doc_id, type(r), old.doc_id, r.evidence_chunk_id
$$) AS (new_doc_id agtype, relation agtype, old_doc_id agtype, evidence_chunk_id agtype);

ROLLBACK;
\echo 'OK: pgvector, BM25, AGE-Versionsbeziehung und pg_cron; Testdaten zurückgerollt.'
