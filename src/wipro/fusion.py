"""V2 Reciprocal Rank Fusion over chunk IDs; raw scores are never combined."""
from __future__ import annotations

# Frozen before test evaluation; see docs/baseline.md. Changes create a new config ID.
RRF_CONFIG = {
    "method": "reciprocal_rank_fusion",
    "constant": 60,
    "candidates": {"vector": 50, "bm25": 50},
    "weights": {"vector": 1.0, "bm25": 1.0},
    "top_k": 5,
    "tie_break": "chunk_id ascending (code point order)",
}


def rrf_fuse(rankings: dict[str, list[str]], *, constant: int = RRF_CONFIG["constant"],
             weights: dict[str, float] | None = None,
             top_k: int = RRF_CONFIG["top_k"]) -> list[dict]:
    """Fuse ranked chunk-ID lists: score = sum_s w_s / (constant + rank_s), ranks from 1.

    Duplicates within one list keep their first rank. Missing chunks contribute 0.
    Order: fused score descending, then chunk_id ascending.
    """
    if type(constant) is not int or constant < 0:
        raise ValueError("RRF constant must be a non-negative integer.")
    if type(top_k) is not int or top_k <= 0:
        raise ValueError("top_k must be a positive integer.")
    weights = weights if weights is not None else {name: 1.0 for name in rankings}
    if set(weights) != set(rankings):
        raise ValueError("RRF weights must name exactly the fused rankings.")
    fused: dict[str, dict] = {}
    for name, chunk_ids in rankings.items():
        rank = 0
        seen = set()
        for chunk_id in chunk_ids:
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            rank += 1
            entry = fused.setdefault(chunk_id, {"chunk_id": chunk_id, "rrf_score": 0.0,
                                                "ranks": {n: None for n in rankings}})
            entry["ranks"][name] = rank
            entry["rrf_score"] += weights[name] / (constant + rank)
    return sorted(fused.values(), key=lambda e: (-e["rrf_score"], e["chunk_id"]))[:top_k]
