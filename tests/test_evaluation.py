from wipro.evaluation import retrieval_metrics


def test_document_recall_deduplicates_chunks():
    result = retrieval_metrics([{"doc_id":d} for d in ["wrong","a","a","a","a"]],["a","b"])
    assert result["recall_at_5"] == .5
    assert result["mrr_at_5"] == .5


def test_unknown_relevance_is_not_a_zero_score():
    assert retrieval_metrics([],[])["recall_at_5"] is None
