from research_rag.services.search_scoring import compute_mode3_score


def test_mode3_pdf_only_weights_remove_original_weight():
    final, weights = compute_mode3_score(
        original_query_score=1.0,
        expanded_query_score=0.8,
        paper_profile_score=0.7,
        relation_score=0.6,
        topic_profile_score=0.5,
        recency_score=0.4,
        has_original_query=False,
    )

    assert weights["original"] == 0.0
    assert weights["expanded"] > 0.25
    assert weights["paper"] >= 0.30
    assert final <= 1.0
