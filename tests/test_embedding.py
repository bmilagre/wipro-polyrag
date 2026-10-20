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
        return httpx.Response(200, json=response or {
            "embeddings":[[1.0,0.0,0.0]],"prompt_eval_count":len(data["input"])})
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
