import json

import pytest

from wipro.store import corpus_state
from wipro.testkatalog import case_metrics, evaluate, load_cases

CASE = {"id": "Z1-01", "klasse": "Z1", "herkunft": "qst_0411", "review_status": "present",
        "muss": ["new"], "darf_nicht": [{"doc_id": "old", "grund": "zeitlich"},
                                        {"doc_id": "other", "grund": "fachlich"}]}


def test_case_metrics_deduplicates_documents():
    m = case_metrics(CASE, ["old", "old", "new", "x", "other"])
    assert m["recall"] == 1
    assert (m["zeitlich"], m["fachlich"]) == (1, 1)
    assert m["stale_share"] == pytest.approx(1 / 4)
    assert m["missing_muss"] == []


def test_case_without_muss_has_no_recall():
    assert case_metrics({**CASE, "muss": []}, ["x"])["recall"] is None


def test_load_cases_matches_benchmark_and_own_ids_and_skips_unreviewed(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps(CASE), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps({**CASE, "id": "Z1-GPU-01", "herkunft": "eigen"}), encoding="utf-8")
    (tmp_path / "c.json").write_text(json.dumps({**CASE, "id": "Z1-02", "herkunft": "qst_1",
                                                 "review_status": "ambiguous"}), encoding="utf-8")
    cases = load_cases([tmp_path])
    assert sorted(cases) == ["Z1-GPU-01", "qst_0411"]


def test_evaluate_summarises_per_class():
    rows = [{"query_id": "qst_0411", "hits": [{"doc_id": "old"}, {"doc_id": "new"}]},
            {"query_id": "qst_9999", "hits": [{"doc_id": "x"}]},
            {"summary": {}}]
    result = evaluate(rows, {"qst_0411": CASE})
    assert result["summary"]["Z1"]["n"] == 1
    assert result["summary"]["Z1"]["queries_with_invalid_doc"] == 1
    assert result["unmatched_cases"] == []


def test_evaluate_separates_splits():
    dev = {**CASE, "id": "Z1-GPU-NFC-01", "herkunft": "eigen", "split": "development"}
    test = {**CASE, "id": "Z1-CUS-HALV-01", "herkunft": "eigen", "split": "test"}
    rows = [{"query_id": "qst_0411", "hits": [{"doc_id": "new"}]},
            {"query_id": "Z1-GPU-NFC-01", "hits": [{"doc_id": "old"}]},
            {"query_id": "Z1-CUS-HALV-01", "hits": [{"doc_id": "new"}]}]
    result = evaluate(rows, {"qst_0411": CASE, dev["id"]: dev, test["id"]: test})
    by_split = result["summary_by_split"]
    assert sorted(by_split) == ["development", "test", "unsplit"]
    assert by_split["development"]["Z1"]["recall_at_k"] == 0
    assert by_split["test"]["Z1"]["recall_at_k"] == 1
    assert result["summary"]["Z1"]["n"] == 3
    assert [q["split"] for q in result["per_query"]] == ["unsplit", "development", "test"]


def test_corpus_state_is_base_hash_without_extensions():
    assert corpus_state({"corpus_sha256": "base"}) == "base"
    assert corpus_state({"corpus_sha256": "base", "corpus_extensions": []}) == "base"
    pending = {"corpus_sha256": "base", "corpus_extensions": [{"sha256": "ext", "status": "importing"}]}
    assert corpus_state(pending) == "base"
    done = {"corpus_sha256": "base", "corpus_extensions": [{"sha256": "ext", "status": "complete"}]}
    assert corpus_state(done) not in ("base", "ext")
