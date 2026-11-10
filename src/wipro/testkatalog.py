"""Testkatalog metrics: Recall@k on Muss documents, Zeitlich@k and Fachlich@k on Darf-nicht documents.

Definitions follow the report (appendix "Testkatalog fachliche und zeitliche Gültigkeit"):
- Recall@k: share of Muss documents among the retrieved documents.
- Zeitlich@k / Fachlich@k: number of Darf-nicht documents with reason "zeitlich" / "fachlich"
  among the retrieved documents.
- stale_share: Zeitlich documents divided by distinct retrieved documents
  ("Anteil veralteter Versionen im Kontext").
Documents are deduplicated by doc_id; several chunks of one document count once.
"""
from __future__ import annotations

import json
from pathlib import Path


def load_cases(dirs: list[Path]) -> dict[str, dict]:
    """Testkatalog cases with review_status 'present', keyed by query_id.

    Own cases use their id as query_id; benchmark cases are matched via `herkunft` (e.g. qst_0411).
    """
    cases: dict[str, dict] = {}
    for d in dirs:
        for path in sorted(Path(d).glob("*.json")):
            case = json.loads(path.read_text(encoding="utf-8"))
            if case.get("review_status") != "present":
                continue
            herkunft = case.get("herkunft")
            key = case["id"] if herkunft in (None, "eigen") else herkunft
            if key in cases:
                raise ValueError(f"Two testkatalog cases for query {key}")
            cases[key] = case
    return cases


def case_metrics(case: dict, retrieved_doc_ids: list[str]) -> dict:
    retrieved = list(dict.fromkeys(retrieved_doc_ids))
    found = set(retrieved)
    muss = set(case.get("muss", []))
    reasons: dict[str, str] = {}
    for entry in case.get("darf_nicht", []):
        reasons[entry["doc_id"]] = entry["grund"]
    zeitlich = sorted(d for d in found if reasons.get(d) == "zeitlich")
    fachlich = sorted(d for d in found if reasons.get(d) == "fachlich")
    return {
        "recall": len(muss & found) / len(muss) if muss else None,
        "zeitlich": len(zeitlich),
        "fachlich": len(fachlich),
        "stale_share": len(zeitlich) / len(retrieved) if retrieved else 0.0,
        "zeitlich_doc_ids": zeitlich,
        "fachlich_doc_ids": fachlich,
        "missing_muss": sorted(muss - found),
    }


def _summarize(items: list[dict]) -> dict:
    recalls = [m["recall"] for m in items if m["recall"] is not None]
    return {
        "n": len(items),
        "recall_at_k": sum(recalls) / len(recalls) if recalls else None,
        "zeitlich_at_k_mean": sum(m["zeitlich"] for m in items) / len(items),
        "fachlich_at_k_mean": sum(m["fachlich"] for m in items) / len(items),
        "queries_with_invalid_doc": sum(1 for m in items if m["zeitlich"] or m["fachlich"]) / len(items),
        "stale_share_mean": sum(m["stale_share"] for m in items) / len(items),
    }


def evaluate(retrieval_rows: list[dict], cases: dict[str, dict]) -> dict:
    """`summary` pools all cases per class; `summary_by_split` separates them by the case's `split`
    (Redwood: development/test per family, E23). Cases without a split are reported as "unsplit"."""
    per_query, by_class, by_split = [], {}, {}
    for row in retrieval_rows:
        if "query_id" not in row or row["query_id"] not in cases:
            continue
        case = cases[row["query_id"]]
        split = case.get("split", "unsplit")
        m = case_metrics(case, [h["doc_id"] for h in row["hits"]])
        per_query.append({"query_id": row["query_id"], "case": case["id"], "klasse": case["klasse"],
                          "split": split, **m})
        by_class.setdefault(case["klasse"], []).append(m)
        by_split.setdefault(split, {}).setdefault(case["klasse"], []).append(m)
    summary = {k: _summarize(v) for k, v in sorted(by_class.items())}
    summary_by_split = {s: {k: _summarize(v) for k, v in sorted(classes.items())}
                        for s, classes in sorted(by_split.items())}
    return {"per_query": per_query, "summary": summary, "summary_by_split": summary_by_split,
            "unmatched_cases": sorted(set(cases) - {q["query_id"] for q in per_query})}
