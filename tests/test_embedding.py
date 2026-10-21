from types import SimpleNamespace

import httpx
import pytest

from wipro.config import Config
from wipro.embedding import OllamaEmbedder, validate_vector


class FakeTokenizer:
    def no_truncation(self): pass
    def no_padding(self): pass
    def encode(self, text, add_special_tokens=True):
        return SimpleNamespace(ids=list(range(len(text))))


def make_embedder(response=None, limit=100, digest="pinned"):
    requests = []
    cfg = Config("http://localhost:11434", "embeddinggemma:latest", "pinned",
                 "unused.json", limit, True, "d:", "q:")
    def handle(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200,json={"models":[{"name":cfg.model,"digest":digest}]})
        if request.url.path == "/api/version":
            return httpx.Response(200,json={"version":"test"})
        import json
        data = json.loads(request.content)
        requests.append(data)
        inputs = data["input"] if isinstance(data["input"], list) else [data["input"]]
        if callable(response):
            return response(data)
        return httpx.Response(200, json=response if response is not None else {
            "embeddings":[[float(len(text)),1.0,0.0] for text in inputs],
            "prompt_eval_count":sum(len(text) for text in inputs)})
    client = httpx.Client(base_url=cfg.ollama_url,transport=httpx.MockTransport(handle))
    return OllamaEmbedder(cfg,client,FakeTokenizer()), requests


def test_prefixes_no_truncation_and_measured_dimension():
    e, requests = make_embedder()
    assert len(e.embed("Text").vector) == 3
    e.embed("Query",query=True)
    assert requests == [
        {"model":"embeddinggemma:latest","input":"d:Text","truncate":False},
        {"model":"embeddinggemma:latest","input":"q:Query","truncate":False},
    ]
    assert e.dimension == 3


def test_limit_includes_prefix_and_prevents_model_call():
    e, requests = make_embedder(limit=5)
    with pytest.raises(ValueError,match="limit"):
        e.embed("Text")
    assert not requests


@pytest.mark.parametrize("response", [
    {"embeddings":[[1,0]],"prompt_eval_count":1},
    {"embeddings":[],"prompt_eval_count":6},
    {"embeddings":[[0,0]],"prompt_eval_count":6},
])
def test_invalid_response_is_rejected(response):
    e,_ = make_embedder(response=response)
    with pytest.raises(ValueError): e.embed("Text")


def test_model_digest_must_match():
    e, requests = make_embedder(digest="changed")
    with pytest.raises(ValueError,match="digest"): e.embed("Text")
    assert not requests


@pytest.mark.parametrize("vector", [[], [0,0], [float("nan"),1], [float("inf"),1], [True,1]])
def test_invalid_vectors(vector):
    with pytest.raises(ValueError): validate_vector(vector,2)


def test_dimension_checked_for_queries_too():
    e,_ = make_embedder()
    e.dimension = 768
    with pytest.raises(ValueError,match="dimension"): e.embed("Query",query=True)


def test_batch_sizes_order_per_input_provenance_and_total_count():
    from wipro.config import text_hash
    e,requests=make_embedder()
    texts=["a","bb","ccc","dddd","eeeee"]
    embeddings=e.embed_batch(texts,batch_size=2)
    assert [r["input"] for r in requests] == [["d:a","d:bb"],["d:ccc","d:dddd"],["d:eeeee"]]
    assert all(r["truncate"] is False for r in requests)
    assert [result.vector[0] for result in embeddings] == [3,4,5,6,7]
    assert [result.token_count for result in embeddings] == [3,4,5,6,7]
    assert [result.input_sha256 for result in embeddings] == [text_hash("d:"+text) for text in texts]


def test_all_inputs_are_validated_before_first_batch_request():
    e,requests=make_embedder(limit=5)
    with pytest.raises(ValueError,match="limit"):
        e.embed_batch(["a","bb","Too long"],batch_size=2)
    assert requests == []


@pytest.mark.parametrize("size",[0,-1,1.5,True])
def test_invalid_batch_size(size):
    e,requests=make_embedder()
    with pytest.raises(ValueError,match="positive integer"):
        e.embed_batch(["text"],batch_size=size)
    assert requests == []


def test_empty_batch_makes_no_model_request():
    e,requests=make_embedder()
    assert e.embed_batch([]) == []
    assert requests == []


def test_query_batch_preserves_query_prefix():
    e,requests=make_embedder()
    e.embed_batch(["one","two"],query=True)
    assert requests[0]["input"] == ["q:one","q:two"]


@pytest.mark.parametrize("response",[
    {"embeddings":[[1,0],[1,0]],"prompt_eval_count":3},
    {"embeddings":[[1,0]],"prompt_eval_count":7},
    {"embeddings":[[1,0],[1,0,0]],"prompt_eval_count":7},
    {"embeddings":[[1,0],[0,0]],"prompt_eval_count":7},
])
def test_invalid_batch_response_never_returns_partial_results(response):
    e,_=make_embedder(response=response)
    with pytest.raises(ValueError): e.embed_batch(["a","bb"])
    assert e.dimension is None


def test_dimension_is_stable_across_multiple_batches():
    e,_=make_embedder()
    e.dimension=768
    with pytest.raises(ValueError,match="dimension"):
        e.embed_batch(["a","bb"],batch_size=1)


def test_ingest_cli_rejects_invalid_batch_size_before_loading_config(monkeypatch):
    from wipro.cli import main
    monkeypatch.setattr("sys.argv",["wipro","ingest","corpus.jsonl","--batch-size","0"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2


def test_later_batch_failure_is_not_returned_as_partial_success():
    calls=0
    def response(data):
        nonlocal calls
        calls += 1
        if calls == 2:
            return httpx.Response(500,json={"error":"out of memory"})
        return httpx.Response(200,json={"embeddings":[[1,0,0] for _ in data["input"]],
                                        "prompt_eval_count":sum(map(len,data["input"]))})
    e,requests=make_embedder(response=response)
    with pytest.raises(httpx.HTTPStatusError):
        e.embed_batch(["a","bb","ccc"],batch_size=2)
    assert len(requests) == 2


def test_batch_progress_reports_completed_chunks_only_after_valid_response():
    e,_=make_embedder()
    messages=[]
    e.embed_batch(["a","bb","ccc"],batch_size=2,progress=messages.append)
    assert "Batch 1/2" in messages[0] and "0/3" in messages[0]
    assert "2/3" in messages[1]
    assert "Batch 2/2" in messages[2]
    assert "3/3" in messages[-1]
    e,_=make_embedder(response={"embeddings":[],"prompt_eval_count":7})
    failed=[]
    with pytest.raises(ValueError):
        e.embed_batch(["a","bb"],progress=failed.append)
    assert len(failed) == 1
    assert "0/2" in failed[0]
