from datetime import date
import json
import os
from pathlib import Path
import threading
import uuid

import httpx
import pytest

from wipro.api import SearchService, make_server
from wipro.config import digest
from wipro.embedding import Embedding


class FakeStore:
    def __init__(self):
        self.docs = {
            "wipro_doc_1": {
                "doc_id": "wipro_doc_1",
                "logical_doc_id": "wipro_doc_1",
                "title": "Fjordhall CSA",
                "document_form": "file",
                "document_type": "colocation_agreement",
                "document_identifier": "FJH-CSA-2026-0007",
                "document_version": "1.0",
                "valid_from": date(2026, 1, 1),
                "valid_to": date(2027, 1, 1),
                "validity_status": "confirmed",
                "source_uri": "drive://fjh-csa",
                "source_metadata": {"source_type": "drive"},
                "attributes": {"values": {"document_identifier": "FJH-CSA-2026-0007"}},
                "extraction_candidates": [
                    {
                        "field": "customer_name",
                        "normalized_value": "Redwood Inference, Inc.",
                        "raw_value": "Redwood Inference, Inc.",
                        "role": "customer",
                        "evidence_text": "Customer: Redwood Inference, Inc.",
                        "status": "confirmed",
                    },
                    {
                        "field": "product_name",
                        "normalized_value": "noise",
                        "raw_value": "noise",
                        "status": "rejected",
                    },
                ],
                "original_text": "Colocation Services Agreement FJH-CSA-2026-0007",
            }
        }
        self.list_calls = []

    def search(self, vector, manifest):
        return [{"chunk_id": "c-v1", "doc_id": "wipro_doc_1", "chunk_text": "V1 chunk", "cosine_similarity": 0.9}]

    def search_bm25(self, query, manifest):
        return [{"chunk_id": "c-bm25", "doc_id": "wipro_doc_1", "chunk_text": "BM25 chunk", "bm25_score": 4.2}], {
            "k1": 1.2
        }

    def search_hybrid(self, vector, query, manifest):
        return [{"chunk_id": "c-v2", "doc_id": "wipro_doc_1", "chunk_text": "V2 chunk", "rrf_score": 0.03}], {
            "retrieval_config": {"k1": 1.2},
            "candidates": {"vector": [], "bm25": []},
            "timings": {"vector_seconds": 0.01},
        }

    def get_document(self, doc_id, *, include_text=True):
        row = self.docs.get(doc_id)
        if row is None:
            return None
        copy = {**row, "extraction_candidates": list(row["extraction_candidates"])}
        if not include_text:
            text = copy.pop("original_text")
            copy["text_length"] = len(text)
        return copy

    def list_documents(self, **kwargs):
        self.list_calls.append(kwargs)
        return {
            "documents": [
                {
                    "doc_id": "wipro_doc_1",
                    "logical_doc_id": "wipro_doc_1",
                    "title": "Fjordhall CSA",
                    "document_form": "file",
                    "document_type": "colocation_agreement",
                    "document_identifier": "FJH-CSA-2026-0007",
                    "document_version": "1.0",
                    "valid_from": date(2026, 1, 1),
                    "valid_to": date(2027, 1, 1),
                    "validity_status": "confirmed",
                    "source_uri": "drive://fjh-csa",
                    "attributes": {"values": {"document_identifier": "FJH-CSA-2026-0007"}},
                }
            ],
            "total": 1,
            "limit": kwargs["limit"],
            "offset": kwargs["offset"],
        }


class FakeEmbedder:
    def embed(self, text, query=False):
        return Embedding([1.0, 0.0], 3, "embeddinggemma")


class FakeV3:
    def __init__(self, *, graph=None, error=None):
        self.graph = graph
        self.error = error
        self.facts = None
        self.calls = []

    def retrieve(self, query, as_of, embedder, manifest):
        self.calls.append((query, as_of))
        if self.error is not None:
            raise self.error
        return (
            [{"chunk_id": "c-v3", "doc_id": "wipro_doc_1", "chunk_text": "V3 chunk", "source": "graph"}],
            {
                "retrieval_config_id": "cfg-v3",
                "timings": {"interpretation_seconds": 0.1, "vector_seconds": 0.02},
                "v3": {
                    "interpretation": {"intent": "valid_value", "sought_fact": "racks", "validity": {"start": "2026-05-07"}},
                    "organizations": ["Fjordhall Data Centers AS"],
                    "candidates": 1,
                    "hits_by_source": {"graph": 1},
                    "exclusions": {"count": 2, "by_reason": {"interval": 2}, "documents": {"old_1": ["interval"]}},
                    "fallback": [],
                },
                **({"version_facts": self.facts} if self.facts is not None else {}),
            },
        )


class FakeAnswerer:
    def __init__(self):
        self.calls = []
        self.facts = []

    def answer(self, query, as_of, hits, facts=None):
        self.calls.append((query, as_of, [h["chunk_id"] for h in hits]))
        self.facts.append(facts)
        return {"answer": "42 racks [S1]", "cited": ["S1"], "invalid_citations": [], "without_citation": False}


class FakeGraphReader:
    def __init__(self, *, fail=False):
        self.fail = fail

    def neighbors(self, nodes, types):
        if self.fail:
            raise ValueError("AGE is not installed")
        return [{"type": "DESCRIBES", "edge_id": "e1", "other": "c1", "other_kind": "Contract"}]

    def version_edges(self, doc_ids):
        if self.fail:
            raise ValueError("AGE is not installed")
        return [{"type": "AMENDS", "edge_id": "e2", "source_doc_id": "wipro_doc_2", "target_doc_id": doc_ids[0]}]


@pytest.fixture
def api_client():
    store = FakeStore()
    v3 = FakeV3(graph=FakeGraphReader())
    answerer = FakeAnswerer()
    manifest = {"model": "embeddinggemma", "dimension": 2}
    lazy_calls = {"v3": 0, "answerer": 0}

    def v3_factory():
        lazy_calls["v3"] += 1
        return v3

    def answerer_factory():
        lazy_calls["answerer"] += 1
        return answerer

    service = SearchService(
        store,
        FakeEmbedder(),
        manifest,
        v3_factory=v3_factory,
        answerer_factory=answerer_factory,
        graph_reader=FakeGraphReader(),
        slm_model="gemma4:e4b",
        answer_model="gemma4:e4b",
    )
    server = make_server(service, host="127.0.0.1", port=0)
    host, port = server.server_address[:2]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with httpx.Client(base_url=f"http://{host}:{port}", timeout=5.0) as client:
            yield client, store, v3, answerer, manifest, lazy_calls, service
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_health_and_openapi_endpoints(api_client):
    client, _, _, _, manifest, _, _ = api_client
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["config_id"] == digest(manifest)
    assert body["variants"] == ["v1", "v2", "bm25", "v3"]
    assert body["v3_available"] and body["answer_available"]

    root = client.get("/")
    assert root.status_code == 200 and root.json() == body

    spec = client.get("/openapi.json")
    assert spec.status_code == 200
    assert set(spec.json()["paths"]) == {"/health", "/search", "/documents", "/documents/{doc_id}"}


def test_search_v3_lazy_init_summary_details_and_answer(api_client):
    client, _, v3, answerer, _, lazy_calls, _ = api_client
    res = client.post("/search", json={"query": "Current racks?", "as_of": "2026-05-07", "answer": True})
    assert res.status_code == 200
    data = res.json()
    assert data["variant"] == "v3"
    assert data["as_of"] == "2026-05-07"
    assert data["hits"][0]["chunk_id"] == "c-v3"
    assert data["v3_summary"]["exclusions"] == {"count": 2, "by_reason": {"interval": 2}}
    assert "v3" not in data
    assert data["answer"]["answer"] == "42 racks [S1]"
    assert v3.calls == [("Current racks?", "2026-05-07")]
    assert answerer.calls == [("Current racks?", "2026-05-07", ["c-v3"])]
    assert answerer.facts == [None]
    assert lazy_calls == {"v3": 1, "answerer": 1}

    # Cached instances are reused; include_details exposes full V3 log.
    res2 = client.post("/search", json={"query": "Current racks?", "include_details": True})
    assert res2.status_code == 200
    assert res2.json()["v3"]["exclusions"]["documents"] == {"old_1": ["interval"]}
    assert lazy_calls == {"v3": 1, "answerer": 1}


def test_search_answer_receives_version_facts_like_cli(api_client):
    # serve --version-context: V3-G returns version facts; they must reach the answerer as in the CLI.
    client, _, v3, answerer, _, _, _ = api_client
    v3.facts = ["wipro_doc_2 amends wipro_doc_1 (valid from 2026-05-01)."]
    res = client.post("/search", json={"query": "Current racks?", "answer": True})
    assert res.status_code == 200
    assert answerer.facts == [["wipro_doc_2 amends wipro_doc_1 (valid from 2026-05-01)."]]


@pytest.mark.parametrize("variant,chunk_id", [("v1", "c-v1"), ("v2", "c-v2"), ("bm25", "c-bm25")])
def test_search_supports_baseline_variants(api_client, variant, chunk_id):
    client, _, _, _, _, lazy_calls, _ = api_client
    res = client.post("/search", json={"query": "maintenance window", "variant": variant})
    assert res.status_code == 200
    assert res.json()["hits"][0]["chunk_id"] == chunk_id
    assert lazy_calls == {"v3": 0, "answerer": 0}


def test_search_validation_and_error_responses(api_client):
    client, _, _, _, _, _, service = api_client
    assert client.post("/search", json={"query": "   "}).status_code == 400
    assert client.post("/search", json={"query": "ok", "variant": "v4"}).status_code == 400
    assert client.post("/search", json={"query": "ok", "as_of": "07.05.2026"}).status_code == 400
    assert client.post("/search", json={"query": "ok", "answer": "yes"}).status_code == 400
    assert client.post("/search", content=b"{not-json", headers={"Content-Type": "application/json"}).status_code == 400
    assert client.get("/search").status_code == 405
    assert client.get("/unknown").status_code == 404

    service._answerer = None
    service._answerer_factory = None
    res = client.post("/search", json={"query": "ok", "variant": "v1", "answer": True})
    assert res.status_code == 400

    service._v3 = FakeV3(error=httpx.ConnectError("connection refused"))
    res = client.post("/search", json={"query": "ok", "variant": "v3"})
    assert res.status_code == 503


def test_get_document_returns_structured_record_graph_and_handles_missing_age(api_client):
    client, _, _, _, _, _, service = api_client
    res = client.get("/documents/wipro_doc_1")
    assert res.status_code == 200
    doc = res.json()
    assert doc["doc_id"] == "wipro_doc_1"
    assert doc["valid_from"] == "2026-01-01"
    assert doc["original_text"].startswith("Colocation Services Agreement")
    assert [c["field"] for c in doc["confirmed_attributes"]] == ["customer_name"]
    assert "extraction_candidates" not in doc
    assert doc["graph"]["available"] is True
    assert doc["graph"]["version_edges"][0]["type"] == "AMENDS"

    compact = client.get("/documents/wipro_doc_1?include_text=false&include_candidates=true")
    assert compact.status_code == 200
    compact_doc = compact.json()
    assert "original_text" not in compact_doc and compact_doc["text_length"] > 0
    assert len(compact_doc["extraction_candidates"]) == 2

    service._graph_reader = FakeGraphReader(fail=True)
    no_age = client.get("/documents/wipro_doc_1")
    assert no_age.status_code == 200
    assert no_age.json()["graph"]["available"] is False

    assert client.get("/documents/missing").status_code == 404
    assert client.get("/documents/a/b").status_code == 404


def test_list_documents_passes_validated_filters(api_client):
    client, store, _, _, _, _, _ = api_client
    res = client.get(
        "/documents?document_type=colocation_agreement&customer=Redwood%20Inference,%20Inc."
        "&valid_on=2026-05-07&limit=10&offset=5"
    )
    assert res.status_code == 200
    payload = res.json()
    assert payload["total"] == 1 and payload["documents"][0]["valid_to"] == "2027-01-01"
    assert store.list_calls[-1] == {
        "document_type": "colocation_agreement",
        "customer": "Redwood Inference, Inc.",
        "valid_on": date(2026, 5, 7),
        "limit": 10,
        "offset": 5,
    }
    assert client.get("/documents?valid_on=bad").status_code == 400
    assert client.get("/documents?limit=0").status_code == 400
    assert client.get("/documents?limit=101").status_code == 400


@pytest.mark.integration
def test_store_document_read_and_filter_against_postgres():
    dsn = os.environ.get("WIPRO_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set WIPRO_TEST_DATABASE_URL to a disposable database.")
    from wipro.config import text_hash
    from wipro.store import Store

    schema_name = "test_" + uuid.uuid4().hex
    store = Store(dsn)
    store.conn.execute(f'CREATE SCHEMA "{schema_name}"')
    store.conn.execute(f'SET search_path TO "{schema_name}", public')
    manifest = {"dimension": 2, "model": "fake", "model_digest": "test", "chunking": {"version": "test"}}
    store.initialize(Path("database/schema.sql"), manifest)
    try:
        for doc_id, doc_type, valid, customer in (
            ("d-active", "colocation_agreement", (date(2026, 1, 1), date(2027, 1, 1)), "Redwood Inference, Inc."),
            ("d-expired", "colocation_agreement", (date(2025, 1, 1), date(2026, 1, 1)), "Redwood Inference, Inc."),
            ("d-other", "invoice", (date(2026, 1, 1), date(2027, 1, 1)), "Other Corp"),
        ):
            text = f"text of {doc_id}"
            cands = [{"field": "customer_name", "status": "confirmed", "normalized_value": customer}]
            store.conn.execute(
                "INSERT INTO documents (doc_id, logical_doc_id, title, document_form, document_type, "
                "original_text, original_text_sha256, valid_from, valid_to, validity_status, extraction_candidates) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (doc_id, doc_id, f"Title {doc_id}", "file", doc_type, text, text_hash(text),
                 valid[0], valid[1], "confirmed", json.dumps(cands)),
            )
        doc = store.get_document("d-active")
        assert doc["doc_id"] == "d-active" and doc["original_text"] == "text of d-active"
        assert store.get_document("missing") is None

        filtered = store.list_documents(
            document_type="colocation_agreement",
            customer="Redwood Inference, Inc.",
            valid_on=date(2026, 5, 7),
        )
        assert [row["doc_id"] for row in filtered["documents"]] == ["d-active"]
        assert filtered["total"] == 1
    finally:
        store.conn.execute("SET search_path TO public")
        store.conn.execute(f'DROP SCHEMA "{schema_name}" CASCADE')
        store.close()
