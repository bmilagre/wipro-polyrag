import os
from pathlib import Path
import uuid

import psycopg
import pytest

from wipro.config import digest, text_hash
from wipro.corpus import Document
from wipro.embedding import Embedding
from wipro.store import Store, schema_sql


def test_schema_renderer():
    sql = schema_sql(Path("database/schema.sql"), 3)
    assert "vector(3) NOT NULL" in sql
    assert "\\gexec" not in sql
    with pytest.raises(ValueError): schema_sql(Path("database/schema.sql"),0)


@pytest.fixture
def store():
    dsn = os.environ.get("WIPRO_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set WIPRO_TEST_DATABASE_URL to a disposable database.")
    name = "test_" + uuid.uuid4().hex
    s = Store(dsn)
    s.conn.execute(f'CREATE SCHEMA "{name}"')
    s.conn.execute(f'SET search_path TO "{name}", public')
    manifest = {"dimension":3,"model":"fake","model_digest":"test","chunking":{"version":"test"}}
    s.initialize(Path("database/schema.sql"),manifest)
    s.begin_corpus(manifest,"test-corpus")
    try:
        yield s,manifest
    finally:
        s.conn.execute('SET search_path TO public')
        s.conn.execute(f'DROP SCHEMA "{name}" CASCADE')
        s.close()


class FakeEmbedder:
    def embed(self,text):
        return Embedding([1.0,0.0,0.0],5,text_hash(text))


@pytest.mark.integration
def test_ingestion_retrieval_idempotence_and_source_guards(store):
    s,manifest = store
    for i in range(7):
        assert s.ingest(Document(f"original-{i}",f"Text {i}\r\nä🙂"),manifest,FakeEmbedder()) == "inserted"
    assert s.ingest(Document("original-0","Text 0\r\nä🙂"),manifest,FakeEmbedder()) == "unchanged"
    with pytest.raises(ValueError):
        s.ingest(Document("original-0","Changed"),manifest,FakeEmbedder())
    with pytest.raises(ValueError,match="incomplete"):
        s.search([1,0,0],manifest)
    s.finish_corpus()
    hits = s.search([1,0,0],manifest)
    assert len(hits)==5
    assert [h["chunk_id"] for h in hits] == sorted(h["chunk_id"] for h in hits)
    assert all(h["cosine_similarity"] == pytest.approx(1) for h in hits)
    with pytest.raises(psycopg.Error):
        s.conn.execute("UPDATE documents SET original_text='changed' WHERE doc_id='original-0'")
    with pytest.raises(psycopg.Error):
        s.conn.execute("UPDATE chunks SET chunk_text=repeat('x',char_end-char_start)")
    with pytest.raises(ValueError):
        s.search([1,0],manifest)
    with pytest.raises(ValueError):
        s.verify({**manifest,"model_digest":"different"})
    with pytest.raises(ValueError):
        s.begin_corpus(manifest,"another-corpus")


@pytest.mark.integration
def test_embedding_failure_does_not_insert_partial_document(store):
    s,manifest = store
    class FailingEmbedder:
        def embed(self,text): raise ValueError("model failed")
    with pytest.raises(ValueError):
        s.ingest(Document("failed","hello"),manifest,FailingEmbedder())
    assert s.conn.execute("SELECT count(*) AS n FROM documents").fetchone()["n"] == 0


@pytest.mark.integration
def test_empty_source_preserved_without_chunks(store):
    s,manifest = store
    s.ingest(Document("empty",""),manifest,FakeEmbedder())
    assert s.conn.execute("SELECT original_text FROM documents").fetchone()["original_text"] == ""
    assert s.conn.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"] == 0


@pytest.mark.integration
def test_source_metadata_is_saved_and_immutable_on_reimport(store):
    s,manifest = store
    metadata = {"source_type":"gmail","wipro_provenance":{"revision":"commit"}}
    doc = Document("meta","Original",source_metadata=metadata)
    assert s.ingest(doc,manifest,FakeEmbedder()) == "inserted"
    assert s.conn.execute("SELECT source_metadata FROM documents").fetchone()["source_metadata"] == metadata
    assert s.ingest(doc,manifest,FakeEmbedder()) == "unchanged"
    with pytest.raises(ValueError,match="different source"):
        s.ingest(Document("meta","Original",source_metadata={}),manifest,FakeEmbedder())


@pytest.mark.integration
def test_exact_cosine_order_and_no_validity_filter(store):
    s,manifest = store
    class DirectionEmbedder:
        def embed(self,text):
            return Embedding({"same":[1,0,0],"orthogonal":[0,1,0],"opposite":[-1,0,0]}[text],
                             5,text_hash(text))
    for text in ["opposite","orthogonal","same"]:
        s.ingest(Document(text,text),manifest,DirectionEmbedder())
    s.conn.execute("""
        UPDATE documents SET validity_status='confirmed', valid_from='1990-01-01',
        valid_to='1991-01-01' WHERE doc_id='same'
    """)
    s.finish_corpus()
    hits = s.search([1,0,0],manifest)
    assert [hit["doc_id"] for hit in hits] == ["same","orthogonal","opposite"]
    assert [hit["cosine_similarity"] for hit in hits] == pytest.approx([1,0,-1])
