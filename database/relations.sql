-- Additive migration for existing document stores. No source/embedding changes.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS relation_candidates jsonb NOT NULL DEFAULT '{}'::jsonb
    CHECK (jsonb_typeof(relation_candidates) = 'object');
COMMENT ON COLUMN documents.relation_candidates IS
    'relation-jsonb-v1: relation-run provenance, source hash, checked candidates and resolution status; AGE is synchronized separately from attribute import.';
