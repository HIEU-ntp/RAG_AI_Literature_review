from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..models import ReviewEvidence, ReviewRun
from ..settings import settings
from .review_planning import build_review_plan
from .review_utils import safe_json_dumps, safe_json_loads


def validate_review_plan(
    plan: dict,
    valid_evidence_ids: set[int],
    max_sections: int = 6,
) -> tuple[dict, list[str]]:
    warnings: list[str] = []

    if not isinstance(plan, dict):
        raise ValueError("Plan must be a JSON object.")

    sections = plan.get("sections")
    if not isinstance(sections, list) or not sections:
        raise ValueError("Plan must contain at least one section.")

    if len(sections) > max_sections:
        warnings.append(f"Plan has more than {max_sections} sections. Extra sections were removed.")
        sections = sections[:max_sections]

    normalized_sections = []

    for idx, section in enumerate(sections, start=1):
        if not isinstance(section, dict):
            warnings.append(f"Section {idx} was ignored because it is not an object.")
            continue

        title = str(section.get("title") or "").strip()
        if not title:
            title = f"Section {idx}"
            warnings.append(f"Section {idx} had no title and was renamed.")

        purpose = str(section.get("purpose") or "").strip()

        questions = section.get("questions", [])
        if not isinstance(questions, list):
            questions = []
            warnings.append(f"Section {idx} questions were invalid and reset to empty list.")
        questions = [str(q).strip() for q in questions if str(q).strip()][:4]

        raw_evidence_ids = section.get("evidence_ids", [])
        if not isinstance(raw_evidence_ids, list):
            raw_evidence_ids = []

        evidence_ids: list[int] = []
        for eid in raw_evidence_ids:
            try:
                eid_int = int(eid)
            except (TypeError, ValueError):
                continue
            if eid_int in valid_evidence_ids and eid_int not in evidence_ids:
                evidence_ids.append(eid_int)

        if not evidence_ids:
            evidence_ids = sorted(valid_evidence_ids)
            warnings.append(f"Section '{title}' had no valid evidence_ids; all evidence was assigned.")

        normalized_sections.append(
            {
                "title": title,
                "purpose": purpose,
                "questions": questions,
                "evidence_ids": evidence_ids,
            }
        )

    if not normalized_sections:
        raise ValueError("No valid sections remain after validation.")

    must_not_claim = plan.get("must_not_claim", [])
    if not isinstance(must_not_claim, list):
        must_not_claim = []
        warnings.append("must_not_claim was invalid and reset to empty list.")
    must_not_claim = [str(item).strip() for item in must_not_claim if str(item).strip()]

    plan_warnings = plan.get("warnings", [])
    if not isinstance(plan_warnings, list):
        plan_warnings = []
    plan_warnings = [str(item).strip() for item in plan_warnings if str(item).strip()]

    normalized = {
        "sections": normalized_sections,
        "warnings": plan_warnings,
        "must_not_claim": must_not_claim,
    }

    return normalized, warnings


def approve_review_plan(
    db: Session,
    *,
    review_run: ReviewRun,
    plan: dict,
    approval_notes: str = "",
) -> tuple[ReviewRun, list[str]]:
    valid_ids = {
        ev.id
        for ev in db.query(ReviewEvidence).filter(ReviewEvidence.review_run_id == review_run.id).all()
    }

    normalized_plan, warnings = validate_review_plan(plan, valid_ids)

    review_run.approved_plan_json = safe_json_dumps(normalized_plan)
    review_run.approval_notes = approval_notes or ""
    review_run.plan_status = "approved"
    review_run.status = "plan_approved"
    review_run.approved_at = datetime.utcnow()

    db.add(review_run)
    db.commit()
    db.refresh(review_run)

    return review_run, warnings


def get_effective_plan(review_run: ReviewRun) -> dict:
    approved_plan = safe_json_loads(getattr(review_run, "approved_plan_json", None), {})
    if isinstance(approved_plan, dict) and approved_plan.get("sections"):
        return approved_plan

    draft_plan = safe_json_loads(getattr(review_run, "plan_json", None), {})
    return draft_plan if isinstance(draft_plan, dict) else {}


def refresh_plan_after_expansion(
    db: Session,
    *,
    review_run: ReviewRun,
    max_sections: int = 5,
    replace_existing_plan: bool = True,
) -> dict:
    max_sections = max(1, min(max_sections, settings.review_hard_max_sections))

    topic = review_run.topic
    if not topic:
        raise ValueError("Topic not found for review run")

    evidence_items = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .order_by(ReviewEvidence.id.asc())
        .all()
    )

    plan = build_review_plan(
        db,
        review_run=review_run,
        topic=topic,
        evidence_items=evidence_items,
        max_sections=max_sections,
    )

    if replace_existing_plan:
        review_run.plan_json = safe_json_dumps(plan)
        review_run.approved_plan_json = "{}"
        review_run.plan_status = "needs_user_review"
        review_run.status = "planned"
        review_run.section_count = len(plan.get("sections", []))
        review_run.evidence_count = len(evidence_items)
        db.add(review_run)
        db.commit()
        db.refresh(review_run)

    return plan
