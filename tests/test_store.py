import os
from pathlib import Path
import uuid

import psycopg
import pytest

from wipro.config import digest, text_hash
from wipro.corpus import Document
from wipro.embedding import Embedding
from wipro.store import IngestStats, Store, schema_sql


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
    manifest = {"dimension":3,"model":"fake","model_digest":"test","chunking":{"version":"test"},
                "ollama_version":"old"}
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

    def embed_batch(self,texts,*,batch_size,progress=None):
        if progress:
            progress(f"Embedding Batch 1/1; {len(texts)} Chunks")
        return [self.embed(text) for text in texts]


@pytest.mark.integration
def test_runtime_change_allows_retrieval_but_not_import_and_preserves_manifest(store, caplog):
    s, manifest = store
    s.ingest(Document("runtime", "Original"), manifest, FakeEmbedder())
    s.finish_corpus()
    before = s.conn.execute("SELECT * FROM v1_manifest").fetchone()
    expected = s.search([1, 0, 0], manifest)
    current = {**manifest, "ollama_version": "new"}
    assert s.search([1, 0, 0], current) == expected
    assert "database='old', current='new'" in caplog.text
    with pytest.raises(ValueError, match="configuration differs"):
        s.search([1, 0, 0], {**current, "model_digest": "different"})
    with pytest.raises(ValueError, match="Configuration mismatch"):
        s.begin_corpus(current, "test-corpus")
    with pytest.raises(ValueError, match="configuration differs"):
        s.ingest(Document("new", "New"), current, FakeEmbedder())
    assert s.conn.execute("SELECT * FROM v1_manifest").fetchone() == before
    assert s.conn.execute("SELECT count(*) AS n FROM documents").fetchone()["n"] == 1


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
    class FailingEmbedder(FakeEmbedder):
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
    class DirectionEmbedder(FakeEmbedder):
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


@pytest.mark.integration
def test_store_uses_batch_interface_and_idempotent_resume_skips_embeddings(store):
    s,manifest=store
    calls=[]
    class TrackingEmbedder(FakeEmbedder):
        def embed_batch(self,texts,*,batch_size,progress=None):
            calls.append((texts,batch_size))
            return [Embedding([1.0,float(i+1),0.0],5,text_hash(text))
                    for i,text in enumerate(texts)]
    doc=Document("multi"," hello" * 901)
    assert s.ingest(doc,manifest,TrackingEmbedder(),batch_size=2) == "inserted"
    assert len(calls) == 1
    assert len(calls[0][0]) == 3
    assert calls[0][1] == 2
    assert s.conn.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"] == 3
    import json
    rows=s.conn.execute("SELECT embedding::text AS vector, embedding_input_sha256 FROM chunks "
                        "ORDER BY chunk_index").fetchall()
    assert [json.loads(row["vector"]) for row in rows] == [[1,1,0],[1,2,0],[1,3,0]]
    assert [row["embedding_input_sha256"] for row in rows] == [text_hash(text) for text in calls[0][0]]
    assert s.ingest(doc,manifest,TrackingEmbedder(),batch_size=1) == "unchanged"
    assert len(calls) == 1


@pytest.mark.integration
def test_store_rejects_partial_batch_without_inserting_document(store):
    s,manifest=store
    class IncompleteEmbedder(FakeEmbedder):
        def embed_batch(self,texts,*,batch_size,progress=None):
            return super().embed_batch(texts[:-1],batch_size=batch_size,progress=progress)
    with pytest.raises(ValueError,match="count does not match"):
        s.ingest(Document("multi"," hello" * 901),manifest,IncompleteEmbedder())
    assert s.conn.execute("SELECT count(*) AS n FROM documents").fetchone()["n"] == 0
    assert s.conn.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"] == 0


@pytest.mark.integration
def test_store_progress_reaches_embedding_and_saving_but_skips_existing_embeddings(store):
    s,manifest=store
    messages=[]
    doc=Document("progress","Originaltext")
    assert s.ingest(doc,manifest,FakeEmbedder(),progress=messages.append) == "inserted"
    batch_index=next(i for i,message in enumerate(messages) if "Embedding Batch" in message)
    save_index=next(i for i,message in enumerate(messages) if "PostgreSQL speichern" in message)
    assert batch_index < save_index
    messages.clear()
    assert s.ingest(doc,manifest,FakeEmbedder(),progress=messages.append) == "unchanged"
    assert not any("Embedding Batch" in message for message in messages)


@pytest.mark.integration
def test_cross_document_batch_preserves_vector_and_source_mapping(store):
    s,manifest=store
    calls=[]
    class DistinctEmbedder(FakeEmbedder):
        def embed_batch(self,texts,*,batch_size,progress=None):
            calls.append(list(texts))
            return [Embedding([1.0,float(len(text)),0.0],len(text),text_hash(text)) for text in texts]
    docs=[Document("a","one"),Document("b","two2"),Document("c","three33")]
    stats=IngestStats()
    assert list(s.ingest_many(docs,manifest,DistinctEmbedder(),stats=stats)) == ["inserted"]*3
    assert calls == [["one","two2","three33"]]
    rows=s.conn.execute("SELECT doc_id,chunk_text,embedding::text AS vector,embedding_input_sha256 "
                        "FROM chunks ORDER BY doc_id").fetchall()
    import json
    assert [json.loads(row["vector"]) for row in rows] == [[1,3,0],[1,4,0],[1,7,0]]
    assert [row["embedding_input_sha256"] for row in rows] == [text_hash(d.text) for d in docs]
    assert [row["chunk_text"] for row in rows] == [d.text for d in docs]
    summary=stats.summary(new_documents=3)
    assert summary["embedding_requests"] == summary["embedding_groups"] == 1
    assert summary["embedded_chunks"] == 3
    assert all(summary[k] >= 0 for k in ["lookup_seconds","preparation_seconds","write_seconds","embedding_seconds"])


@pytest.mark.integration
def test_cross_document_resume_embeds_only_missing_documents(store):
    s,manifest=store
    existing=Document("existing","Already stored")
    s.ingest(existing,manifest,FakeEmbedder())
    calls=[]
    class RecordingEmbedder(FakeEmbedder):
        def embed_batch(self,texts,*,batch_size,progress=None):
            calls.append(list(texts))
            return super().embed_batch(texts,batch_size=batch_size,progress=progress)
    docs=[Document("new-a","New A"),existing,Document("new-b","New B")]
    assert list(s.ingest_many(docs,manifest,RecordingEmbedder())) == ["inserted","unchanged","inserted"]
    assert calls == [["New A","New B"]]
    calls.clear()
    assert list(s.ingest_many(docs,manifest,RecordingEmbedder(),batch_size=1)) == ["unchanged"]*3
    assert calls == []


@pytest.mark.integration
def test_embedding_group_failure_keeps_previous_groups_committed(store):
    s,manifest=store
    docs=[Document(str(i),f"Document {i}") for i in range(4)]
    class FailSecondGroup(FakeEmbedder):
        calls=0
        def embed_batch(self,texts,*,batch_size,progress=None):
            self.calls+=1
            if self.calls == 2:
                raise ValueError("later embedding group failed")
            return super().embed_batch(texts,batch_size=batch_size)
    results=[]
    with pytest.raises(ValueError,match="later embedding group failed"):
        for result in s.ingest_many(docs,manifest,FailSecondGroup(),document_batch_size=2):
            results.append(result)
    assert results == ["inserted","inserted"]
    assert [r["doc_id"] for r in s.conn.execute("SELECT doc_id FROM documents ORDER BY doc_id")] == ["0","1"]
    with pytest.raises(ValueError,match="incomplete"):
        s.search([1,0,0],manifest)
    assert list(s.ingest_many(docs,manifest,FakeEmbedder())) == ["unchanged","unchanged","inserted","inserted"]


@pytest.mark.integration
def test_write_failure_rolls_back_only_failed_document_then_can_resume(store):
    s,manifest=store
    docs=[Document("a","valid"),Document("b","invalid count")]
    class BadTokenCount(FakeEmbedder):
        def embed(self,text):
            return Embedding([1,0,0],5 if text == "valid" else 0,text_hash(text))
    results=[]
    with pytest.raises(psycopg.Error):
        for result in s.ingest_many(docs,manifest,BadTokenCount()):
            results.append(result)
    assert results == ["inserted"]
    assert [r["doc_id"] for r in s.conn.execute("SELECT doc_id FROM documents")] == ["a"]
    assert list(s.ingest_many(docs,manifest,FakeEmbedder())) == ["unchanged","inserted"]


@pytest.mark.integration
def test_document_group_size_is_bounded_and_flushes_partial_last_group(store):
    s,manifest=store
    calls=[]
    class RecordingEmbedder(FakeEmbedder):
        def embed_batch(self,texts,*,batch_size,progress=None):
            calls.append(len(texts))
            return super().embed_batch(texts,batch_size=batch_size)
    docs=(Document(str(i),f"Short document {i}") for i in range(5))
    assert list(s.ingest_many(docs,manifest,RecordingEmbedder(),document_batch_size=2)) == ["inserted"]*5
    assert calls == [2,2,1]


@pytest.mark.integration
def test_changed_existing_document_is_rejected_before_embedding_new_group(store):
    s,manifest=store
    s.ingest(Document("existing","Original"),manifest,FakeEmbedder())
    class UnexpectedEmbedder:
        def embed_batch(self,*args,**kwargs):
            pytest.fail("No embedding request should be sent for a conflicting group")
    with pytest.raises(ValueError,match="different source"):
        list(s.ingest_many([Document("new","New"),Document("existing","Changed")],
                           manifest,UnexpectedEmbedder()))
    assert s.conn.execute("SELECT count(*) AS n FROM documents").fetchone()["n"] == 1


@pytest.mark.integration
@pytest.mark.parametrize("count_offset", [0, 1])
def test_real_client_sends_cross_document_requests_and_stores_matching_results(store, count_offset):
    from types import SimpleNamespace
    import httpx
    import json
    from wipro.config import Config
    from wipro.embedding import OllamaEmbedder
    s,manifest=store
    requests=[]
    def handle(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200,json={"models":[{"name":"fake","digest":"test"}]})
        if request.url.path == "/api/version":
            return httpx.Response(200,json={"version":"test"})
        data=json.loads(request.content)
        requests.append(data)
        inputs = data["input"] if isinstance(data["input"], list) else [data["input"]]
        return httpx.Response(200,json={
            "embeddings":[[len(text),1,0] for text in inputs],
            "prompt_eval_count":sum(map(len,inputs)) + count_offset,
        })
    tokenizer=SimpleNamespace(
        no_truncation=lambda:None,no_padding=lambda:None,
        encode=lambda text,**kwargs:SimpleNamespace(ids=list(range(len(text)))),
    )
    config=Config("http://localhost","fake","test","unused.json",2048,True,"d:","q:")
    client=httpx.Client(base_url=config.ollama_url,transport=httpx.MockTransport(handle))
    embedder=OllamaEmbedder(config,client,tokenizer)
    docs=[Document(str(i),"x"*(i+1)) for i in range(5)]
    stats=IngestStats()
    try:
        assert list(s.ingest_many(docs,manifest,embedder,batch_size=3,stats=stats)) == ["inserted"]*5
    finally:
        embedder.close()
    batches = [r["input"] for r in requests if isinstance(r["input"], list)]
    assert batches == [["d:x","d:xx","d:xxx"],["d:xxxx","d:xxxxx"]]
    assert all(r["truncate"] is False for r in requests)
    assert stats.embedding_requests == len(requests) == (7 if count_offset else 2)
    rows=s.conn.execute("SELECT embedding::text AS vector,embedding_input_sha256,model_token_count "
                        "FROM chunks ORDER BY doc_id").fetchall()
    assert [json.loads(r["vector"]) for r in rows] == [[i+3,1,0] for i in range(5)]
    assert [r["embedding_input_sha256"] for r in rows] == [text_hash("d:"+doc.text) for doc in docs]
    assert [r["model_token_count"] for r in rows] == [i+3+count_offset for i in range(5)]


@pytest.mark.integration
def test_resume_checks_complete_existing_chunk_set_before_sending_new_group(store):
    s,manifest=store
    s.ingest(Document("existing"," hello"*901),manifest,FakeEmbedder())
    s.conn.execute("DELETE FROM chunks WHERE doc_id='existing' AND chunk_index=1")
    class UnexpectedEmbedder:
        def embed_batch(self,*args,**kwargs):
            pytest.fail("Incomplete existing sources must be detected before embedding")
    with pytest.raises(ValueError,match="incomplete/different chunk set"):
        list(s.ingest_many([Document("new","New"),Document("existing"," hello"*901)],
                           manifest,UnexpectedEmbedder()))


@pytest.fixture
def bm25_store(store):
    s,manifest = store
    if not s.conn.execute("SELECT 1 FROM pg_available_extensions WHERE name='pg_search'").fetchone():
        pytest.skip("pg_search is not available in the test database.")
    class LexicalEmbedder(FakeEmbedder):
        def embed(self,text):
            return Embedding({"Alpha beta gamma":[1,0,0],"Weekly sync notes":[0,1,0],
                              "Invoice ACME-42 is overdue":[-1,0,0]}[text],5,text_hash(text))
    for doc_id,text in [("vec","Alpha beta gamma"),("mid","Weekly sync notes"),
                        ("lex","Invoice ACME-42 is overdue")]:
        s.ingest(Document(doc_id,text),manifest,LexicalEmbedder())
    s.finish_corpus()
    return s,manifest


@pytest.mark.integration
def test_bm25_requires_initialization_and_pins_configuration(bm25_store):
    s,manifest = bm25_store
    with pytest.raises(ValueError,match="init-bm25"):
        s.search_bm25("invoice",manifest)
    built = s.initialize_bm25(Path("database/bm25.sql"),manifest)
    assert built["corpus_sha256"] == "test-corpus"
    assert "unicode_words" in built["index_definition"]
    with pytest.raises(ValueError,match="already initialized"):
        s.initialize_bm25(Path("database/bm25.sql"),manifest)
    hits,config = s.search_bm25("overdue invoices",manifest)
    assert [h["doc_id"] for h in hits] == ["lex"]
    assert hits[0]["bm25_score"] > 0
    assert config["engine"] == "pg_search" and config["extension_version"]
    s.conn.execute("DROP INDEX chunks_bm25_idx")
    with pytest.raises(ValueError,match="missing"):
        s.search_bm25("invoice",manifest)


@pytest.mark.integration
def test_bm25_rejects_unfinished_corpus(store):
    s,manifest = store
    with pytest.raises(ValueError,match="incomplete"):
        s.initialize_bm25(Path("database/bm25.sql"),manifest)


@pytest.mark.integration
def test_hybrid_rrf_combines_vector_and_lexical_rankings(bm25_store):
    s,manifest = bm25_store
    s.initialize_bm25(Path("database/bm25.sql"),manifest)
    hits,details = s.search_hybrid([1,0,0],"ACME-42 invoice",manifest)
    assert [h["doc_id"] for h in hits] == ["lex","vec","mid"]
    assert hits[0]["vector_rank"] == 3 and hits[0]["bm25_rank"] == 1
    assert hits[0]["rrf_score"] == pytest.approx(1/63 + 1/61)
    assert hits[1]["bm25_rank"] is None and hits[1]["bm25_score"] is None
    assert hits[1]["cosine_similarity"] == pytest.approx(1)
    assert [c["doc_id"] for c in details["candidates"]["vector"]] == ["vec","mid","lex"]
    assert [c["doc_id"] for c in details["candidates"]["bm25"]] == ["lex"]
    assert set(details["timings"]) == {"vector_seconds","bm25_seconds","fusion_seconds"}
    # V1 is unaffected by the BM25 index.
    assert [h["doc_id"] for h in s.search([1,0,0],manifest)] == ["vec","mid","lex"]
    # A query of stopwords only yields no lexical candidates; fusion falls back to vector order.
    hits,details = s.search_hybrid([1,0,0],"the of and",manifest)
    assert details["candidates"]["bm25"] == []
    assert [h["doc_id"] for h in hits] == ["vec","mid","lex"]


@pytest.mark.integration
def test_corpus_extension_adds_documents_and_keeps_base(store):
    s, manifest = store
    s.ingest(Document("base", "Original"), manifest, FakeEmbedder())
    with pytest.raises(ValueError, match="finished base import"):
        s.begin_corpus(manifest, "extension", extend=True)
    s.finish_corpus()
    with pytest.raises(ValueError, match="base corpus"):
        s.begin_corpus(manifest, "test-corpus", extend=True)
    s.begin_corpus(manifest, "extension", extend=True)
    with pytest.raises(ValueError, match="incomplete"):
        s.search([1, 0, 0], manifest)
    assert s.ingest(Document("wipro_new", "Added"), manifest, FakeEmbedder()) == "inserted"
    with pytest.raises(ValueError):
        s.ingest(Document("base", "Changed"), manifest, FakeEmbedder())
    s.finish_corpus()
    row = s.conn.execute("SELECT * FROM v1_manifest").fetchone()
    assert row["corpus_sha256"] == "test-corpus"
    assert row["corpus_extensions"] == [{"sha256": "extension", "status": "complete"}]
    assert {h["doc_id"] for h in s.search([1, 0, 0], manifest)} == {"base", "wipro_new"}
    s.begin_corpus(manifest, "extension", extend=True)  # retry of the same extension is allowed
    s.finish_corpus()
    assert len(s.conn.execute("SELECT corpus_extensions FROM v1_manifest").fetchone()["corpus_extensions"]) == 1


@pytest.mark.integration
def test_interrupted_corpus_extension_resumes_and_blocks_other_imports(store):
    s, manifest = store
    s.ingest(Document("base", "Original"), manifest, FakeEmbedder())
    s.finish_corpus()
    s.begin_corpus(manifest, "extension", extend=True)
    s.ingest(Document("wipro_half", "Added"), manifest, FakeEmbedder())
    # Interrupted here: no finish_corpus. A base re-import must not mark the half extension complete.
    with pytest.raises(ValueError, match="extension is unfinished|unfinished; resume it with --extend"):
        s.begin_corpus(manifest, "test-corpus")
    with pytest.raises(ValueError, match="unfinished; resume it first"):
        s.begin_corpus(manifest, "other-extension", extend=True)
    row = s.conn.execute("SELECT * FROM v1_manifest").fetchone()
    assert row["corpus_ready"] is False
    assert row["corpus_extensions"] == [{"sha256": "extension", "status": "importing"}]
    s.begin_corpus(manifest, "extension", extend=True)  # resume
    assert s.ingest(Document("wipro_half", "Added"), manifest, FakeEmbedder()) != "inserted"
    s.ingest(Document("wipro_rest", "Added too"), manifest, FakeEmbedder())
    s.finish_corpus()
    row = s.conn.execute("SELECT * FROM v1_manifest").fetchone()
    assert row["corpus_ready"] is True
    assert row["corpus_extensions"] == [{"sha256": "extension", "status": "complete"}]
    assert {h["doc_id"] for h in s.search([1, 0, 0], manifest)} == {"base", "wipro_half", "wipro_rest"}
    s.begin_corpus(manifest, "test-corpus")  # base re-import is allowed again once nothing is pending
    s.finish_corpus()


@pytest.mark.integration
def test_project_attributes_fills_typed_columns_from_confirmed_values_only(store):
    from psycopg.types.json import Jsonb
    s, manifest = store
    for doc_id in ('typed', 'empty'):
        s.ingest(Document(doc_id, 'Original ' + doc_id), manifest, FakeEmbedder())
    s.finish_corpus()
    candidates = [{'field': 'document_type', 'normalized_value': 'invoice', 'status': 'confirmed',
                   'validation': {'rule': 'document-category-v1'}},
                  {'field': 'document_version', 'normalized_value': '2', 'status': 'candidate'},
                  {'field': 'effective_date', 'normalized_value': '2026-01-01', 'status': 'confirmed'},
                  {'field': 'expiration_date', 'normalized_value': '2026-12-31', 'status': 'confirmed'}]
    s.conn.execute("UPDATE documents SET extraction_candidates=%s WHERE doc_id='typed'", (Jsonb(candidates),))
    dry = s.project_attributes(dry_run=True)
    assert (dry['updated'], dry['unchanged'], dry['dry_run']) == (1, 1, True)
    assert s.conn.execute("SELECT document_type FROM documents WHERE doc_id='typed'").fetchone()['document_type'] is None
    assert s.project_attributes()['updated'] == 1
    row = s.conn.execute("SELECT * FROM documents WHERE doc_id='typed'").fetchone()
    assert (row['document_type'], row['document_version'], str(row['valid_from']), str(row['valid_to']),
            row['validity_status']) == ('invoice', None, '2026-01-01', '2027-01-01', 'confirmed')
    assert row['document_form'] is None   # test documents carry no source_type
    assert s.project_attributes()['unchanged'] == 2
