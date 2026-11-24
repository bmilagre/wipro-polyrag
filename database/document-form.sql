-- Additive migration for existing document stores (E42). No source, chunk or embedding changes.
-- Apply once per database, e.g.:
--   docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/document-form.sql
ALTER TABLE documents ADD COLUMN IF NOT EXISTS document_form text
    CHECK (document_form IN ('chat_thread', 'crm_record', 'email_thread', 'file',
                             'issue_ticket', 'meeting_transcript', 'pull_request', 'wiki_page'));
COMMENT ON COLUMN documents.document_type IS
    'Fachtyp (E42): Vertrag, Nachtrag, Rechnung usw.; nur bestätigt aus document-category-v1, sonst NULL (kein Fachtyp).';
COMMENT ON COLUMN documents.document_form IS
    'Form des Artefakts aus source_metadata.source_type (E42): Chat, Mail, Ticket, Datei usw.';
