from research_rag.db import get_session_factory


def _session():
    return get_session_factory()()


def _create_user(db, email="fb@example.com"):
    from research_rag.models import User

    user = User(
        email=email,
        full_name="FB User",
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
        title="Feedback Topic",
        description="Topic for feedback tests.",
    )
    db.add(topic)
    db.flush()
    return topic


def _create_review_run(db, user, topic):
    from research_rag.models import ReviewRun

    run = ReviewRun(
        user_id=user.id,
        topic_id=topic.id,
        mode="evidence_first",
        status="completed",
        final_review="Review text [1].",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def test_save_review_feedback(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "save-fb@example.com")
        topic = _create_topic(db, user)
        run = _create_review_run(db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                f"/review-runs/{run.id}/feedback",
                json={
                    "rating_overall": 5,
                    "rating_structure": 4,
                    "rating_evidence": 4,
                    "rating_writing": 5,
                    "rating_citation_quality": 4,
                    "accepted": True,
                    "feedback_text": "Useful review.",
                    "issue_tags": [],
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["rating_overall"] == 5
        assert data["accepted"] is True
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_feedback_rating_must_be_between_1_and_5(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db, "rating@example.com")
        topic = _create_topic(db, user)
        run = _create_review_run(db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                f"/review-runs/{run.id}/feedback",
                json={"rating_overall": 6},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 400
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_feedback_issue_tags_are_sanitized(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import ReviewHumanFeedback

    db = _session()
    try:
        user = _create_user(db, "tags@example.com")
        topic = _create_topic(db, user)
        run = _create_review_run(db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                f"/review-runs/{run.id}/feedback",
                json={
                    "rating_overall": 4,
                    "issue_tags": ["weak_structure", "invalid_tag_xyz"],
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        assert response.json()["issue_tags"] == ["weak_structure"]

        row = (
            db.query(ReviewHumanFeedback)
            .filter(ReviewHumanFeedback.review_run_id == run.id)
            .first()
        )
        assert row is not None
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_other_user_cannot_feedback_review_run(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        owner = _create_user(db, "owner-fb@example.com")
        other = _create_user(db, "other-fb@example.com")
        topic = _create_topic(db, owner)
        run = _create_review_run(db, owner, topic)

        app.dependency_overrides[get_current_user] = lambda: other
        try:
            response = client.post(
                f"/review-runs/{run.id}/feedback",
                json={"rating_overall": 3},
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()
        db.close()
