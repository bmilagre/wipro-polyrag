"""Local Ollama client, adapted from public_arm's OllamaEmbedder.

Every input is checked locally; mismatching batches are verified individually without truncation.
"""
from dataclasses import dataclass
import logging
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


class TokenCountMismatch(ValueError):
    def __init__(self, inputs, reported):
        self.details = {"local_tokens": sum(count for _, count in inputs),
                        "ollama_tokens": reported, "inputs": len(inputs),
                        "first_input_sha256": text_hash(inputs[0][0])}
        super().__init__(f"Local tokenizer and Ollama token counts differ: {self.details}")


class OllamaEmbedder:
    def __init__(self, config: Config, client=None, tokenizer=None):
        self.config = config
        self.client = client or httpx.Client(base_url=config.ollama_url, timeout=300, trust_env=False)
        self.tokenizer = tokenizer or Tokenizer.from_file(config.tokenizer_path)
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        self.dimension: int | None = None
        self.request_count = 0
        self.token_diagnostics = {"fallback_batches": 0, "fallback_inputs": 0,
                                  "single_count_differences": 0, "last_mismatch": None}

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

    def _request(self, inputs: list[tuple[str, int]], *, batch: bool, require_matching_tokens: bool = True) -> list[Embedding]:
        if not require_matching_tokens and len(inputs) != 1:
            raise ValueError("Runtime token counts require a single input.")
        self.check_identity()
        texts = [text for text, _ in inputs]
        self.request_count += 1
        response = self.client.post("/api/embed", json={
            "model": self.config.model, "input": texts if batch else texts[0], "truncate": False,
        })
        response.raise_for_status()
        data = response.json()
        reported = data.get("prompt_eval_count")
        if type(reported) is not int or not 0 < reported <= self.config.model_token_limit * len(inputs):
            raise ValueError(f"Invalid Ollama token count: {reported!r}; "
                             f"inputs={len(inputs)}, limit/input={self.config.model_token_limit}")
        vectors = data.get("embeddings", [])
        if not isinstance(vectors, list) or len(vectors) != len(inputs):
            raise ValueError("Ollama returned an unexpected embedding count.")
        dimension = self.dimension
        for vector in vectors:
            validate_vector(vector, dimension)
            if dimension is None:
                dimension = len(vector)
        self.check_identity()
        if require_matching_tokens and reported != sum(count for _, count in inputs):
            raise TokenCountMismatch(inputs, reported)
        self.dimension = dimension
        return [Embedding(vector, count if require_matching_tokens else reported, text_hash(text))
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
            current = inputs[start:start + batch_size]
            try:
                embeddings = self._request(current, batch=True)
            except TokenCountMismatch as mismatch:
                # The batch API reports only an aggregate. Check the affected inputs
                # individually without truncation, using each runtime count for storage.
                diagnostics = self.token_diagnostics
                diagnostics["fallback_batches"] += 1
                diagnostics["last_mismatch"] = dict(mismatch.details)
                message = f"{mismatch}; pruefe betroffenen Batch einzeln (truncate=false)."
                if progress:
                    progress(message)
                else:
                    logging.getLogger(__name__).warning(message)
                embeddings = []
                for index, item in enumerate(current, 1):
                    if progress:
                        progress(f"Tokenabgleich einzeln {index}/{len(current)}")
                    embedding = self._request([item], batch=False, require_matching_tokens=False)[0]
                    diagnostics["fallback_inputs"] += 1
                    diagnostics["single_count_differences"] += int(embedding.token_count != item[1])
                    embeddings.append(embedding)
                diagnostics["last_mismatch"]["single_ollama_tokens"] = sum(e.token_count for e in embeddings)
            result.extend(embeddings)
            if progress:
                progress(f"Embedding: {len(result)}/{len(inputs)} Chunks fertig")
        return result

    def preflight(self) -> dict:
        runtime = self.check_identity()
        document = self.embed("WIPRO Modellprüfung: gültiger Vertrag für Zürich.")
        query = self.embed("Welcher Vertrag gilt in Zürich?", query=True)
        return {**runtime, "dimension": len(document.vector),
                "document_probe_tokens": document.token_count, "query_probe_tokens": query.token_count}
