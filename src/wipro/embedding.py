"""Local Ollama client, adapted from public_arm's OllamaEmbedder.

Every input is checked locally; batch responses validate the total token count.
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


DEFAULT_BATCH_SIZE = 32


def validate_batch_size(batch_size: int) -> None:
    if type(batch_size) is not int or batch_size <= 0:
        raise ValueError("batch_size must be a positive integer.")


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

    def _prepare(self, text: str, *, query: bool) -> tuple[str, int]:
        if not isinstance(text, str) or not text:
            raise ValueError("Embedding input must not be empty.")
        formatted = (self.config.query_prefix if query else self.config.document_prefix) + text
        count = len(self.tokenizer.encode(
            formatted, add_special_tokens=self.config.add_special_tokens
        ).ids)
        if count > self.config.model_token_limit:
            raise ValueError(f"Model token limit exceeded: {count} > {self.config.model_token_limit}")
        return formatted, count

    def _request(self, inputs: list[tuple[str, int]], *, batch: bool) -> list[Embedding]:
        self.check_identity()
        texts = [text for text, _ in inputs]
        response = self.client.post("/api/embed", json={
            "model": self.config.model, "input": texts if batch else texts[0], "truncate": False,
        })
        response.raise_for_status()
        data = response.json()
        if data.get("prompt_eval_count") != sum(count for _, count in inputs):
            raise ValueError("Local tokenizer and Ollama token counts differ. Check the exact "
                             "tokenizer revision, special tokens and runtime formatting.")
        vectors = data.get("embeddings", [])
        if not isinstance(vectors, list) or len(vectors) != len(inputs):
            raise ValueError("Ollama returned an unexpected embedding count.")
        dimension = self.dimension
        for vector in vectors:
            validate_vector(vector, dimension)
            if dimension is None:
                dimension = len(vector)
        self.check_identity()
        self.dimension = dimension
        return [Embedding(vector, count, text_hash(text))
                for vector, (text, count) in zip(vectors, inputs, strict=True)]

    def embed(self, text: str, *, query: bool = False) -> Embedding:
        return self._request([self._prepare(text, query=query)], batch=False)[0]

    def embed_batch(self, texts: list[str], *, batch_size: int = DEFAULT_BATCH_SIZE,
                    query: bool = False, progress=None) -> list[Embedding]:
        validate_batch_size(batch_size)
        # Validate every input before the first request, including later batches.
        inputs = [self._prepare(text, query=query) for text in texts]
        result = []
        for start in range(0, len(inputs), batch_size):
            if progress:
                progress(f"Embedding Batch {start // batch_size + 1}/"
                         f"{(len(inputs) + batch_size - 1) // batch_size}; "
                         f"{start}/{len(inputs)} Chunks fertig")
            result.extend(self._request(inputs[start:start + batch_size], batch=True))
            if progress:
                progress(f"Embedding: {len(result)}/{len(inputs)} Chunks fertig")
        return result

    def preflight(self) -> dict:
        runtime = self.check_identity()
        document = self.embed("WIPRO Modellprüfung: gültiger Vertrag für Zürich.")
        query = self.embed("Welcher Vertrag gilt in Zürich?", query=True)
        return {**runtime, "dimension": len(document.vector),
                "document_probe_tokens": document.token_count, "query_probe_tokens": query.token_count}
