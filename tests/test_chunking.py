import pytest

from wipro.chunking import chunk_text
from wipro.tokens import encode


@pytest.mark.parametrize("text", [
    "", "Kurz.", "äöü Zürich\r\n\nText mit  zwei Leerzeichen",
    "👩🏽‍💻🇨🇭e\u0301 汉字🙂\n" * 450,
    " hello" * 500, " hello" * 501, " hello" * 900,
    "<|endoftext|>" * 600,
], ids=[
    # Explizite IDs: pytest legt die Test-ID in PYTEST_CURRENT_TEST ab, und
    # Windows begrenzt Umgebungsvariablen auf 32767 Zeichen.
    "empty", "short", "umlauts_crlf", "emoji_graphemes", "hello_500",
    "hello_501", "hello_900", "special_tokens",
])
def test_original_slices_and_coverage(text):
    chunks = chunk_text("benchmark-original", text, "cfg1")
    assert chunks == chunk_text("benchmark-original", text, "cfg1")
    if not text:
        assert chunks == []
        return
    assert chunks[0].char_start == 0
    assert chunks[-1].char_end == len(text)
    for i, c in enumerate(chunks):
        assert c.chunk_text == text[c.char_start:c.char_end]
        assert c.chunk_token_count == len(encode(c.chunk_text)) <= 500
        if i:
            assert c.char_start <= chunks[i-1].char_end
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_exact_nominal_windows():
    chunks = chunk_text("doc", " hello" * 901, "cfg")
    assert [(c.token_start,c.token_end) for c in chunks] == [(0,500),(400,900),(800,901)]


def test_ids_change_with_provenance():
    c = chunk_text("a", "text", "cfg")[0]
    assert c.chunk_id != chunk_text("b", "text", "cfg")[0].chunk_id
    assert c.chunk_id != chunk_text("a", "text", "new-cfg")[0].chunk_id
    with pytest.raises(ValueError):
        chunk_text("a", "hello\0world", "cfg")
