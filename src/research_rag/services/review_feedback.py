from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import ReviewHumanFeedback, ReviewRun
from .review_utils import safe_json_dumps, safe_json_loads


VALID_ISSUE_TAGS = {
    "unsupported_claim",
    "missing_citation",
    "weak_structure",
    "too_generic",
    "too_verbose",
    "missing_key_paper",
    "wrong_method_description",
    "poor_academic_style",
}


def _validate_rating(value: int | None) -> int | None:
    if value is None:
        return None
    value = int(value)
    if value < 1 or value > 5:
        raise ValueError("Ratings must be between 1 and 5.")
    return value


def save_review_feedback(
    db: Session,
    *,
    review_run: ReviewRun,
    user_id: int,
    evaluation_run_id: int | None = None,
    rating_overall: int | None = None,
    rating_structure: int | None = None,
    rating_evidence: int | None = None,
    rating_writing: int | None = None,
    rating_citation_quality: int | None = None,
    accepted: bool | None = None,
    edited: bool = False,
    feedback_text: str = "",
    edited_review: str = "",
    issue_tags: list[str] | None = None,
) -> ReviewHumanFeedback:
    issue_tags = issue_tags or []
    clean_tags = [tag for tag in issue_tags if tag in VALID_ISSUE_TAGS]

    row = ReviewHumanFeedback(
        review_run_id=review_run.id,
        evaluation_run_id=evaluation_run_id,
        user_id=user_id,
        topic_id=review_run.topic_id,
        rating_overall=_validate_rating(rating_overall),
        rating_structure=_validate_rating(rating_structure),
        rating_evidence=_validate_rating(rating_evidence),
        rating_writing=_validate_rating(rating_writing),
        rating_citation_quality=_validate_rating(rating_citation_quality),
        accepted=accepted,
        edited=bool(edited),
        feedback_text=feedback_text or "",
        edited_review=edited_review or "",
        issue_tags_json=safe_json_dumps(clean_tags),
    )

    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def serialize_review_feedback(row: ReviewHumanFeedback) -> dict:
    tags = safe_json_loads(row.issue_tags_json, [])
    if not isinstance(tags, list):
        tags = []
    return {
        "id": row.id,
        "review_run_id": row.review_run_id,
        "evaluation_run_id": row.evaluation_run_id,
        "rating_overall": row.rating_overall,
        "rating_structure": row.rating_structure,
        "rating_evidence": row.rating_evidence,
        "rating_writing": row.rating_writing,
        "rating_citation_quality": row.rating_citation_quality,
        "accepted": row.accepted,
        "edited": row.edited,
        "feedback_text": row.feedback_text,
        "edited_review": row.edited_review,
        "issue_tags": [str(t) for t in tags],
        "created_at": row.created_at,
    }
