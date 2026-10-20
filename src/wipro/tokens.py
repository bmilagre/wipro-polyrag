"""One tiktoken encoder for the whole backend.

tiktoken raises on literal special-token markers such as "<|endoftext|>" unless told
otherwise, and this corpus demonstrably contains them: 56 of EnterpriseRAG-Bench's
synthetic Slack documents mention the marker as text, and every one of them failed to
index with "Encountered text corresponding to disallowed special token" before the
chunker passed ``disallowed_special=()``. The same text later reaches the context packers,
where a crash surfaces as "[AGENT_FAILED: ...]" and is scored as a WRONG ANSWER.

So the rule is global, and it lives in one place: encoding or counting tokens must never
be able to fail on document content. There is no prompt-injection boundary here — the
text is data being measured, not a prompt being assembled.
"""
from __future__ import annotations

import tiktoken

ENCODING = tiktoken.get_encoding("cl100k_base")
_NO_SPECIAL: tuple[str, ...] = ()


def encode(text: str) -> list[int]:
    """Encode text, tolerating literal special-token markers."""
    return ENCODING.encode(text, disallowed_special=_NO_SPECIAL)


def decode(tokens: list[int]) -> str:
    return ENCODING.decode(tokens)


def count_tokens(text: str) -> int:
    return len(encode(text))
