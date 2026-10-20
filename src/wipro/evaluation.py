def retrieval_metrics(hits: list[dict], relevant_doc_ids: list[str]) -> dict:
    relevant = set(relevant_doc_ids)
    ranked = [hit["doc_id"] for hit in hits[:5]]
    if not relevant:
        return {"recall_at_5": None, "mrr_at_5": None, "relevant_documents": 0}
    rank = next((i for i, doc in enumerate(ranked, 1) if doc in relevant), None)
    return {
        "recall_at_5": len(set(ranked) & relevant) / len(relevant),
        "mrr_at_5": 1 / rank if rank else 0.0,
        "relevant_documents": len(relevant),
    }
