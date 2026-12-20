-- WIPRO, Konzeptstand 2026-10-21.
-- V1: gerenderte DDL gegen PostgreSQL 18.4 / pgvector-Image 0.8.2 getestet.
-- Bevorzugter Einstieg: wipro init-db (inklusive Experimentmanifest).
-- Ausführen mit psql in einer leeren Datenbank mit installiertem pgvector:
-- psql "$DATABASE_URL" -v embedding_dim="$CONFIRMED_EMBEDDING_DIM" -f database/schema.sql
-- Dimension zuerst am tatsächlich eingesetzten lokalen Modell bestätigen.
-- Pro Datenbank genau ein Korpusstand und eine Embedding-/Chunking-Konfiguration.
-- Keine Migration, keine AGE-Installation, kein ANN-Index in dieser Datei.
-- BM25: database/bm25.sql; AGE: wipro init-graph (database/relations.sql).
-- V1: pgvector-Hauptbaseline. V2: BM25 + pgvector mit RRF, ergänzend.
-- V3: JSONB + Apache AGE zur Kandidatenauswahl, danach pgvector; primär V1 vs V3.
-- Alle Varianten liefern Text-Chunks mit doc_id/chunk_id.
-- AGE ist der physische KG-Speicher, keine parallelen relationalen Graphtabellen.
-- AGE-Knoten/Kanten verweisen auf documents.doc_id und Beleg-Chunks.chunk_id.
-- Referenzprüfung und transaktionale Synchronisierung: wipro sync-graph
-- (src/wipro/relation_resolution.py, src/wipro/graph_store.py).
-- Neue Versionen: eigene doc_id/Chunks; logical_doc_id gruppiert belegte Familien.
-- JSONB enthält Attribute/Evidenz; die typisierten Versions-/Gültigkeitsfelder
-- sind konsistent zu pflegende Projektionen. Diese Konsistenz ist Anwendungspflicht.

\set ON_ERROR_STOP on
\if :{?embedding_dim}
\else
  \echo 'FEHLER: embedding_dim fehlt. Lokale Embedding-Dimension zuerst bestätigen.'
  -- Absichtlicher SQL-Fehler erzeugt mit ON_ERROR_STOP einen Fehlerstatus.
  SELECT 1 / 0 AS missing_required_embedding_dim;
\endif

BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;

-- psql setzt die Variable als SQL-Literal ein; der Cast validiert sie.
-- format(%s) erhält danach ausschliesslich den positiv geprüften Integer.
SELECT :'embedding_dim'::integer > 0 AS valid_embedding_dim \gset
\if :valid_embedding_dim
\else
  SELECT 1 / 0 AS invalid_embedding_dim;
\endif

CREATE TABLE documents (
    doc_id                 text PRIMARY KEY CHECK (length(doc_id) > 0),
    logical_doc_id         text NOT NULL CHECK (length(logical_doc_id) > 0),
    title                  text,
    document_type          text,
    source_uri             text,
    original_text          text NOT NULL,
    original_text_sha256   text NOT NULL
        CHECK (original_text_sha256 ~ '^[0-9a-f]{64}$'),
    source_metadata        jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_metadata) = 'object'),
    -- Form des Artefakts aus dem Quellsystem (E42); keine Modellaussage.
    document_form          text
        CHECK (document_form IN ('chat_thread', 'crm_record', 'email_thread', 'file',
                                 'issue_ticket', 'meeting_transcript', 'pull_request', 'wiki_page')),
    -- Wirksame Felder ausschliesslich aus geprüften Attributen befüllen.
    document_identifier    text,
    document_version       text,
    valid_from             date,
    valid_to               date,
    validity_status        text NOT NULL DEFAULT 'unknown'
        CHECK (validity_status IN ('unknown', 'confirmed', 'conflict')),
    attributes             jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(attributes) = 'object'),
    extraction_candidates  jsonb NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(extraction_candidates) = 'array'),
    relation_candidates    jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(relation_candidates) = 'object'),
    ingested_at            timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at             timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (valid_from IS NULL OR valid_to IS NULL OR valid_from < valid_to),
    CHECK (validity_status = 'confirmed'
           OR (valid_from IS NULL AND valid_to IS NULL))
);

COMMENT ON COLUMN documents.doc_id IS
    'Unveränderte ursprüngliche Benchmark-ID, nicht extrahierte Fachkennung.';
COMMENT ON COLUMN documents.logical_doc_id IS
    'Initial doc_id; stabile Familienkennung, nur bei belegter Versionierung ändern.';
COMMENT ON COLUMN documents.original_text IS
    'Unveränderter Benchmarktext bzw. eingefrorene Extraktionsrepräsentation.';
COMMENT ON COLUMN documents.document_type IS
    'Fachtyp (E42): Vertrag, Nachtrag, Rechnung usw.; nur bestätigt aus document-category-v1, sonst NULL (kein Fachtyp).';
COMMENT ON COLUMN documents.document_form IS
    'Form des Artefakts aus source_metadata.source_type (E42): Chat, Mail, Ticket, Datei usw.';
COMMENT ON COLUMN documents.valid_to IS
    'Exklusive Grenze nach dokumentierter Normalisierung; NULL allein beweist keine Gültigkeit.';
COMMENT ON COLUMN documents.extraction_candidates IS
    'Modellfunde inklusive verworfener und bestätigter Kandidaten, Belegen, doc_id/chunk_ids, Score, Prüfung und run_id; Modellherkunft in attributes.provenance.';
COMMENT ON COLUMN documents.attributes IS
    'extraction-jsonb-v1: bestätigte Werte unter values, provenance mit Modellrevision und Manifestkette; Import über ingest --extractions oder import-extractions.';

CREATE TABLE chunks (
    chunk_id                text PRIMARY KEY CHECK (length(chunk_id) > 0),
    doc_id                  text NOT NULL REFERENCES documents(doc_id),
    chunk_index             integer NOT NULL CHECK (chunk_index >= 0),
    chunk_text              text NOT NULL CHECK (length(chunk_text) > 0),
    char_start              integer NOT NULL CHECK (char_start >= 0),
    char_end                integer NOT NULL,
    token_start             integer NOT NULL CHECK (token_start >= 0),
    token_end               integer NOT NULL,
    chunk_token_count       integer NOT NULL
        CHECK (chunk_token_count BETWEEN 1 AND 500),
    chunking_tokenizer      text NOT NULL DEFAULT 'cl100k_base'
        CHECK (chunking_tokenizer = 'cl100k_base'),
    chunking_config_id      text NOT NULL CHECK (length(chunking_config_id) > 0),
    model_token_count       integer NOT NULL CHECK (model_token_count > 0),
    embedding_model        text NOT NULL CHECK (length(embedding_model) > 0),
    embedding_config_id    text NOT NULL CHECK (length(embedding_config_id) > 0),
    embedding_input_sha256 text NOT NULL
        CHECK (embedding_input_sha256 ~ '^[0-9a-f]{64}$'),
    created_at             timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (doc_id, chunk_index),
    CHECK (char_end > char_start),
    CHECK (char_length(chunk_text) = char_end - char_start),
    CHECK (token_end > token_start AND token_end - token_start <= 500)
);

-- Keine angenommene Modell-Dimension in dieser Datei.
SELECT format(
    'ALTER TABLE chunks ADD COLUMN embedding vector(%s) NOT NULL',
    :'embedding_dim'::integer
) \gexec

-- vector_norm setzt eine passende pgvector-Version voraus: gemeinsam testen.
ALTER TABLE chunks ADD CONSTRAINT chunks_nonzero_embedding
    CHECK (vector_norm(embedding) > 0);

CREATE INDEX documents_logical_doc_id_idx ON documents (logical_doc_id);
-- Chunk-FK wird durch UNIQUE(doc_id, chunk_index) bereits indexiert.
-- JSONB-/Gültigkeitsindizes bei realen V3-Abfragen bedarfsorientiert ergänzen.

CREATE FUNCTION wipro_protect_document_source() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.logical_doc_id IS DISTINCT FROM NEW.doc_id THEN
            RAISE EXCEPTION 'Beim Erstimport muss logical_doc_id gleich doc_id sein';
        END IF;
    ELSE
        IF NEW.doc_id IS DISTINCT FROM OLD.doc_id
           OR NEW.original_text IS DISTINCT FROM OLD.original_text
           OR NEW.original_text_sha256 IS DISTINCT FROM OLD.original_text_sha256
           OR NEW.source_metadata IS DISTINCT FROM OLD.source_metadata
           OR NEW.source_uri IS DISTINCT FROM OLD.source_uri
           OR NEW.ingested_at IS DISTINCT FROM OLD.ingested_at THEN
            RAISE EXCEPTION 'Quellenidentität und Originaltext dürfen nicht verändert werden';
        END IF;
        NEW.updated_at := CURRENT_TIMESTAMP;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER documents_protect_source
BEFORE INSERT OR UPDATE ON documents
FOR EACH ROW EXECUTE FUNCTION wipro_protect_document_source();

CREATE FUNCTION wipro_validate_chunk_source() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    source_text text;
BEGIN
    SELECT original_text INTO source_text FROM documents WHERE doc_id = NEW.doc_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Unbekannte doc_id: %', NEW.doc_id;
    END IF;
    IF NEW.char_end > char_length(source_text)
       OR NEW.chunk_text IS DISTINCT FROM
          substring(source_text FROM NEW.char_start + 1
                    FOR NEW.char_end - NEW.char_start) THEN
        RAISE EXCEPTION 'Chunktext entspricht nicht der Originaltextspanne';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER chunks_validate_source
BEFORE INSERT OR UPDATE ON chunks
FOR EACH ROW EXECUTE FUNCTION wipro_validate_chunk_source();

COMMIT;

-- V1-Abfrage, im Anwendungscode mit gebundenem Parameter:
-- SELECT chunk_id, doc_id, chunk_index, chunk_text,
--        1 - (embedding <=> $1::vector) AS cosine_similarity
-- FROM chunks
-- ORDER BY embedding <=> $1::vector, chunk_id
-- LIMIT 5;
--
-- V2/BM25: separat in database/bm25.sql (pg_search), angewendet über wipro init-bm25.
-- KG/AGE: separat über wipro init-graph (database/relations.sql) und wipro sync-graph;
-- Graphindizes in database/graph-indexes.sql. Siehe docs/graph-erstellung.md.
--
-- Anwendungsprüfungen, NICHT durch dieses Schema garantiert:
-- korrekter SHA-256, Tokenzählung, Modelllimit, einheitliche Konfiguration,
-- lückenlose Chunkabdeckung, korrekt geprüfte Attribute und Kandidatenstruktur,
-- Audit-Historie bei logical_doc_id-/Attributänderungen.
-- Gültigkeit: bestätigtes [valid_from, valid_to); NULL ohne bestätigten Status
-- ist unbekannt. V1/V2 dürfen diese Felder nicht zum Filtern verwenden.
