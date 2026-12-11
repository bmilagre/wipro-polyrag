from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import tomllib
from urllib.parse import urlparse


def digest(value: object) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def text_hash(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Config:
    ollama_url: str
    model: str
    model_digest: str
    tokenizer_path: str
    model_token_limit: int
    add_special_tokens: bool
    document_prefix: str
    query_prefix: str

    @classmethod
    def load(cls, path: Path) -> "Config":
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        data["tokenizer_path"] = str((path.resolve().parent / data["tokenizer_path"]).resolve())
        cfg = cls(**data)
        parsed = urlparse(cfg.ollama_url)
        if parsed.scheme not in ("http", "https") or parsed.hostname not in (
            "localhost", "127.0.0.1", "::1", "host.docker.internal"
        ):
            raise ValueError("V1 accepts only a local Ollama endpoint.")
        if not cfg.model.startswith("embeddinggemma") or not cfg.model_digest or "REPLACE" in cfg.model_digest:
            raise ValueError("Configure embeddinggemma and its installed model digest first.")
        if type(cfg.model_token_limit) is not int or cfg.model_token_limit <= 0:
            raise ValueError("model_token_limit must be a positive integer.")
        if type(cfg.add_special_tokens) is not bool:
            raise ValueError("add_special_tokens must be boolean.")
        return cfg

    def manifest(self) -> dict:
        data = asdict(self)
        data.pop("tokenizer_path")
        data.pop("ollama_url")
        data["tokenizer_sha256"] = sha256(Path(self.tokenizer_path).read_bytes()).hexdigest()
        data["chunking"] = {
            "algorithm": "utf8-inward-v1", "size": 500, "overlap": 100,
            "tokenizer": "cl100k_base", "tiktoken": version("tiktoken"),
        }
        data["tokenizers_version"] = version("tokenizers")
        return data
