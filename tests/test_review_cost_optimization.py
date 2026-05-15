from research_rag.db import get_session_factory


def _session():
    return get_session_factory()()


def _create_user(db, email="p5@example.com"):
    from research_rag.models import User

    user = User(
        email=email,
        full_name="P5 User",
        password_hash="test",
        is_admin=False,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def _create_topic(db, user):
    from research_rag.models import ResearchTopic

    topic = ResearchTopic(
        user_id=user.id,
        title="Phase5 Topic",
        description="Topic for cost optimization tests.",
    )
    db.add(topic)
    db.flush()
    return topic


def _create_paper(db, provider_id="p5-paper", score_suffix=""):
    from research_rag.models import Paper

    paper = Paper(
        provider="test",
        provider_id=f"{provider_id}{score_suffix}",
        title=f"Test Paper {score_suffix}",
        abstract="Abstract for cost optimization.",
        year="2024",
        authors="Author",
        url="https://example.com/p",
        venue="Conf",
    )
    db.add(paper)
    db.flush()
    return paper


def _create_reading_item(db, user, topic, paper, relevance_score=0.9):
    from research_rag.models import ReadingListItem

    item = ReadingListItem(
        user_id=user.id,
        topic_id=topic.id,
        paper_id=paper.id,
        relevance_summary="Relevant.",
        relevance_score=relevance_score,
    )
    db.add(item)
    db.commit()
    return item


def fake_retrieve_chunks(*args, **kwargs):
    item = kwargs["item"]
    return [
        {
            "chunk_id": f"paper-{item.paper_id}-abstract",
            "paper_id": item.paper_id,
            "score": 1.0,
            "text": item.paper.abstract or "Test abstract.",
            "source": "abstract_fallback",
        }
    ]


def fake_chat_json(*args, **kwargs):
    return (
        {
            "paper_id": kwargs.get("paper_id", 1),
            "title": "Test Paper",
            "research_problem": "Test problem",
            "method": "Test method",
            "data_or_benchmark": "Test benchmark",
            "main_findings": ["Finding A"],
            "limitations": ["Limitation A"],
            "relevance_to_topic": "Relevant.",
            "key_terms": ["rag"],
            "supported_claims": [
                {"claim": "Finding A", "supporting_chunk_ids": ["paper-1-abstract"]},
            ],
            "confidence": 0.9,
            "warnings": [],
        },
        {
            "model": "gpt-4o-mini",
            "prompt_tokens": 10,
            "completion_tokens": 10,
            "total_tokens": 20,
            "latency_ms": 1,
        },
    )


def fake_plan_chat_json(*args, **kwargs):
    return (
        {
            "sections": [
                {
                    "title": "Background",
                    "purpose": "Introduce.",
                    "questions": ["What problem?"],
                    "evidence_ids": [],
                }
            ],
            "warnings": [],
            "must_not_claim": [],
        },
        {
            "model": "gpt-4o-mini",
            "prompt_tokens": 10,
            "completion_tokens": 10,
            "total_tokens": 20,
            "latency_ms": 1,
        },
    )


def _apply_llm_mocks(monkeypatch):
    monkeypatch.setattr(
        "research_rag.services.review_retrieval.retrieve_paper_chunks_for_review",
        fake_retrieve_chunks,
    )
    monkeypatch.setattr(
        "research_rag.services.review_extraction.chat_json",
        fake_chat_json,
    )
    monkeypatch.setattr(
        "research_rag.services.review_planning.chat_json",
        fake_plan_chat_json,
    )


def test_evidence_cache_reused_on_second_review_run(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "cache1@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            first = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "budget": {"enable_cache": True, "force_refresh_evidence": False},
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
            second = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "budget": {"enable_cache": True, "force_refresh_evidence": False},
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert first.status_code == 200
        assert first.json()["cached_evidence_count"] == 0
        assert second.status_code == 200
        assert second.json()["cached_evidence_count"] >= 1
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_force_refresh_evidence_bypasses_cache(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "force@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "budget": {"enable_cache": True, "force_refresh_evidence": False},
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
            response = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "budget": {
                        "enable_cache": True,
                        "force_refresh_evidence": True,
                    },
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        assert response.json()["cached_evidence_count"] == 0
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_review_budget_max_papers_limits_evidence_count(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "maxp@example.com")
        topic = _create_topic(db, user)
        for i in range(3):
            paper = _create_paper(db, provider_id=f"p5-{i}", score_suffix=str(i))
            _create_reading_item(db, user, topic, paper, relevance_score=0.9 - i * 0.01)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "budget": {"max_papers": 2},
                    "max_papers": 2,
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        assert response.json()["evidence_count"] == 2
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_metadata_only_tier_avoids_llm_extraction(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.services import review_extraction

    _apply_llm_mocks(monkeypatch)
    calls = {"count": 0}
    original = review_extraction.chat_json

    def counting_chat_json(*args, **kwargs):
        calls["count"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(
        "research_rag.services.review_extraction.chat_json",
        counting_chat_json,
    )

    db = _session()
    try:
        user = _create_user(db, "meta@example.com")
        topic = _create_topic(db, user)
        paper_high = _create_paper(db, provider_id="high", score_suffix="h")
        paper_low = _create_paper(db, provider_id="low", score_suffix="l")
        _create_reading_item(db, user, topic, paper_high, relevance_score=0.9)
        _create_reading_item(db, user, topic, paper_low, relevance_score=0.2)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "budget": {
                        "full_extraction_threshold": 0.75,
                        "short_extraction_threshold": 0.45,
                        "include_metadata_only": True,
                    },
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["metrics"]["cache"]["tier_counts"]["metadata_only"] >= 1
        assert calls["count"] == 1
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_no_papers_after_tier_filter_returns_empty(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "skip@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper, relevance_score=0.1)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "budget": {
                        "include_metadata_only": False,
                        "full_extraction_threshold": 0.75,
                        "short_extraction_threshold": 0.45,
                    },
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["review_run_id"] == 0
        assert data["evidence_count"] == 0
        assert any("tier filters" in w.lower() for w in data.get("warnings", []))
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_review_cost_limit_blocks_large_review(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "costlim@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "budget": {
                        "max_papers": 50,
                        "max_estimated_cost_usd": 0.000001,
                        "enforce_cost_limit": True,
                    },
                    "retrieval": {"chunk_k_per_paper": 5},
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 400
        assert "cost" in response.text.lower() or "exceeds" in response.text.lower()
    finally:
        app.dependency_overrides.clear()
        db.close()
