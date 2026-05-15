from research_rag.db import get_session_factory


def _session():
    return get_session_factory()()


def _create_user(db, email="p6@example.com"):
    from research_rag.models import User

    user = User(
        email=email,
        full_name="P6 User",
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
        title="Phase6 Topic",
        description="Topic for STORM-lite expansion tests.",
    )
    db.add(topic)
    db.flush()
    return topic


def _create_paper(db, provider_id="p6-paper-1"):
    from research_rag.models import Paper

    paper = Paper(
        provider="test",
        provider_id=provider_id,
        title="Test Paper",
        abstract="Abstract for expansion tests.",
        year="2024",
        authors="Author",
        url="https://example.com/p",
        venue="Conf",
    )
    db.add(paper)
    db.flush()
    return paper


def _create_reading_item(db, user, topic, paper):
    from research_rag.models import ReadingListItem

    item = ReadingListItem(
        user_id=user.id,
        topic_id=topic.id,
        paper_id=paper.id,
        relevance_summary="Relevant.",
        relevance_score=0.9,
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
                    "title": "Background and Motivation",
                    "purpose": "Explain the topic background.",
                    "questions": ["What problem is addressed?"],
                    "evidence_ids": [],
                },
                {
                    "title": "Limitations and Research Gaps",
                    "purpose": "Identify limitations.",
                    "questions": ["What gaps remain?"],
                    "evidence_ids": [],
                },
            ],
            "warnings": [],
            "must_not_claim": ["Do not overclaim."],
        },
        {
            "model": "gpt-4o-mini",
            "prompt_tokens": 10,
            "completion_tokens": 10,
            "total_tokens": 20,
            "latency_ms": 1,
        },
    )


def fake_gap_chat_json(*args, **kwargs):
    return (
        {
            "gaps": [
                {
                    "gap_type": "missing_recent_work",
                    "section_title": "Background",
                    "description": "Missing recent baselines.",
                    "rationale": "Evidence skews older.",
                    "severity": 0.72,
                    "suggested_queries": ["recent RAG baselines 2024"],
                    "related_evidence_ids": [1],
                }
            ],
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


def fake_expansion_chat_json(db):
    def _inner(*args, **kwargs):
        from research_rag.models import ReviewGap

        gap = db.query(ReviewGap).order_by(ReviewGap.id.desc()).first()
        gap_id = gap.id if gap else 1
        return (
            {
                "queries": [
                    {
                        "gap_id": gap_id,
                        "query_text": "RAG retrieval benchmark 2024",
                        "rationale": "Fill recent-work gap.",
                        "priority": 1,
                    }
                ]
            },
            {
                "model": "gpt-4o-mini",
                "prompt_tokens": 10,
                "completion_tokens": 10,
                "total_tokens": 20,
                "latency_ms": 1,
            },
        )

    return _inner


def fake_run_existing_paper_search(db, *, user_id, topic_id, query, limit):
    return [
        {
            "provider": "test",
            "provider_id": "exp-paper-1",
            "title": "Expansion Paper",
            "abstract": "New expansion abstract.",
            "authors": "Author B",
            "year": "2025",
            "venue": "Conf",
            "url": "https://example.com/exp",
            "relevance_score": 0.88,
        }
    ]


def _apply_base_llm_mocks(monkeypatch):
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


def _apply_storm_mocks(monkeypatch, db):
    _apply_base_llm_mocks(monkeypatch)
    monkeypatch.setattr(
        "research_rag.services.review_gap_detection.chat_json",
        fake_gap_chat_json,
    )
    monkeypatch.setattr(
        "research_rag.services.review_expansion.chat_json",
        fake_expansion_chat_json(db),
    )
    monkeypatch.setattr(
        "research_rag.services.review_expansion_search.run_existing_paper_search",
        lambda *args, **kwargs: fake_run_existing_paper_search(db, **kwargs),
    )


def _prepare_review_run(client, db, user, topic):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    app.dependency_overrides[get_current_user] = lambda: user
    try:
        response = client.post(
            "/review-plan",
            json={
                "topic_id": topic.id,
                "mode": "evidence_first",
                "max_sections": 2,
                "retrieval": {"chunk_k_per_paper": 1},
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    return response.json()["review_run_id"]


def test_detect_review_gaps_creates_gap_rows(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewGap

    db = _session()
    try:
        user = _create_user(db, "gap@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)
        _apply_storm_mocks(monkeypatch, db)
        review_run_id = _prepare_review_run(client, db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                f"/review-runs/{review_run_id}/detect-gaps",
                json={"max_gaps": 3},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        assert len(response.json()["gaps"]) >= 1
        assert (
            db.query(ReviewGap).filter(ReviewGap.review_run_id == review_run_id).count() >= 1
        )
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_expansion_search_creates_queries_and_candidates(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewExpansionCandidate, ReviewExpansionQuery

    db = _session()
    try:
        user = _create_user(db, "search@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)
        _apply_storm_mocks(monkeypatch, db)
        review_run_id = _prepare_review_run(client, db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client.post(f"/review-runs/{review_run_id}/detect-gaps", json={"max_gaps": 3})
            response = client.post(
                f"/review-runs/{review_run_id}/expansion-search",
                json={"max_queries": 3, "max_candidates_per_query": 5},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert len(data["queries"]) >= 1
        assert len(data["candidates"]) >= 1
        assert (
            db.query(ReviewExpansionQuery)
            .filter(ReviewExpansionQuery.review_run_id == review_run_id)
            .count()
            >= 1
        )
        assert (
            db.query(ReviewExpansionCandidate)
            .filter(ReviewExpansionCandidate.review_run_id == review_run_id)
            .count()
            >= 1
        )
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_approve_expansion_candidates_adds_reading_list_and_evidence(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReadingListItem, ReviewEvidence, ReviewExpansionCandidate

    db = _session()
    try:
        user = _create_user(db, "approve@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)
        _apply_storm_mocks(monkeypatch, db)
        review_run_id = _prepare_review_run(client, db, user, topic)
        evidence_before = (
            db.query(ReviewEvidence).filter(ReviewEvidence.review_run_id == review_run_id).count()
        )

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client.post(f"/review-runs/{review_run_id}/detect-gaps", json={"max_gaps": 3})
            search_response = client.post(
                f"/review-runs/{review_run_id}/expansion-search",
                json={"max_queries": 3, "max_candidates_per_query": 5},
            )
            candidate_ids = [c["id"] for c in search_response.json()["candidates"]]
            response = client.post(
                f"/review-runs/{review_run_id}/expansion-approve",
                json={
                    "candidate_ids": candidate_ids,
                    "max_approved_extra_papers": 5,
                    "add_to_reading_list": True,
                    "extract_evidence": True,
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["approved_count"] >= 1
        assert data["added_to_reading_list_count"] >= 1
        assert data["evidence_created_count"] >= 1

        assert (
            db.query(ReviewEvidence).filter(ReviewEvidence.review_run_id == review_run_id).count()
            > evidence_before
        )
        assert db.query(ReadingListItem).filter(ReadingListItem.topic_id == topic.id).count() >= 2
        approved = (
            db.query(ReviewExpansionCandidate)
            .filter(
                ReviewExpansionCandidate.review_run_id == review_run_id,
                ReviewExpansionCandidate.status == "added_to_review",
            )
            .count()
        )
        assert approved >= 1
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_refresh_plan_after_expansion_updates_plan(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewRun

    db = _session()
    try:
        user = _create_user(db, "refresh@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)
        _apply_storm_mocks(monkeypatch, db)
        review_run_id = _prepare_review_run(client, db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client.post(f"/review-runs/{review_run_id}/detect-gaps", json={"max_gaps": 3})
            search_response = client.post(
                f"/review-runs/{review_run_id}/expansion-search",
                json={"max_queries": 3, "max_candidates_per_query": 5},
            )
            candidate_ids = [c["id"] for c in search_response.json()["candidates"]]
            client.post(
                f"/review-runs/{review_run_id}/expansion-approve",
                json={"candidate_ids": candidate_ids},
            )
            response = client.post(
                f"/review-runs/{review_run_id}/refresh-plan",
                json={"max_sections": 3, "replace_existing_plan": True},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        assert response.json()["plan"]["sections"]
        run = db.query(ReviewRun).filter(ReviewRun.id == review_run_id).first()
        assert run.plan_status == "needs_user_review"
        assert run.status == "planned"
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_other_user_cannot_use_expansion_endpoints(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        owner = _create_user(db, "owner@example.com")
        other = _create_user(db, "other@example.com")
        topic = _create_topic(db, owner)
        paper = _create_paper(db)
        _create_reading_item(db, owner, topic, paper)
        _apply_storm_mocks(monkeypatch, db)
        review_run_id = _prepare_review_run(client, db, owner, topic)

        app.dependency_overrides[get_current_user] = lambda: other
        try:
            for path, body in [
                (f"/review-runs/{review_run_id}/detect-gaps", {"max_gaps": 3}),
                (
                    f"/review-runs/{review_run_id}/expansion-search",
                    {"max_queries": 3, "max_candidates_per_query": 5},
                ),
                (f"/review-runs/{review_run_id}/expansion-approve", {"candidate_ids": [1]}),
                (
                    f"/review-runs/{review_run_id}/refresh-plan",
                    {"max_sections": 3, "replace_existing_plan": True},
                ),
            ]:
                response = client.post(path, json=body)
                assert response.status_code == 404
        finally:
            app.dependency_overrides.clear()
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_expansion_limits_are_enforced(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.settings import settings

    db = _session()
    try:
        user = _create_user(db, "limits@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)
        _apply_storm_mocks(monkeypatch, db)
        review_run_id = _prepare_review_run(client, db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            gap_resp = client.post(
                f"/review-runs/{review_run_id}/detect-gaps",
                json={"max_gaps": settings.review_hard_max_gaps + 10},
            )
            assert gap_resp.status_code == 400

            client.post(f"/review-runs/{review_run_id}/detect-gaps", json={"max_gaps": 3})
            search_resp = client.post(
                f"/review-runs/{review_run_id}/expansion-search",
                json={
                    "max_queries": settings.review_hard_max_expansion_queries + 5,
                    "max_candidates_per_query": 5,
                },
            )
            assert search_resp.status_code == 400
        finally:
            app.dependency_overrides.clear()
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_expansion_second_search_round_blocked(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "round@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)
        _apply_storm_mocks(monkeypatch, db)
        review_run_id = _prepare_review_run(client, db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client.post(f"/review-runs/{review_run_id}/detect-gaps", json={"max_gaps": 3})
            first = client.post(
                f"/review-runs/{review_run_id}/expansion-search",
                json={"max_queries": 3, "max_candidates_per_query": 5},
            )
            assert first.status_code == 200
            second = client.post(
                f"/review-runs/{review_run_id}/expansion-search",
                json={"max_queries": 3, "max_candidates_per_query": 5},
            )
        finally:
            app.dependency_overrides.clear()

        assert second.status_code == 400
        assert "one round" in second.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_delete_topic_removes_gap_and_expansion_rows(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import (
        ReviewExpansionCandidate,
        ReviewExpansionQuery,
        ReviewGap,
        ReviewRun,
    )

    db = _session()
    try:
        user = _create_user(db, "delete@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)
        _apply_storm_mocks(monkeypatch, db)
        review_run_id = _prepare_review_run(client, db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client.post(f"/review-runs/{review_run_id}/detect-gaps", json={"max_gaps": 3})
            client.post(
                f"/review-runs/{review_run_id}/expansion-search",
                json={"max_queries": 3, "max_candidates_per_query": 5},
            )
            assert db.query(ReviewGap).count() >= 1
            assert db.query(ReviewExpansionQuery).count() >= 1
            assert db.query(ReviewExpansionCandidate).count() >= 1

            delete_response = client.delete(f"/topics/{topic.id}")
        finally:
            app.dependency_overrides.clear()

        assert delete_response.status_code == 200
        assert db.query(ReviewRun).filter(ReviewRun.topic_id == topic.id).count() == 0
        assert db.query(ReviewGap).count() == 0
        assert db.query(ReviewExpansionQuery).count() == 0
        assert db.query(ReviewExpansionCandidate).count() == 0
    finally:
        app.dependency_overrides.clear()
        db.close()
