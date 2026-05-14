from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ResearchTopic, ReviewEvidence, ReviewRun
from ..settings import settings
from .review_utils import safe_json_dumps, safe_json_loads
from .search_tracing import log_llm_trace


def build_review_plan(
    db: Session,
    *,
    review_run: ReviewRun,
    topic: ResearchTopic,
    evidence_items: list[ReviewEvidence],
    max_sections: int = 5,
) -> dict:
    cards = []
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        conf = data.get("confidence")
        if not isinstance(conf, (int, float)):
            conf = ev.confidence
        cards.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "year": ev.year,
                "research_problem": data.get("research_problem", ""),
                "method": data.get("method", ""),
                "data_or_benchmark": data.get("data_or_benchmark", ""),
                "main_findings": data.get("main_findings", []),
                "limitations": data.get("limitations", []),
                "key_terms": data.get("key_terms", []),
                "confidence": conf,
            }
        )

    system_prompt = (
        "You plan a concise academic literature review from structured evidence cards. "
        "Return one valid JSON object only. Use only the provided evidence cards."
    )

    user_text = (
        f"Topic title: {topic.title}\n"
        f"Topic description: {topic.description}\n\n"
        f"Create at most {max_sections} sections.\n"
        "Rules:\n"
        "- Each section must have a clear academic purpose.\n"
        "- Each section must include 2-4 guiding questions.\n"
        "- Each section must list relevant evidence_ids from the provided cards.\n"
        "- Add warnings for missing coverage.\n"
        "- Add must_not_claim rules to prevent unsupported claims.\n\n"
        "Return JSON schema:\n"
        "{\n"
        '  "sections": [{"title": "string", "purpose": "string", "questions": ["string"], "evidence_ids": [1, 2]}],\n'
        '  "warnings": ["string"],\n'
        '  "must_not_claim": ["string"]\n'
        "}\n\n"
        f"Evidence cards:\n{safe_json_dumps(cards)}"
    )

    output, usage = chat_json(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.openai_review_model,
        temperature=0.2,
    )

    if not isinstance(output.get("sections"), list) or not output["sections"]:
        output = fallback_review_plan(evidence_items, max_sections=max_sections)

    output = normalize_review_plan(output, evidence_items, max_sections=max_sections)

    review_run.plan_json = safe_json_dumps(output)
    review_run.section_count = len(output.get("sections", []))
    db.add(review_run)

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        review_run_id=review_run.id,
        stage="review_plan",
        model=usage.get("model", settings.openai_review_model),
        input_data={
            "review_run_id": review_run.id,
            "evidence_count": len(evidence_items),
            "max_sections": max_sections,
        },
        output_data={
            "section_count": len(output.get("sections", [])),
            "warnings": output.get("warnings", []),
        },
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    return output


def normalize_review_plan(plan: dict, evidence_items: list[ReviewEvidence], max_sections: int) -> dict:
    valid_ids = {ev.id for ev in evidence_items}
    normalized_sections = []

    for section in plan.get("sections", [])[:max_sections]:
        evidence_ids = []
        for eid in section.get("evidence_ids", []):
            try:
                eid_int = int(eid)
            except (TypeError, ValueError):
                continue
            if eid_int in valid_ids and eid_int not in evidence_ids:
                evidence_ids.append(eid_int)

        if not evidence_ids:
            evidence_ids = list(valid_ids)

        raw_q = section.get("questions", [])
        if isinstance(raw_q, list):
            questions = [str(q) for q in raw_q if q is not None]
        else:
            questions = []

        normalized_sections.append(
            {
                "title": section.get("title") or "Untitled Section",
                "purpose": section.get("purpose") or "",
                "questions": questions,
                "evidence_ids": evidence_ids,
            }
        )

    if not normalized_sections:
        return fallback_review_plan(evidence_items, max_sections=max_sections)

    return {
        "sections": normalized_sections,
        "warnings": plan.get("warnings") if isinstance(plan.get("warnings"), list) else [],
        "must_not_claim": plan.get("must_not_claim") if isinstance(plan.get("must_not_claim"), list) else [],
    }


def fallback_review_plan(evidence_items: list[ReviewEvidence], max_sections: int = 5) -> dict:
    ids = [ev.id for ev in evidence_items]
    sections = [
        {
            "title": "Background and Motivation",
            "purpose": "Introduce the research area and explain why the topic matters.",
            "questions": ["What problem does this body of work address?"],
            "evidence_ids": ids,
        },
        {
            "title": "Methods and Technical Approaches",
            "purpose": "Compare the main methodological patterns.",
            "questions": ["What methods are commonly used?", "How do the approaches differ?"],
            "evidence_ids": ids,
        },
        {
            "title": "Key Findings and Comparative Insights",
            "purpose": "Synthesize main findings and comparisons.",
            "questions": ["What findings are reported?", "Where do the papers agree or differ?"],
            "evidence_ids": ids,
        },
        {
            "title": "Limitations and Research Gaps",
            "purpose": "Identify limitations and open problems.",
            "questions": ["What limitations remain?", "What future work is suggested?"],
            "evidence_ids": ids,
        },
    ][:max_sections]

    return {
        "sections": sections,
        "warnings": ["Used fallback review plan because the model did not return valid sections."],
        "must_not_claim": ["Do not claim findings that are not supported by evidence cards."],
    }
