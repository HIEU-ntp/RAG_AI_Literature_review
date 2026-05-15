from research_rag.db import get_session_factory


def _session():
    return get_session_factory()()


def _create_user(db, email="p4@example.com"):
    from research_rag.models import User

    user = User(
        email=email,
        full_name="P4 User",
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
        title="Phase4 Topic",
        description="Topic for plan approval tests.",
    )
    db.add(topic)
    db.flush()
    return topic


def _create_paper(db):
    from research_rag.models import Paper

    paper = Paper(
        provider="test",
        provider_id="p4-paper-1",
        title="Test Paper",
        abstract="Abstract for plan approval.",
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


def fake_chat_text(*args, **kwargs):
    return (
        "Evidence suggests progress in the area [1]. Limitations remain [1].",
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


def test_prepare_review_plan_creates_run_and_evidence_but_no_sections(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewEvidence, ReviewRun, ReviewSectionDraft

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "prep@example.com")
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
                    "max_sections": 2,
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["review_run_id"] > 0
        assert data["status"] == "planned"
        assert data["plan_status"] == "needs_user_review"
        assert data["evidence_count"] == 1
        assert data["plan"]["sections"]

        assert db.query(ReviewRun).count() == 1
        assert db.query(ReviewEvidence).count() == 1
        assert db.query(ReviewSectionDraft).count() == 0
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_approve_review_plan_stores_approved_plan(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewRun

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "appr@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            prepare_response = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "max_sections": 2,
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
            review_run_id = prepare_response.json()["review_run_id"]

            edited_plan = {
                "sections": [
                    {
                        "title": "Edited Background",
                        "purpose": "Edited purpose.",
                        "questions": ["Edited question?"],
                        "evidence_ids": [1],
                    }
                ],
                "warnings": [],
                "must_not_claim": ["Do not overclaim."],
            }

            response = client.patch(
                f"/review-runs/{review_run_id}/plan",
                json={"plan": edited_plan, "approval_notes": "Looks good."},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        pdata = response.json()
        assert pdata["plan_status"] == "approved"
        assert pdata["approved_plan"]["sections"][0]["title"] == "Edited Background"

        run = db.query(ReviewRun).filter(ReviewRun.id == review_run_id).first()
        assert run.status == "plan_approved"
        assert run.approved_plan_json
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_generate_from_approved_plan_creates_final_review(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewRun

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "gen@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            pr = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "max_sections": 2,
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
            review_run_id = pr.json()["review_run_id"]

            from research_rag.models import ReviewEvidence

            ev_row = (
                db.query(ReviewEvidence)
                .filter(ReviewEvidence.review_run_id == review_run_id)
                .first()
            )
            eid = ev_row.id if ev_row else None

            client.patch(
                f"/review-runs/{review_run_id}/plan",
                json={
                    "plan": {
                        "sections": [
                            {
                                "title": "S1",
                                "purpose": "P1",
                                "questions": ["Q1"],
                                "evidence_ids": [eid] if eid else [],
                            }
                        ],
                        "warnings": [],
                        "must_not_claim": [],
                    },
                    "approval_notes": "",
                },
            )

            response = client.post(
                f"/review-runs/{review_run_id}/generate",
                json={"save_to_topic": True, "force": False},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert data["review"]
        assert data["section_count"] >= 1
        assert len(data["sections"]) >= 1

        run = db.query(ReviewRun).filter(ReviewRun.id == review_run_id).first()
        assert run.status == "completed"
        assert run.generated_from_approved_plan is True
        assert run.final_review
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_approve_review_plan_normalizes_invalid_evidence_ids(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "norm@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            pr = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "max_sections": 2,
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
            review_run_id = pr.json()["review_run_id"]

            response = client.patch(
                f"/review-runs/{review_run_id}/plan",
                json={
                    "plan": {
                        "sections": [
                            {
                                "title": "Invalid Evidence Section",
                                "purpose": "",
                                "questions": [],
                                "evidence_ids": [999999],
                            }
                        ],
                        "warnings": [],
                        "must_not_claim": [],
                    }
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        pdata = response.json()
        assert pdata["warnings"]
        assert pdata["approved_plan"]["sections"][0]["evidence_ids"] != [999999]
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_generate_without_approved_plan_returns_400(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "nogappr@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            pr = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "max_sections": 2,
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
            review_run_id = pr.json()["review_run_id"]

            response = client.post(
                f"/review-runs/{review_run_id}/generate",
                json={"save_to_topic": True, "force": False},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 400
        assert "approve" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_other_user_cannot_approve_or_generate_review_run(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user_a = _create_user(db, "ownp4@example.com")
        user_b = _create_user(db, "othp4@example.com")
        topic = _create_topic(db, user_a)
        paper = _create_paper(db)
        _create_reading_item(db, user_a, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user_a
        try:
            pr = client.post(
                "/review-plan",
                json={
                    "topic_id": topic.id,
                    "mode": "evidence_first",
                    "max_sections": 2,
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
            run_id = pr.json()["review_run_id"]
        finally:
            app.dependency_overrides.clear()

        app.dependency_overrides[get_current_user] = lambda: user_b
        try:
            approve = client.patch(
                f"/review-runs/{run_id}/plan",
                json={"plan": {"sections": [{"title": "X", "purpose": "", "questions": [], "evidence_ids": []}]}},
            )
            generate = client.post(
                f"/review-runs/{run_id}/generate",
                json={"save_to_topic": True},
            )
        finally:
            app.dependency_overrides.clear()

        assert approve.status_code == 404
        assert generate.status_code == 404
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_literature_review_v2_one_shot_still_works(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "oneshot@example.com")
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
                    "max_sections": 2,
                    "save_to_topic": True,
                    "retrieval": {"chunk_k_per_paper": 1},
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "completed"
        assert data["review_run_id"] > 0
        assert data["sections"]
    finally:
        app.dependency_overrides.clear()
        db.close()
