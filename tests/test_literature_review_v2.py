from research_rag.db import get_session_factory


def _session():
    return get_session_factory()()


def _create_user(db, email="lr2@example.com"):
    from research_rag.models import User

    user = User(
        email=email,
        full_name="LR2 User",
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
        title="Test Topic LR2",
        description="Topic description for literature review v2 tests.",
    )
    db.add(topic)
    db.flush()
    return topic


def _create_paper(db):
    from research_rag.models import Paper

    paper = Paper(
        provider="test",
        provider_id="lr2-paper-1",
        title="Test Paper",
        abstract="Abstract text for retrieval and evidence extraction.",
        year="2024",
        authors="A. Researcher",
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
        relevance_summary="Highly relevant.",
        relevance_score=0.95,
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
            "relevance_to_topic": "Relevant to the topic.",
            "key_terms": ["rag", "literature review"],
            "supported_claims": [
                {
                    "claim": "Finding A",
                    "supporting_chunk_ids": ["paper-1-abstract"],
                }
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


def fake_chat_text(*args, **kwargs):
    return (
        "The literature indicates that retrieval-augmented approaches are increasingly used "
        "to support evidence-grounded writing [1]. However, current systems still face "
        "limitations in citation grounding and review structure [1].",
        {
            "model": "gpt-4o-mini",
            "prompt_tokens": 20,
            "completion_tokens": 20,
            "total_tokens": 40,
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
            "must_not_claim": ["Do not claim superiority without direct evidence."],
        },
        {
            "model": "gpt-4o-mini",
            "prompt_tokens": 10,
            "completion_tokens": 10,
            "total_tokens": 20,
            "latency_ms": 1,
        },
    )


def fake_verify_chat_json(*args, **kwargs):
    return (
        {
            "overall_status": "SUPPORTED",
            "supported_paragraph_ratio": 1.0,
            "issues": [],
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
    monkeypatch.setattr(
        "research_rag.services.review_synthesis.chat_text",
        fake_chat_text,
    )
    monkeypatch.setattr(
        "research_rag.services.review_verification.chat_json",
        fake_verify_chat_json,
    )


def test_literature_review_v2_returns_review_run_id(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db)
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                "/literature-review-v2",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "save_to_topic": True,
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["review_run_id"] > 0
        assert data["status"] == "completed"
        assert data["paper_count"] == 1
        assert data["evidence_count"] == 1
        assert data["section_count"] >= 1
        assert len(data.get("sections", [])) >= 1
        assert "review" in data
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_literature_review_v2_persists_review_run_and_evidence(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewEvidence, ReviewRun, ReviewSectionDraft

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "persist@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client.post(
                "/literature-review-v2",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "save_to_topic": True,
                },
            )
        finally:
            app.dependency_overrides.clear()

        db.expire_all()
        assert db.query(ReviewRun).count() == 1
        assert db.query(ReviewEvidence).count() == 1
        assert db.query(ReviewSectionDraft).count() >= 1

        run = db.query(ReviewRun).first()
        assert run.status == "completed"
        assert run.final_review
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_get_review_run_detail_returns_evidence(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "detail@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                "/literature-review-v2",
                json={"topic_id": topic.id, "mode": "evidence_first"},
            )
            review_run_id = response.json()["review_run_id"]

            detail = client.get(f"/review-runs/{review_run_id}")
        finally:
            app.dependency_overrides.clear()

        assert detail.status_code == 200
        data = detail.json()
        assert data["id"] == review_run_id
        assert len(data["evidence"]) == 1
        assert len(data.get("sections", [])) >= 1
        assert data["final_review"]
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_literature_review_v2_handles_no_saved_papers(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "empty@example.com")
        topic = _create_topic(db, user)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                "/literature-review-v2",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "empty"
        assert data["paper_count"] == 0
        assert data.get("section_count", 0) == 0
        assert data.get("sections") == []
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_delete_topic_removes_review_runs_and_evidence(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewEvidence, ReviewRun, ReviewSectionDraft

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "deltopic@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client.post(
                "/literature-review-v2",
                json={"topic_id": topic.id, "mode": "evidence_first"},
            )
            db.expire_all()
            assert db.query(ReviewRun).count() == 1
            assert db.query(ReviewEvidence).count() == 1
            assert db.query(ReviewSectionDraft).count() >= 1

            response = client.delete(f"/topics/{topic.id}")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        db.expire_all()
        assert db.query(ReviewSectionDraft).count() == 0
        assert db.query(ReviewEvidence).count() == 0
        assert db.query(ReviewRun).count() == 0
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_literature_review_v2_rejects_max_sections_out_of_range(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "maxsec@example.com")
        topic = _create_topic(db, user)
        db.commit()

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            r0 = client.post(
                "/literature-review-v2",
                json={"topic_id": topic.id, "mode": "evidence_first", "max_sections": 0},
            )
            r7 = client.post(
                "/literature-review-v2",
                json={"topic_id": topic.id, "mode": "evidence_first", "max_sections": 7},
            )
        finally:
            app.dependency_overrides.clear()

        assert r0.status_code == 400
        d0 = r0.json().get("detail")
        assert "max_sections" in (d0 if isinstance(d0, str) else str(d0)).lower()
        assert r7.status_code == 400
        d7 = r7.json().get("detail")
        assert "max_sections" in (d7 if isinstance(d7, str) else str(d7)).lower()
    finally:
        app.dependency_overrides.clear()
        db.close()
