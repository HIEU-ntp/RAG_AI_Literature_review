from datetime import datetime

from research_rag.db import get_session_factory


def _session():
    return get_session_factory()()


def _create_user(db, email="rh@example.com"):
    from research_rag.models import User

    user = User(
        email=email,
        full_name="RH User",
        password_hash="test",
        is_admin=False,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def _create_topic(db, user, title="T1"):
    from research_rag.models import ResearchTopic

    topic = ResearchTopic(
        user_id=user.id,
        title=title,
        description="Topic for review history tests.",
    )
    db.add(topic)
    db.flush()
    return topic


def _create_review_bundle(db, user, topic, *, stage="review_extract"):
    from research_rag.models import LLMTrace, ReviewEvidence, ReviewRun, ReviewSectionDraft

    run = ReviewRun(
        user_id=user.id,
        topic_id=topic.id,
        mode="evidence_first",
        model="gpt-4o-mini",
        status="completed",
        paper_count=1,
        evidence_count=1,
        section_count=1,
        final_review="# Hello",
        created_at=datetime.utcnow(),
        finished_at=datetime.utcnow(),
        latency_ms=10,
    )
    db.add(run)
    db.flush()

    ev = ReviewEvidence(
        review_run_id=run.id,
        user_id=user.id,
        topic_id=topic.id,
        reading_list_item_id=None,
        paper_id=None,
        title="Paper",
        year="2024",
        evidence_json="{}",
        warnings_json="[]",
        confidence=0.9,
    )
    db.add(ev)
    db.flush()

    sec = ReviewSectionDraft(
        review_run_id=run.id,
        section_order=1,
        title="Intro",
        purpose="",
        questions_json="[]",
        evidence_ids_json="[]",
        section_text="Text",
        citations_json="[]",
        verification_json="{}",
        warnings_json="[]",
        status="verified",
    )
    db.add(sec)

    tr = LLMTrace(
        search_run_id=None,
        review_run_id=run.id,
        user_id=user.id,
        topic_id=topic.id,
        stage=stage,
        model="gpt-4o-mini",
        input_json="{}",
        output_json="{}",
        prompt_tokens=1000,
        completion_tokens=500,
        total_tokens=1500,
        latency_ms=12,
        error="",
    )
    db.add(tr)
    db.commit()
    db.refresh(run)
    return run


def test_list_review_runs_returns_current_user_runs(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user_a = _create_user(db, "a@example.com")
        user_b = _create_user(db, "b@example.com")
        topic_a = _create_topic(db, user_a, "TA")
        topic_b = _create_topic(db, user_b, "TB")
        _create_review_bundle(db, user_a, topic_a)
        _create_review_bundle(db, user_b, topic_b)

        app.dependency_overrides[get_current_user] = lambda: user_a
        try:
            response = client.get(f"/review-runs?topic_id={topic_a.id}")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert len(data["items"]) == 1
        assert data["items"][0]["topic_id"] == topic_a.id
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_review_run_detail_includes_traces(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "detail@example.com")
        topic = _create_topic(db, user)
        run = _create_review_bundle(db, user, topic, stage="review_extract")

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.get(f"/review-runs/{run.id}?include_traces=true")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == run.id
        assert len(data["evidence"]) == 1
        assert len(data["sections"]) == 1
        assert len(data["traces"]) == 1
        assert data["traces"][0]["stage"] == "review_extract"
        assert "cost" in data
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_review_run_detail_omit_traces_when_include_traces_false(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "notrace@example.com")
        topic = _create_topic(db, user)
        run = _create_review_bundle(db, user, topic, stage="review_extract")

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.get(f"/review-runs/{run.id}?include_traces=false")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["traces"] == []
        assert len(data["evidence"]) == 1
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_delete_review_run_forbidden_for_other_user(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewRun

    db = _session()
    try:
        user_a = _create_user(db, "own2@example.com")
        user_b = _create_user(db, "oth2@example.com")
        topic = _create_topic(db, user_a)
        run = _create_review_bundle(db, user_a, topic)

        app.dependency_overrides[get_current_user] = lambda: user_b
        try:
            response = client.delete(f"/review-runs/{run.id}")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 404
        assert db.query(ReviewRun).filter(ReviewRun.id == run.id).count() == 1
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_review_run_detail_forbidden_for_other_user(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user_a = _create_user(db, "owner@example.com")
        user_b = _create_user(db, "other@example.com")
        topic = _create_topic(db, user_a)
        run = _create_review_bundle(db, user_a, topic)

        app.dependency_overrides[get_current_user] = lambda: user_b
        try:
            response = client.get(f"/review-runs/{run.id}")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_review_run_traces_forbidden_for_other_user(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user_a = _create_user(db, "ta_owner@example.com")
        user_b = _create_user(db, "ta_other@example.com")
        topic = _create_topic(db, user_a)
        run = _create_review_bundle(db, user_a, topic)

        app.dependency_overrides[get_current_user] = lambda: user_b
        try:
            response = client.get(f"/review-runs/{run.id}/traces")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_review_run_traces_returns_only_matching_review_run(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "traces@example.com")
        topic = _create_topic(db, user)
        run_1 = _create_review_bundle(db, user, topic, stage="review_extract")
        _create_review_bundle(db, user, topic, stage="review_plan")

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.get(f"/review-runs/{run_1.id}/traces")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["stage"] == "review_extract"
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_delete_review_run_removes_children_and_traces(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import LLMTrace, ReviewEvidence, ReviewRun, ReviewSectionDraft

    db = _session()
    try:
        user = _create_user(db, "del@example.com")
        topic = _create_topic(db, user)
        run = _create_review_bundle(db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.delete(f"/review-runs/{run.id}")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        assert response.json()["status"] == "deleted"
        assert db.query(ReviewRun).filter(ReviewRun.id == run.id).count() == 0
        assert db.query(ReviewEvidence).filter(ReviewEvidence.review_run_id == run.id).count() == 0
        assert db.query(ReviewSectionDraft).filter(ReviewSectionDraft.review_run_id == run.id).count() == 0
        assert db.query(LLMTrace).filter(LLMTrace.review_run_id == run.id).count() == 0
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_aggregate_review_run_cost(monkeypatch, tmp_path):
    import research_rag.db as dbm
    import research_rag.settings as sm

    db_path = tmp_path / "cost.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    sm.get_settings.cache_clear()
    sm.settings = sm.get_settings()
    dbm.settings = sm.settings
    dbm.reset_db_engine()

    from research_rag.db import Base, get_engine

    Base.metadata.create_all(bind=get_engine())

    from research_rag.models import LLMTrace, ReviewRun
    from research_rag.services.review_costing import aggregate_review_run_cost

    db = _session()
    try:
        user = _create_user(db, "cost@example.com")
        topic = _create_topic(db, user)
        run = ReviewRun(
            user_id=user.id,
            topic_id=topic.id,
            mode="evidence_first",
            model="gpt-4o-mini",
            status="completed",
            created_at=datetime.utcnow(),
        )
        db.add(run)
        db.flush()

        db.add(
            LLMTrace(
                search_run_id=None,
                review_run_id=run.id,
                user_id=user.id,
                topic_id=topic.id,
                stage="review_extract",
                model="gpt-4o-mini",
                input_json="{}",
                output_json="{}",
                prompt_tokens=1000,
                completion_tokens=500,
                total_tokens=1500,
                latency_ms=1,
            )
        )
        db.add(
            LLMTrace(
                search_run_id=None,
                review_run_id=run.id,
                user_id=user.id,
                topic_id=topic.id,
                stage="review_plan",
                model="gpt-4o-mini",
                input_json="{}",
                output_json="{}",
                prompt_tokens=2000,
                completion_tokens=1000,
                total_tokens=3000,
                latency_ms=2,
            )
        )
        db.commit()

        result = aggregate_review_run_cost(db, review_run_id=run.id)
        assert result["trace_count"] == 2
        assert result["total_prompt_tokens"] == 3000
        assert result["total_completion_tokens"] == 1500
        assert result["estimated_cost_usd"] > 0
    finally:
        db.close()
