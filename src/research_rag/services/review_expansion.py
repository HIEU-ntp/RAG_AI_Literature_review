from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ReviewExpansionQuery, ReviewGap, ReviewRun
from ..settings import settings
from .review_utils import safe_json_dumps, safe_json_loads
from .search_tracing import log_llm_trace


def generate_expansion_queries(
    db: Session,
    *,
    review_run: ReviewRun,
    max_queries: int = 3,
    min_gap_severity: float | None = None,
) -> list[ReviewExpansionQuery]:
    min_gap_severity = (
        min_gap_severity
        if min_gap_severity is not None
        else settings.review_expansion_min_gap_severity
    )
    max_queries = max(1, min(max_queries, settings.review_hard_max_expansion_queries))

    gaps = (
        db.query(ReviewGap)
        .filter(
            ReviewGap.review_run_id == review_run.id,
            ReviewGap.status.in_(["open", "query_generated"]),
            ReviewGap.severity >= min_gap_severity,
        )
        .order_by(ReviewGap.severity.desc(), ReviewGap.id.asc())
        .all()
    )

    if not gaps:
        return []

    gap_payload = []
    for gap in gaps:
        sq = safe_json_loads(gap.suggested_queries_json, [])
        if not isinstance(sq, list):
            sq = []
        gap_payload.append(
            {
                "gap_id": gap.id,
                "gap_type": gap.gap_type,
                "section_title": gap.section_title,
                "description": gap.description,
                "rationale": gap.rationale,
                "severity": gap.severity,
                "suggested_queries": sq,
            }
        )

    system_prompt = (
        "You generate concise academic search queries to fill literature review gaps. "
        "Return one valid JSON object only."
    )

    user_text = (
        f"Generate at most {max_queries} targeted search queries.\n"
        "Rules:\n"
        "- Each query must reference a gap_id from the input gaps.\n"
        "- Queries must be suitable for Semantic Scholar or arXiv.\n"
        "- Avoid duplicate and overly broad queries.\n\n"
        "Return JSON schema:\n"
        "{\n"
        '  "queries": [\n'
        '    {"gap_id": 1, "query_text": "string", "rationale": "string", "priority": 1}\n'
        "  ]\n"
        "}\n\n"
        f"Gaps:\n{safe_json_dumps(gap_payload)}"
    )

    output, usage = chat_json(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.openai_review_model,
        temperature=0.1,
    )

    if not isinstance(output, dict):
        output = {}

    raw_queries = output.get("queries") if isinstance(output.get("queries"), list) else []

    db.query(ReviewExpansionQuery).filter(
        ReviewExpansionQuery.review_run_id == review_run.id,
        ReviewExpansionQuery.status == "pending",
    ).delete(synchronize_session=False)

    gap_ids = {g.id for g in gaps}
    rows: list[ReviewExpansionQuery] = []

    for raw in raw_queries[:max_queries]:
        if not isinstance(raw, dict):
            continue
        try:
            gap_id = int(raw.get("gap_id"))
        except (TypeError, ValueError):
            continue
        if gap_id not in gap_ids:
            continue

        query_text = str(raw.get("query_text") or "").strip()
        if not query_text:
            continue

        try:
            priority = int(raw.get("priority", 1) or 1)
        except (TypeError, ValueError):
            priority = 1

        row = ReviewExpansionQuery(
            review_run_id=review_run.id,
            user_id=review_run.user_id,
            topic_id=review_run.topic_id,
            gap_id=gap_id,
            query_text=query_text,
            rationale=str(raw.get("rationale") or ""),
            priority=priority,
            provider="multi",
            status="pending",
        )
        db.add(row)
        db.flush()
        rows.append(row)

        gap_row = db.query(ReviewGap).filter(ReviewGap.id == gap_id).first()
        if gap_row and gap_row.status == "open":
            gap_row.status = "query_generated"
            db.add(gap_row)

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        review_run_id=review_run.id,
        stage="review_expansion_query",
        model=usage.get("model", settings.openai_review_model),
        input_data={"review_run_id": review_run.id, "gap_count": len(gaps)},
        output_data={"query_count": len(rows)},
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    db.commit()
    return rows
