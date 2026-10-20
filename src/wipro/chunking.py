"""Sliding windows adapted from public_arm; slices always preserve source text."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from .config import digest, text_hash
from .tokens import ENCODING, encode


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    chunk_index: int
    chunk_text: str
    char_start: int
    char_end: int
    token_start: int
    token_end: int
    chunk_token_count: int


def chunk_text(doc_id: str, text: str, config_id: str) -> list[Chunk]:
    if "\0" in text:
        raise ValueError("NUL cannot be stored in PostgreSQL text; source was not changed.")
    tokens = encode(text)
    if not tokens:
        return []
    char_bytes = [0]
    for char in text:
        char_bytes.append(char_bytes[-1] + len(char.encode("utf-8")))
    token_bytes = [0]
    for token in tokens:
        token_bytes.append(token_bytes[-1] + len(ENCODING.decode_single_token_bytes(token)))
    result = []
    source_hash = text_hash(text)
    for start in range(0, len(tokens), 400):
        end = min(start + 500, len(tokens))
        char_start = bisect_left(char_bytes, token_bytes[start])
        char_end = bisect_right(char_bytes, token_bytes[end]) - 1
        content = text[char_start:char_end]
        count = len(encode(content))
        if not content or count > 500:
            raise ValueError("Invalid Unicode window: revise the versioned chunking rule.")
        if (not result and char_start != 0) or (result and char_start > result[-1].char_end):
            raise ValueError("Chunk coverage contains a gap.")
        index = len(result)
        chunk_id = digest([doc_id, source_hash, config_id, index, char_start, char_end])
        result.append(Chunk(chunk_id, index, content, char_start, char_end, start, end, count))
        if end == len(tokens):
            break
    if result[-1].char_end != len(text):
        raise ValueError("Chunk coverage does not reach the document end.")
    return result
