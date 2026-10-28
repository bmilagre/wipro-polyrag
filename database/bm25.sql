-- WIPRO V2: lexikalischer BM25-Index über die unveränderten V1-Chunks.
-- Getestet mit PostgreSQL 18.4, pgvector 0.8.2, pg_search 0.26.3 (docker/Dockerfile).
-- Bevorzugter Einstieg: wipro init-bm25 (nach abgeschlossenem Import; schreibt
-- zusätzlich das V2-Manifest). pg_search muss in shared_preload_libraries stehen.
--
-- Analyse (abgeleitete Indexrepräsentation, Originaltext bleibt unverändert):
--   unicode_words (UAX #29), Kleinschreibung, englische Stoppwörter,
--   englischer Stemmer (Snowball), BM25 k1 = 1.2, b = 0.75.
-- chunk_id mit pdb.literal ermöglicht den Top-K-Scan mit deterministischem
-- Tiebreak ORDER BY pdb.score(chunk_id) DESC, chunk_id COLLATE "C".
-- Jede Änderung dieser Datei erzeugt eine neue V2-Konfigurationskennung.

CREATE EXTENSION IF NOT EXISTS pg_search;

CREATE INDEX chunks_bm25_idx ON chunks USING paradedb (
    (chunk_id::pdb.literal),
    (chunk_text::pdb.unicode_words('stemmer=english', 'stopwords_language=english',
                                   'k1=1.2', 'b=0.75'))
);

-- V2-Abfrage, im Anwendungscode mit gebundenem Parameter ($1 = Fragetext):
-- SELECT chunk_id, doc_id, pdb.score(chunk_id) AS bm25_score
-- FROM chunks
-- WHERE chunk_text ||| $1
-- ORDER BY pdb.score(chunk_id) DESC, chunk_id COLLATE "C"
-- LIMIT 50;
-- ||| ist eine ODER-Verknüpfung der analysierten Queryterme; der Fragetext wird
-- nicht als Abfragesprache interpretiert.
