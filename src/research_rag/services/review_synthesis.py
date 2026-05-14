from __future__ import annotations

import re

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_text
from ..models import ReviewEvidence, ReviewRun, ReviewSectionDraft
from ..settings import settings
from .review_utils import safe_json_dumps, safe_json_loads
from .search_tracing import log_llm_trace


def synthesize_section(
    db: Session,
    *,
    review_run: ReviewRun,
    section: dict,
    evidence_by_id: dict[int, ReviewEvidence],
    must_not_claim: list[str] | None = None,
    section_order: int = 0,
) -> ReviewSectionDraft:
    evidence_ids = []
    for eid in section.get("evidence_ids", []):
        try:
            eid_int = int(eid)
        except (TypeError, ValueError):
            continue
        if eid_int in evidence_by_id and eid_int not in evidence_ids:
            evidence_ids.append(eid_int)

    selected_cards = []
    for eid in evidence_ids:
        ev = evidence_by_id[eid]
        selected_cards.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "year": ev.year,
                "venue": ev.venue,
                "confidence": ev.confidence,
                "evidence": safe_json_loads(ev.evidence_json, {}),
            }
        )

    system_prompt = (
        "You write one section of an academic literature review. "
        "Use only the provided evidence cards. "
        "Every substantive claim must be supported by citations. "
        "Use citation markers like [PAPER_ID] or [PAPER_ID; PAPER_ID]. "
        "Do not invent citations, methods, datasets, findings, or comparisons."
    )

    user_text = (
        f"Section title: {section.get('title', '')}\n"
        f"Section purpose: {section.get('purpose', '')}\n"
        f"Guiding questions: {safe_json_dumps(section.get('questions', []))}\n"
        f"Must not claim: {safe_json_dumps(must_not_claim or [])}\n\n"
        "Write 2-4 concise academic paragraphs.\n"
        "End with one sentence summarizing consensus, disagreement, or an open gap.\n\n"
        "Rules:\n"
        "- Use only the evidence cards below.\n"
        "- Cite with [PAPER_ID].\n"
        "- Do not cite evidence_id; cite paper_id.\n"
        "- If evidence is limited, state that cautiously.\n"
        "- Do not make unsupported superiority claims.\n\n"
        f"Evidence cards:\n{safe_json_dumps(selected_cards)}"
    )

    text, usage = chat_text(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.openai_review_model,
        temperature=0.2,
    )

    if not text.strip():
        text = fallback_section_text(section, selected_cards)

    draft = ReviewSectionDraft(
        review_run_id=review_run.id,
        section_order=section_order,
        title=section.get("title", ""),
        purpose=section.get("purpose", ""),
        questions_json=safe_json_dumps(section.get("questions", [])),
        evidence_ids_json=safe_json_dumps(evidence_ids),
        section_text=text,
        citations_json=safe_json_dumps(extract_citation_markers(text)),
        warnings_json=safe_json_dumps([]),
        status="drafted",
    )
    db.add(draft)
    db.flush()

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        review_run_id=review_run.id,
        stage="review_synthesize",
        model=usage.get("model", settings.openai_review_model),
        input_data={
            "review_run_id": review_run.id,
            "section_title": section.get("title", ""),
            "evidence_ids": evidence_ids,
        },
        output_data={
            "section_draft_id": draft.id,
            "text_preview": text[:1200],
        },
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    return draft


def extract_citation_markers(text: str) -> list[dict]:
    citations = []
    for match in re.finditer(r"\[([0-9;\s,]+)\]", text or ""):
        raw = match.group(1)
        paper_ids = []
        for part in re.split(r"[;,]", raw):
            part = part.strip()
            if part.isdigit():
                paper_ids.append(int(part))
        if paper_ids:
            citations.append(
                {
                    "marker": match.group(0),
                    "paper_ids": paper_ids,
                    "start": match.start(),
                    "end": match.end(),
                }
            )
    return citations


def fallback_section_text(section: dict, selected_cards: list[dict]) -> str:
    title = section.get("title", "Section")
    lines = [
        f"Evidence for **{title}** is limited or could not be synthesized automatically.",
        "The following papers provide relevant evidence:",
    ]
    for card in selected_cards:
        paper_id = card.get("paper_id")
        evidence = card.get("evidence", {})
        findings = evidence.get("main_findings") or []
        finding = findings[0] if findings else ""
        lines.append(f"- {card.get('title', 'Untitled paper')} [{paper_id}]: {finding}")
    return "\n".join(lines)
