from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ReviewEvidence, ReviewGap, ReviewRun
from ..settings import settings
from .review_plan_workflow import get_effective_plan
from .review_utils import safe_json_dumps, safe_json_loads
from .search_tracing import log_llm_trace


def detect_review_gaps(
    db: Session,
    *,
    review_run: ReviewRun,
    max_gaps: int = 5,
    min_severity: float | None = None,
) -> tuple[list[ReviewGap], list[str]]:
    min_severity = (
        min_severity if min_severity is not None else settings.review_expansion_min_gap_severity
    )
    max_gaps = max(1, min(max_gaps, settings.review_hard_max_gaps))

    evidence_items = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .order_by(ReviewEvidence.id.asc())
        .all()
    )

    plan = get_effective_plan(review_run)
    if not isinstance(plan, dict):
        plan = {}

    if not evidence_items:
        return [], ["No evidence cards on this review run. Prepare a plan before detecting gaps."]

    evidence_cards = []
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        if not isinstance(data, dict):
            data = {}
        evidence_cards.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "year": ev.year,
                "confidence": ev.confidence,
                "method": data.get("method", ""),
                "data_or_benchmark": data.get("data_or_benchmark", ""),
                "main_findings": data.get("main_findings", []),
                "limitations": data.get("limitations", []),
                "key_terms": data.get("key_terms", []),
            }
        )

    system_prompt = (
        "You identify missing coverage in an academic literature review plan. "
        "Use only the provided plan and evidence cards. Return one valid JSON object only."
    )

    user_text = (
        f"Identify at most {max_gaps} important gaps with severity >= {min_severity}.\n"
        "Gap types include: missing_baseline, missing_dataset, missing_method_family, "
        "weak_section_evidence, missing_recent_work, missing_evaluation_metric.\n\n"
        "Return JSON schema:\n"
        "{\n"
        '  "gaps": [\n'
        '    {"gap_type": "string", "section_title": "string", "description": "string", '
        '"rationale": "string", "severity": 0.0, "suggested_queries": ["string"], '
        '"related_evidence_ids": [1,2]}\n'
        "  ],\n"
        '  "warnings": ["string"]\n'
        "}\n\n"
        f"Plan:\n{safe_json_dumps(plan)}\n\n"
        f"Evidence cards:\n{safe_json_dumps(evidence_cards)}"
    )

    output, usage = chat_json(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.openai_review_model,
        temperature=0.1,
    )

    if not isinstance(output, dict):
        output = {}

    raw_gaps = output.get("gaps") if isinstance(output.get("gaps"), list) else []
    warnings = output.get("warnings") if isinstance(output.get("warnings"), list) else []
    warnings = [str(w) for w in warnings]

    db.query(ReviewGap).filter(ReviewGap.review_run_id == review_run.id).delete(
        synchronize_session=False
    )

    rows: list[ReviewGap] = []
    for raw in raw_gaps[:max_gaps]:
        if not isinstance(raw, dict):
            continue
        severity = float(raw.get("severity", 0.0) or 0.0)
        if severity < min_severity:
            continue

        sq = raw.get("suggested_queries", [])
        if not isinstance(sq, list):
            sq = []
        reids = raw.get("related_evidence_ids", [])
        if not isinstance(reids, list):
            reids = []

        gap = ReviewGap(
            review_run_id=review_run.id,
            user_id=review_run.user_id,
            topic_id=review_run.topic_id,
            gap_type=str(raw.get("gap_type") or "coverage"),
            section_title=str(raw.get("section_title") or ""),
            description=str(raw.get("description") or ""),
            rationale=str(raw.get("rationale") or ""),
            severity=severity,
            suggested_queries_json=safe_json_dumps(sq),
            related_evidence_ids_json=safe_json_dumps(reids),
            status="open",
        )
        db.add(gap)
        db.flush()
        rows.append(gap)

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        review_run_id=review_run.id,
        stage="review_gap_detect",
        model=usage.get("model", settings.openai_review_model),
        input_data={"review_run_id": review_run.id, "evidence_count": len(evidence_cards)},
        output_data={"gap_count": len(rows), "warnings": warnings},
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    db.commit()
    return rows, warnings
