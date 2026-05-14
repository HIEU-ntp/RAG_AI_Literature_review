from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ReviewEvidence, ReviewRun, ReviewSectionDraft
from ..settings import settings
from .review_utils import safe_json_dumps, safe_json_loads
from .search_tracing import log_llm_trace


def verify_section(
    db: Session,
    *,
    review_run: ReviewRun,
    draft: ReviewSectionDraft,
    evidence_by_id: dict[int, ReviewEvidence],
) -> dict:
    evidence_ids = safe_json_loads(draft.evidence_ids_json, [])
    if not isinstance(evidence_ids, list):
        evidence_ids = []

    selected_cards = []
    for eid in evidence_ids:
        try:
            eid_int = int(eid)
        except (TypeError, ValueError):
            continue
        if eid_int not in evidence_by_id:
            continue

        ev = evidence_by_id[eid_int]
        selected_cards.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "year": ev.year,
                "evidence": safe_json_loads(ev.evidence_json, {}),
            }
        )

    system_prompt = (
        "You verify whether a literature review section is supported by the provided evidence cards. "
        "Return one valid JSON object only. Be conservative and flag unsupported claims."
    )

    user_text = (
        "Verify the section below.\n\n"
        "Labels:\n"
        "- SUPPORTED: directly supported by one or more evidence cards.\n"
        "- WEAKLY_SUPPORTED: plausible but only partially supported.\n"
        "- UNSUPPORTED: not supported by the evidence cards.\n\n"
        "Return JSON schema:\n"
        "{\n"
        '  "overall_status": "SUPPORTED|WEAKLY_SUPPORTED|UNSUPPORTED",\n'
        '  "supported_paragraph_ratio": 0.0,\n'
        '  "issues": [{"text": "string", "status": "string", "reason": "string", "suggested_rewrite": "string"}],\n'
        '  "warnings": ["string"]\n'
        "}\n\n"
        f"Section title: {draft.title}\n\n"
        f"Section text:\n{draft.section_text}\n\n"
        f"Evidence cards:\n{safe_json_dumps(selected_cards)}"
    )

    output, usage = chat_json(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.openai_review_model,
        temperature=0.1,
    )

    if not output:
        output = {
            "overall_status": "WEAKLY_SUPPORTED",
            "supported_paragraph_ratio": 0.0,
            "issues": [],
            "warnings": ["Verifier did not return valid JSON."],
        }

    warnings = output.get("warnings") if isinstance(output.get("warnings"), list) else []

    draft.verification_json = safe_json_dumps(output)
    draft.warnings_json = safe_json_dumps(warnings)
    draft.status = "needs_review" if output.get("overall_status") == "UNSUPPORTED" else "verified"
    db.add(draft)

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        review_run_id=review_run.id,
        stage="review_verify",
        model=usage.get("model", settings.openai_review_model),
        input_data={
            "review_run_id": review_run.id,
            "section_draft_id": draft.id,
            "section_title": draft.title,
            "evidence_ids": evidence_ids,
        },
        output_data={
            "overall_status": output.get("overall_status"),
            "supported_paragraph_ratio": output.get("supported_paragraph_ratio"),
            "issues_count": len(output.get("issues") or []),
        },
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    return output
