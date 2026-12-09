import pytest

from wipro.corpus import Document, read_jsonl


def test_jsonl_preserves_source_and_rejects_duplicate_ids(tmp_path):
    source = tmp_path / "corpus.jsonl"
    source.write_text('{"doc_id":"original-id","text":"Text\\r\\n  ä🙂"}\n', encoding='utf-8', newline='')
    doc = list(read_jsonl(source))[0]
    assert doc.doc_id == "original-id"
    assert doc.text == "Text\r\n  ä🙂"
    source.write_text(source.read_text(encoding='utf-8') * 2, encoding='utf-8', newline='')
    with pytest.raises(ValueError,match="Duplicate"):
        list(read_jsonl(source))


@pytest.mark.parametrize("doc_id,text", [(123,"text"),("","text"),("a","nul\0"),("a","\ud800")])
def test_invalid_source_is_rejected(doc_id,text):
    with pytest.raises((ValueError,UnicodeError)):
        Document(doc_id,text)
