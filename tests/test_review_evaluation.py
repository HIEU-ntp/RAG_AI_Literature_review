from research_rag.db import get_session_factory
from research_rag.services.review_evaluation import (
    compute_citation_metrics,
    evaluate_review_run,
    extract_paper_citations,
)


def _session():
    return get_session_factory()()


def _create_user(db, email="p7@example.com"):
    from research_rag.models import User

    user = User(
        email=email,
        full_name="P7 User",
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
        title="Phase7 Topic",
        description="Topic for evaluation tests.",
    )
    db.add(topic)
    db.flush()
    return topic


def _create_completed_review_run(db, user, topic, *, final_review: str, paper_id: int = 1):
    from research_rag.models import ReviewEvidence, ReviewRun, ReviewSectionDraft

    run = ReviewRun(
        user_id=user.id,
        topic_id=topic.id,
        mode="evidence_first",
        status="completed",
        final_review=final_review,
        paper_count=1,
        evidence_count=1,
        section_count=1,
        plan_status="completed",
    )
    db.add(run)
    db.flush()

    ev = ReviewEvidence(
        review_run_id=run.id,
        user_id=user.id,
        topic_id=topic.id,
        paper_id=paper_id,
        title="Test Paper",
        year="2024",
        confidence=0.9,
        evidence_json='{"method": "test"}',
        warnings_json="[]",
    )
    db.add(ev)
    db.flush()

    section = ReviewSectionDraft(
        review_run_id=run.id,
        section_order=1,
        title="Background",
        section_text="Section with support.",
        status="verified",
        verification_json=(
            '{"overall_status": "SUPPORTED", "supported_paragraph_ratio": 0.9, '
            '"issues": [{"status": "SUPPORTED"}]}'
        ),
    )
    db.add(section)
    db.commit()
    db.refresh(run)
    return run


def test_extract_paper_citations():
    text = "This claim is supported [1]. Another is supported [2; 3]."
    citations = extract_paper_citations(text)
    assert len(citations) == 2
    assert citations[0]["paper_ids"] == [1]
    assert citations[1]["paper_ids"] == [2, 3]


def test_evaluate_review_run_computes_citation_metrics(client):
    db = _session()
    try:
        user = _create_user(db, "cite@example.com")
        topic = _create_topic(db, user)
        run = _create_completed_review_run(
            db, user, topic, final_review="Finding one [1] and two [1].", paper_id=1
        )
        from research_rag.models import ReviewEvidence

        evidence = (
            db.query(ReviewEvidence).filter(ReviewEvidence.review_run_id == run.id).all()
        )
        metrics = compute_citation_metrics(run, evidence)
        assert metrics["citation_validity"] == 1.0
        assert metrics["evidence_coverage"] > 0
    finally:
        db.close()


def test_evaluate_review_run_computes_verification_metrics(client):
    db = _session()
    try:
        from research_rag.models import ReviewSectionDraft
        from research_rag.services.review_evaluation import compute_verification_metrics

        user = _create_user(db, "ver@example.com")
        topic = _create_topic(db, user)
        run = _create_completed_review_run(db, user, topic, final_review="Text [1].")
        sections = (
            db.query(ReviewSectionDraft)
            .filter(ReviewSectionDraft.review_run_id == run.id)
            .all()
        )
        metrics = compute_verification_metrics(sections)
        assert metrics["average_supported_paragraph_ratio"] >= 0.9
        assert metrics["unsupported_issue_rate"] == 0.0
    finally:
        db.close()


def test_evaluate_review_run_saves_metric_rows(client):
    db = _session()
    try:
        from research_rag.models import ReviewEvaluationRun, ReviewMetric

        user = _create_user(db, "metrics@example.com")
        topic = _create_topic(db, user)
        run = _create_completed_review_run(db, user, topic, final_review="Claim [1].")

        evaluation = evaluate_review_run(db, review_run=run, include_llm_judge=False)
        assert evaluation.id > 0
        assert db.query(ReviewEvaluationRun).filter(ReviewEvaluationRun.id == evaluation.id).count() == 1
        assert (
            db.query(ReviewMetric)
            .filter(ReviewMetric.evaluation_run_id == evaluation.id)
            .count()
            >= 5
        )
    finally:
        db.close()


def test_review_evaluation_endpoint_requires_completed_run(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewRun

    db = _session()
    try:
        user = _create_user(db, "incomplete@example.com")
        topic = _create_topic(db, user)
        run = ReviewRun(
            user_id=user.id,
            topic_id=topic.id,
            mode="evidence_first",
            status="planned",
            final_review="",
        )
        db.add(run)
        db.commit()

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                f"/review-runs/{run.id}/evaluate",
                json={"include_llm_judge": False},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 400
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_other_user_cannot_evaluate_review_run(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        owner = _create_user(db, "owner-p7@example.com")
        other = _create_user(db, "other-p7@example.com")
        topic = _create_topic(db, owner)
        run = _create_completed_review_run(db, owner, topic, final_review="Text [1].")

        app.dependency_overrides[get_current_user] = lambda: other
        try:
            response = client.post(
                f"/review-runs/{run.id}/evaluate",
                json={"include_llm_judge": False},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_evaluate_review_run_endpoint_computes_citation_metrics(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "endpoint-cite@example.com")
        topic = _create_topic(db, user)
        run = _create_completed_review_run(
            db, user, topic, final_review="Finding one [1] and two [1].", paper_id=1
        )

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                f"/review-runs/{run.id}/evaluate",
                json={"include_llm_judge": False, "force": True},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["metrics"]["citation"]["citation_validity"] == 1.0
        assert data["metrics"]["citation"]["evidence_coverage"] > 0
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_compare_review_runs_endpoint(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "compare@example.com")
        topic = _create_topic(db, user)
        run_a = _create_completed_review_run(
            db, user, topic, final_review="Low coverage [1].", paper_id=1
        )
        run_b = _create_completed_review_run(
            db, user, topic, final_review="Better [1] and [2].", paper_id=1
        )
        from research_rag.models import ReviewEvidence

        ev_b = ReviewEvidence(
            review_run_id=run_b.id,
            user_id=user.id,
            topic_id=topic.id,
            paper_id=2,
            title="Paper 2",
            year="2024",
            confidence=0.8,
            evidence_json="{}",
            warnings_json="[]",
        )
        db.add(ev_b)
        db.commit()

        evaluate_review_run(db, review_run=run_a, include_llm_judge=False)
        evaluate_review_run(db, review_run=run_b, include_llm_judge=False)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.get(f"/review-runs/compare?run_a={run_a.id}&run_b={run_b.id}")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["run_a"] == run_a.id
        assert data["run_b"] == run_b.id
        assert data.get("error") is None
        assert "overall_quality_score_delta" in data
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_export_review_evaluation_endpoint(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "export@example.com")
        topic = _create_topic(db, user)
        run = _create_completed_review_run(db, user, topic, final_review="Text [1].")
        evaluate_review_run(db, review_run=run, include_llm_judge=False)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.get(f"/review-runs/{run.id}/evaluation/export")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["review_run_id"] == run.id
        assert data["evaluation"]["metrics"]["citation"]["citation_validity"] == 1.0
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_llm_judge_reruns_when_prior_evaluation_lacked_judge(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.settings import settings

    db = _session()
    try:
        user = _create_user(db, "judge-upgrade@example.com")
        topic = _create_topic(db, user)
        run = _create_completed_review_run(db, user, topic, final_review="Supported [1].")
        evaluate_review_run(db, review_run=run, include_llm_judge=False)

        def fake_judge(db, *, review_run):
            return {
                "scores": {"structure": 5},
                "overall_score": 5,
                "strengths": [],
                "weaknesses": [],
                "recommended_fixes": [],
            }

        monkeypatch.setattr(settings, "review_enable_llm_judge", True)
        monkeypatch.setattr("research_rag.api.judge_review_quality", fake_judge)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                f"/review-runs/{run.id}/evaluate",
                json={"include_llm_judge": True, "force": False},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        assert response.json()["include_llm_judge"] is True
        assert response.json()["judge"].get("overall_score") == 5
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_optional_llm_judge_is_mocked_and_saved(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.settings import settings

    db = _session()
    try:
        user = _create_user(db, "judge@example.com")
        topic = _create_topic(db, user)
        run = _create_completed_review_run(db, user, topic, final_review="Supported [1].")

        def fake_judge(db, *, review_run):
            return {
                "scores": {"structure": 4},
                "overall_score": 4,
                "strengths": ["Clear"],
                "weaknesses": [],
                "recommended_fixes": [],
            }

        monkeypatch.setattr(settings, "review_enable_llm_judge", True)
        monkeypatch.setattr(
            "research_rag.api.judge_review_quality",
            fake_judge,
        )

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                f"/review-runs/{run.id}/evaluate",
                json={"include_llm_judge": True, "force": True},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["include_llm_judge"] is True
        assert data["judge"].get("overall_score") == 4
    finally:
        app.dependency_overrides.clear()
        db.close()
