import pytest

from wipro.fusion import RRF_CONFIG, rrf_fuse


def test_rrf_sums_reciprocal_ranks_and_missing_contributes_zero():
    fused = rrf_fuse({"vector": ["a", "b", "c"], "bm25": ["c", "d"]}, constant=60, top_k=5)
    scores = {e["chunk_id"]: e["rrf_score"] for e in fused}
    assert scores["c"] == pytest.approx(1 / 63 + 1 / 61)
    assert scores["a"] == pytest.approx(1 / 61)
    assert scores["d"] == pytest.approx(1 / 62)
    assert [e["chunk_id"] for e in fused] == ["c", "a", "b", "d"]
    assert fused[0]["ranks"] == {"vector": 3, "bm25": 1}
    assert next(e for e in fused if e["chunk_id"] == "d")["ranks"] == {"vector": None, "bm25": 2}


def test_rrf_ties_break_by_chunk_id_and_respect_top_k():
    fused = rrf_fuse({"vector": ["z", "y"], "bm25": ["y", "z"]}, top_k=1)
    assert [e["chunk_id"] for e in fused] == ["y"]
    fused = rrf_fuse({"vector": ["b"], "bm25": ["a"]})
    assert [e["chunk_id"] for e in fused] == ["a", "b"]


def test_rrf_duplicates_keep_first_rank_without_shifting_others():
    fused = rrf_fuse({"vector": ["a", "a", "b"], "bm25": []})
    assert {e["chunk_id"]: e["ranks"]["vector"] for e in fused} == {"a": 1, "b": 2}


def test_rrf_empty_list_and_weights():
    assert [e["chunk_id"] for e in rrf_fuse({"vector": ["a"], "bm25": []})] == ["a"]
    fused = rrf_fuse({"vector": ["a"], "bm25": ["b"]}, weights={"vector": 1.0, "bm25": 2.0})
    assert [e["chunk_id"] for e in fused] == ["b", "a"]
    with pytest.raises(ValueError):
        rrf_fuse({"vector": ["a"]}, weights={"bm25": 1.0})
    with pytest.raises(ValueError):
        rrf_fuse({"vector": ["a"]}, top_k=0)


def test_frozen_v2_configuration():
    assert RRF_CONFIG["constant"] == 60
    assert RRF_CONFIG["candidates"] == {"vector": 50, "bm25": 50}
    assert RRF_CONFIG["weights"] == {"vector": 1.0, "bm25": 1.0}
    assert RRF_CONFIG["top_k"] == 5
