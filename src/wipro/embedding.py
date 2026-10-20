"""Local Ollama client, adapted from public_arm's OllamaEmbedder.

Single-input requests deliberately retain per-input runtime token counts.
"""
from dataclasses import dataclass
import math

import httpx
from tokenizers import Tokenizer

from .config import Config, text_hash


@dataclass(frozen=True)
class Embedding:
    vector: list[float]
    token_count: int
    input_sha256: str


def validate_vector(vector: list, expected_dim: int | None = None) -> None:
    if not isinstance(vector, list) or not vector:
        raise ValueError("Embedding must be a non-empty vector.")
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in vector):
        raise ValueError("Embedding contains invalid values.")
    if not any(x != 0 for x in vector):
        raise ValueError("Zero vectors cannot be used with cosine distance.")
    if expected_dim is not None and len(vector) != expected_dim:
        raise ValueError(f"Embedding dimension changed: {len(vector)} != {expected_dim}")


class OllamaEmbedder:
    def __init__(self, config: Config, client=None, tokenizer=None):
        self.config = config
        self.client = client or httpx.Client(base_url=config.ollama_url, timeout=300, trust_env=False)
        self.tokenizer = tokenizer or Tokenizer.from_file(config.tokenizer_path)
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        self.dimension: int | None = None

    def close(self):
        self.client.close()

    def check_identity(self) -> dict:
        response = self.client.get("/api/tags")
        response.raise_for_status()
        models = response.json()["models"]
        installed = next((m for m in models if m.get("name") == self.config.model), None)
        if installed is None or installed.get("digest") != self.config.model_digest:
            raise ValueError("Installed model does not match the pinned model name and digest.")
        response = self.client.get("/api/version")
        response.raise_for_status()
        return {"ollama_version": response.json()["version"]}

    def embed(self, text: str, *, query: bool = False) -> Embedding:
        if not text:
            raise ValueError("Embedding input must not be empty.")
        self.check_identity()
        formatted = (self.config.query_prefix if query else self.config.document_prefix) + text
        count = len(self.tokenizer.encode(
            formatted, add_special_tokens=self.config.add_special_tokens
        ).ids)
        if count > self.config.model_token_limit:
            raise ValueError(f"Model token limit exceeded: {count} > {self.config.model_token_limit}")
        response = self.client.post("/api/embed", json={
            "model": self.config.model, "input": formatted, "truncate": False,
        })
        response.raise_for_status()
        data = response.json()
        if data.get("prompt_eval_count") != count:
            raise ValueError("Local tokenizer and Ollama token counts differ. Check the exact "
                             "tokenizer revision, special tokens and runtime formatting.")
        vectors = data.get("embeddings", [])
        if len(vectors) != 1:
            raise ValueError("Ollama returned an unexpected embedding count.")
        validate_vector(vectors[0], self.dimension)
        self.dimension = len(vectors[0])
        self.check_identity()
        return Embedding(vectors[0], count, text_hash(formatted))

    def preflight(self) -> dict:
        runtime = self.check_identity()
        document = self.embed("WIPRO Modellprüfung: gültiger Vertrag für Zürich.")
        query = self.embed("Welcher Vertrag gilt in Zürich?", query=True)
        return {**runtime, "dimension": len(document.vector),
                "document_probe_tokens": document.token_count, "query_probe_tokens": query.token_count}
