from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ReviewEvidence, ReviewRun, ReviewSectionDraft
from ..settings import settings
from .review_utils import safe_json_dumps, safe_json_loads, truncate_text
from .search_tracing import log_llm_trace


def judge_review_quality(db: Session, *, review_run: ReviewRun) -> dict:
    evidence_items = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .order_by(ReviewEvidence.id.asc())
        .all()
    )

    section_drafts = (
        db.query(ReviewSectionDraft)
        .filter(ReviewSectionDraft.review_run_id == review_run.id)
        .order_by(ReviewSectionDraft.section_order.asc())
        .all()
    )

    evidence_summary = []
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        if not isinstance(data, dict):
            data = {}
        evidence_summary.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "method": data.get("method", ""),
                "main_findings": data.get("main_findings", []),
                "limitations": data.get("limitations", []),
            }
        )

    section_summary = []
    for section in section_drafts:
        section_summary.append(
            {
                "title": section.title,
                "status": section.status,
                "verification": safe_json_loads(section.verification_json, {}),
            }
        )

    system_prompt = (
        "You are evaluating an AI-generated academic literature review. "
        "Use the provided review text, evidence summary, and verification summary. "
        "Return one valid JSON object only. Be conservative."
    )

    user_text = (
        "Evaluate the generated literature review on a 1-5 scale for each criterion.\n\n"
        "Criteria:\n"
        "- structure\n"
        "- evidence_grounding\n"
        "- citation_quality\n"
        "- synthesis_depth\n"
        "- academic_style\n"
        "- usefulness_for_user\n\n"
        "Return JSON schema:\n"
        "{\n"
        '  "scores": {\n'
        '    "structure": 1,\n'
        '    "evidence_grounding": 1,\n'
        '    "citation_quality": 1,\n'
        '    "synthesis_depth": 1,\n'
        '    "academic_style": 1,\n'
        '    "usefulness_for_user": 1\n'
        "  },\n"
        '  "overall_score": 1,\n'
        '  "strengths": ["string"],\n'
        '  "weaknesses": ["string"],\n'
        '  "recommended_fixes": ["string"]\n'
        "}\n\n"
        f"Review text:\n{truncate_text(review_run.final_review, settings.review_evaluation_max_review_chars)}\n\n"
        f"Evidence summary:\n{safe_json_dumps(evidence_summary)}\n\n"
        f"Section verification summary:\n{safe_json_dumps(section_summary)}"
    )

    output, usage = chat_json(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.review_judge_model,
        temperature=settings.review_judge_temperature,
    )

    if not isinstance(output, dict) or not output:
        output = {
            "scores": {},
            "overall_score": 0,
            "strengths": [],
            "weaknesses": [],
            "recommended_fixes": ["LLM judge failed to return valid JSON."],
        }

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        review_run_id=review_run.id,
        stage="review_llm_judge",
        model=usage.get("model", settings.review_judge_model),
        input_data={
            "review_run_id": review_run.id,
            "evidence_count": len(evidence_items),
            "section_count": len(section_drafts),
        },
        output_data=output,
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    return output
