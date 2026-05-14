from research_rag.models import LLMTrace, ReviewSectionDraft

from tests.test_literature_review_v2 import (
    _apply_llm_mocks,
    _create_paper,
    _create_reading_item,
    _create_topic,
    _create_user,
    _session,
)


def test_literature_review_v2_creates_section_drafts(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "sections1@example.com")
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
        assert data["section_count"] == 2
        assert len(data["sections"]) == 2
        assert data["metrics"]["average_supported_paragraph_ratio"] == 1.0

        db.expire_all()
        assert db.query(ReviewSectionDraft).count() == 2
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_review_run_detail_returns_sections(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "sections2@example.com")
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
                },
            )
            review_run_id = response.json()["review_run_id"]

            detail = client.get(f"/review-runs/{review_run_id}")
        finally:
            app.dependency_overrides.clear()

        assert detail.status_code == 200
        data = detail.json()
        assert data["id"] == review_run_id
        assert len(data["sections"]) == 2
        assert data["sections"][0]["verification"]["overall_status"] == "SUPPORTED"
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_literature_review_v2_saves_phase2_llm_traces(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "sections3@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client.post(
                "/literature-review-v2",
                json={"topic_id": topic.id, "mode": "evidence_first", "max_sections": 2},
            )
        finally:
            app.dependency_overrides.clear()

        db.expire_all()
        stages = {t.stage for t in db.query(LLMTrace).all()}
        assert "review_extract" in stages
        assert "review_plan" in stages
        assert "review_synthesize" in stages
        assert "review_verify" in stages
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_delete_topic_removes_review_section_drafts(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewEvidence, ReviewRun

    _apply_llm_mocks(monkeypatch)

    db = _session()
    try:
        user = _create_user(db, "sections4@example.com")
        topic = _create_topic(db, user)
        paper = _create_paper(db)
        _create_reading_item(db, user, topic, paper)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            client.post(
                "/literature-review-v2",
                json={"topic_id": topic.id, "mode": "evidence_first", "max_sections": 2},
            )
            db.expire_all()
            assert db.query(ReviewSectionDraft).count() > 0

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
