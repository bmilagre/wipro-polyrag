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
    (snapshot / "README.md").write_text("Dataset licence and description\n", encoding='utf-8', newline='')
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
    questions = [json.loads(line) for line in (out / "questions.jsonl").read_text(encoding='utf-8').splitlines()]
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


def test_identical_duplicate_is_exported_once_and_reported(tmp_path):
    snapshot = make_snapshot(tmp_path)
    rows = list(pq.ParquetFile(snapshot / DOCUMENTS).read().to_pylist())
    pq.write_table(pa.Table.from_pylist(rows + [dict(rows[0])]), snapshot / DOCUMENTS)
    out = tmp_path / "out"
    manifest = export_snapshot(snapshot,out,revision="pinned")
    assert [d.doc_id for d in read_jsonl(out / "corpus.jsonl")] == ["gold","second","noise"]
    assert manifest["source_documents"] == 4
    assert manifest["source_unique_documents"] == 3
    assert manifest["identical_duplicate_rows"] == 1
    assert manifest["exported_documents"] == 3
    assert sum(manifest["documents_by_source"].values()) == 3
    assert manifest["gold_documents"] == 2


@pytest.mark.parametrize("field,value", [("content","changed text"),("title","changed title"),
                                        ("source_type","different source")])
def test_conflicting_duplicate_is_rejected_atomically(tmp_path,field,value):
    doc = {"doc_id":"gold","title":"Title","content":"text","source_type":"gmail"}
    snapshot = make_snapshot(tmp_path,documents=[doc,{**doc,field:value}])
    out = tmp_path / "out"
    with pytest.raises(ValueError,match="Conflicting source document ID: gold"):
        export_snapshot(snapshot,out,revision="pinned")
    assert not out.exists()
    assert not list(tmp_path.glob(".enterpriserag-*"))


def test_conflicting_duplicates_are_checked_outside_sample(tmp_path,monkeypatch):
    rows = [
        {"doc_id":"noise","content":"first","title":"T"},
        {"doc_id":"noise","content":"different","title":"T"},
    ]
    snapshot = make_snapshot(tmp_path,documents=rows)
    monkeypatch.setattr("wipro.benchmark.keep_document",lambda *args:False)
    with pytest.raises(ValueError,match="Conflicting source document ID"):
        export_snapshot(snapshot,tmp_path / "out",revision="pinned",sample_size=1)


def test_explicit_keep_first_preserves_original_and_audits_conflicting_variant(tmp_path):
    snapshot = make_snapshot(tmp_path)
    rows = list(pq.ParquetFile(snapshot / DOCUMENTS).read().to_pylist())
    conflicting = {**rows[0],"content":"Different original text", "source_type":"google_drive"}
    pq.write_table(pa.Table.from_pylist(rows + [conflicting,dict(rows[0])]),snapshot / DOCUMENTS)
    out = tmp_path / "out"
    manifest = export_snapshot(snapshot,out,revision="pinned",duplicate_policy="keep-first")
    docs = list(read_jsonl(out / "corpus.jsonl"))
    assert docs[0].text == rows[0]["content"]
    assert docs[0].source_metadata["source_type"] == "gmail"
    assert len(docs) == 3
    assert manifest["source_documents"] == 5
    assert manifest["source_unique_documents"] == 3
    assert manifest["identical_duplicate_rows"] == 1
    assert manifest["conflicting_duplicate_rows"] == 1
    assert manifest["conflicting_document_ids"] == 1
    assert manifest["sampling"]["full_corpus"] is False
    assert manifest["sampling"]["full_unique_id_selection"] is True
    reports = [json.loads(line) for line in (out / "duplicate-conflicts.jsonl").read_text(encoding='utf-8').splitlines()]
    assert reports[0]["excluded_record"] == conflicting
    assert reports[0]["kept_source_row"] == 1
    assert reports[0]["excluded_source_row"] == 4
    assert reports[0]["selected_for_export"] is True
    assert reports[0]["is_gold_document"] is True
    assert manifest["conflicting_gold_document_ids"] == 1


def test_conflict_report_marks_ids_excluded_from_sample(tmp_path,monkeypatch):
    snapshot = make_snapshot(tmp_path)
    rows = list(pq.ParquetFile(snapshot / DOCUMENTS).read().to_pylist())
    pq.write_table(pa.Table.from_pylist(rows + [{**rows[-1],"content":"Conflict"}]),snapshot / DOCUMENTS)
    monkeypatch.setattr("wipro.benchmark.keep_document",lambda *args:False)
    out = tmp_path / "out"
    export_snapshot(snapshot,out,revision="pinned",sample_size=1,duplicate_policy="keep-first")
    report=json.loads((out / "duplicate-conflicts.jsonl").read_text(encoding='utf-8'))
    assert report["selected_for_export"] is False
    assert {doc.doc_id for doc in read_jsonl(out / "corpus.jsonl")} == {"gold","second"}


def test_nul_text_is_not_modified_or_silently_dropped(tmp_path):
    snapshot = make_snapshot(tmp_path)
    rows = list(pq.ParquetFile(snapshot / DOCUMENTS).read().to_pylist())
    rows[-1]["content"] = "Original\0text"
    pq.write_table(pa.Table.from_pylist(rows),snapshot / DOCUMENTS)
    with pytest.raises(ValueError,match="contains NUL"):
        export_snapshot(snapshot,tmp_path / "strict",revision="pinned")
    out = tmp_path / "quarantine"
    manifest = export_snapshot(snapshot,out,revision="pinned",nul_policy="quarantine")
    assert {d.doc_id for d in read_jsonl(out / "corpus.jsonl")} == {"gold","second"}
    excluded=json.loads((out / "quarantined-documents.jsonl").read_text(encoding='utf-8'))
    assert excluded["source_record"] == rows[-1]
    assert manifest["quarantined_documents"] == 1
    assert manifest["sampling"]["full_corpus"] is False


def test_quarantining_gold_document_still_blocks_export(tmp_path):
    snapshot=make_snapshot(tmp_path)
    rows = list(pq.ParquetFile(snapshot / DOCUMENTS).read().to_pylist())
    rows[0]["content"] = "Gold\0text"
    pq.write_table(pa.Table.from_pylist(rows),snapshot / DOCUMENTS)
    out=tmp_path / "out"
    with pytest.raises(ValueError,match="expected documents are missing"):
        export_snapshot(snapshot,out,revision="pinned",nul_policy="quarantine")
    assert not out.exists()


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


def test_progress_identifies_export_and_hashing_without_polluting_json(tmp_path,capsys):
    snapshot=make_snapshot(tmp_path)
    manifest=export_snapshot(snapshot,tmp_path / "out",revision="pinned")
    captured=capsys.readouterr()
    assert captured.out == ""
    assert "Export: 3 Dokumentzeilen" in captured.err
    assert "Prüfsumme: corpus.jsonl" in captured.err
    assert "Export fertig: 3 Dokumente" in captured.err
    from wipro.cli import emit
    emit(manifest)
    assert json.loads(capsys.readouterr().out) == manifest


def test_failed_export_does_not_report_completion(tmp_path):
    snapshot=make_snapshot(tmp_path,documents=[{"doc_id":"noise","content":"Text","title":"T"}])
    messages=[]
    with pytest.raises(ValueError,match="expected documents are missing"):
        export_snapshot(snapshot,tmp_path / "out",revision="pinned",progress=messages.append)
    assert any(message.startswith("Export:") for message in messages)
    assert not any(message.startswith("Export fertig:") for message in messages)
