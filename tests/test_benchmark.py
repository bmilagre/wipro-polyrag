import json
from pathlib import Path

import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")
pytest.importorskip("huggingface_hub")

from wipro.benchmark import DOCUMENTS, QUESTIONS, download_benchmark, export_snapshot, file_hash, keep_document, question_record
from wipro.corpus import read_jsonl


def make_snapshot(tmp_path, documents=None, questions=None):
    snapshot = tmp_path / "snapshot"
    (snapshot / DOCUMENTS).parent.mkdir(parents=True)
    (snapshot / QUESTIONS).parent.mkdir(parents=True)
    documents = documents if documents is not None else [
        {"doc_id":"gold", "source_type":"gmail", "title":"Separate title", "content":"  From: Test\r\n\r\nGrüezi 👩🏽‍💻\n  "},
        {"doc_id":"second", "source_type":"slack", "title":"Another", "content":""},
        {"doc_id":"noise", "source_type":"github", "title":"Distractor", "content":"Other text"},
    ]
    questions = questions if questions is not None else [
        {"question_id":"q1", "question":"  Which?  ", "expected_doc_ids":["gold","second"], "gold_answer":"Answer", "answer_facts":["Fact"], "question_type":"completeness"},
        {"question_id":"q2", "question":"Unknown?", "expected_doc_ids":[], "gold_answer":"Not found", "answer_facts":[], "question_type":"info_not_found"},
        {"question_id":"q3", "question":"Overview?", "expected_doc_ids":[], "gold_answer":"Overview", "answer_facts":[], "question_type":"high_level"},
    ]
    pq.write_table(pa.Table.from_pylist(documents), snapshot / DOCUMENTS)
    pq.write_table(pa.Table.from_pylist(questions), snapshot / QUESTIONS)
    (snapshot / "README.md").write_text("Dataset licence and description\n")
    return snapshot


def test_export_preserves_sources_questions_and_provenance(tmp_path):
    snapshot = make_snapshot(tmp_path)
    out = tmp_path / "export"
    manifest = export_snapshot(snapshot, out, revision="pinned")
    docs = list(read_jsonl(out / "corpus.jsonl"))
    assert docs[0].doc_id == "gold"
    assert docs[0].text == "  From: Test\r\n\r\nGrüezi 👩🏽‍💻\n  "
    assert docs[0].title == "Separate title"
    assert docs[0].source_metadata["source_type"] == "gmail"
    assert docs[0].source_metadata["wipro_provenance"]["revision"] == "pinned"
    assert docs[1].text == ""
    questions = [json.loads(line) for line in (out / "questions.jsonl").read_text().splitlines()]
    assert questions[0]["query"] == "  Which?  "
    assert questions[0]["relevant_doc_ids"] == ["gold","second"]
    assert questions[1]["unanswerable"] is True
    assert questions[2]["unanswerable"] is False
    assert questions[2]["has_retrieval_labels"] is False
    assert manifest["questions_without_retrieval_labels"] == 2
    assert manifest["unanswerable_questions"] == 1
    assert manifest["sampling"]["full_corpus"] is True
    for name, expected_hash in manifest["output_files"].items():
        assert file_hash(out / name) == expected_hash
    assert (out / "dataset-card.md").read_bytes() == (snapshot / "README.md").read_bytes()
    with pytest.raises(FileExistsError):
        export_snapshot(snapshot,out,revision="pinned")


def test_sample_retains_every_gold_document(tmp_path, monkeypatch):
    snapshot = make_snapshot(tmp_path)
    monkeypatch.setattr("wipro.benchmark.keep_document", lambda *args: False)
    out = tmp_path / "sample"
    manifest = export_snapshot(snapshot,out,revision="pinned",sample_size=1)
    assert [doc.doc_id for doc in read_jsonl(out / "corpus.jsonl")] == ["gold","second"]
    assert manifest["exported_documents"] == 2
    assert manifest["sampling"]["full_corpus"] is False


def test_missing_gold_fails_atomically(tmp_path):
    snapshot = make_snapshot(tmp_path,documents=[{"doc_id":"noise","title":"Title","content":"text"}])
    out = tmp_path / "export"
    with pytest.raises(ValueError,match="expected documents are missing"):
        export_snapshot(snapshot,out,revision="pinned")
    assert not out.exists()
    assert not list(tmp_path.glob(".enterpriserag-*"))


def test_duplicate_document_is_not_silently_overwritten(tmp_path):
    doc = {"doc_id":"gold","title":"Title","content":"text"}
    snapshot = make_snapshot(tmp_path,documents=[doc,doc])
    with pytest.raises(ValueError,match="Duplicate source"):
        export_snapshot(snapshot,tmp_path / "out",revision="pinned")


def test_question_ids_are_preserved_not_coerced():
    with pytest.raises(ValueError):
        question_record({"question_id":123,"question":"Q","expected_doc_ids":[]})


def test_hash_sample_is_stable_and_not_a_source_prefix():
    ids = [f"doc-{i}" for i in range(100)]
    selected = {i for i in ids if keep_document(i,.2)}
    assert selected == {i for i in reversed(ids) if keep_document(i,.2)}
    assert 0 < len(selected) < 100
    assert selected != set(ids[:len(selected)])


def test_hub_revision_is_resolved_before_download(tmp_path,monkeypatch):
    from types import SimpleNamespace
    import huggingface_hub
    snapshot = make_snapshot(tmp_path)
    captured = {}
    class Api:
        def dataset_info(self, repo, revision):
            assert revision == "main"
            return SimpleNamespace(sha="commit-sha")
    def download(**kwargs):
        captured.update(kwargs)
        return str(snapshot)
    monkeypatch.setattr(huggingface_hub,"HfApi",Api)
    monkeypatch.setattr(huggingface_hub,"snapshot_download",download)
    manifest = download_benchmark(tmp_path / "out")
    assert captured["revision"] == "commit-sha"
    assert captured["allow_patterns"] == [DOCUMENTS,QUESTIONS,"README.md"]
    assert manifest["revision"] == "commit-sha"


def test_download_command_needs_no_ollama_config(tmp_path,monkeypatch,capsys):
    from wipro.cli import main
    monkeypatch.setattr("sys.argv",["wipro","download-benchmark","--out",str(tmp_path / "out")])
    monkeypatch.setattr("wipro.benchmark.download_benchmark",lambda *args,**kwargs: {"ok":True})
    main()
    assert json.loads(capsys.readouterr().out) == {"ok":True}
