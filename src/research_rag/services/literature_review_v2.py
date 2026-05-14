from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session, joinedload

from ..clients.openai_client import chat_text
from ..models import ReadingListItem, ResearchTopic, ReviewEvidence, ReviewRun
from ..settings import settings
from .review_extraction import extract_evidence_card
from .review_utils import safe_json_dumps, safe_json_loads
from .search_tracing import log_llm_trace


def build_evidence_first_review(
    db: Session,
    *,
    topic_id: int,
    user_id: int,
    mode: str = "evidence_first",
    max_papers: int | None = None,
    chunk_k_per_paper: int = 3,
    use_fulltext: bool = True,
    use_abstract_fallback: bool = True,
    save_to_topic: bool = True,
) -> dict:
    topic = (
        db.query(ResearchTopic)
        .filter(ResearchTopic.id == topic_id, ResearchTopic.user_id == user_id)
        .first()
    )
    if not topic:
        raise ValueError("Topic not found")

    query = (
        db.query(ReadingListItem)
        .options(joinedload(ReadingListItem.paper))
        .filter(
            ReadingListItem.user_id == user_id,
            ReadingListItem.topic_id == topic_id,
        )
        .order_by(ReadingListItem.relevance_score.desc(), ReadingListItem.created_at.desc())
    )

    if max_papers:
        query = query.limit(max_papers)

    items = query.all()

    if not items:
        return {
            "review_run_id": 0,
            "topic_id": topic_id,
            "topic_title": topic.title,
            "paper_count": 0,
            "evidence_count": 0,
            "mode": mode,
            "status": "empty",
            "review": "No saved papers yet. Save papers to the reading list before generating a literature review.",
            "metrics": {},
            "warnings": ["No saved papers for this topic."],
            "cached_evidence_count": 0,
        }

    review_run = ReviewRun(
        user_id=user_id,
        topic_id=topic_id,
        mode=mode,
        model=settings.openai_review_model,
        status="running",
        paper_count=len(items),
        request_json=safe_json_dumps(
            {
                "topic_id": topic_id,
                "mode": mode,
                "max_papers": max_papers,
                "chunk_k_per_paper": chunk_k_per_paper,
                "use_fulltext": use_fulltext,
                "use_abstract_fallback": use_abstract_fallback,
                "save_to_topic": save_to_topic,
            }
        ),
        created_at=datetime.utcnow(),
    )
    db.add(review_run)
    db.flush()

    cached_evidence_count = 0
    warnings: list[str] = []

    try:
        evidence_items: list[ReviewEvidence] = []

        for item in items:
            evidence, cached = extract_evidence_card(
                db,
                review_run=review_run,
                topic=topic,
                item=item,
                chunk_k=chunk_k_per_paper,
                use_fulltext=use_fulltext,
                use_abstract_fallback=use_abstract_fallback,
            )
            if cached:
                cached_evidence_count += 1

            evidence_warnings = safe_json_loads(evidence.warnings_json, [])
            if isinstance(evidence_warnings, list):
                warnings.extend(str(w) for w in evidence_warnings)
            evidence_items.append(evidence)

        final_review, generation_usage = generate_review_from_evidence(
            db,
            review_run=review_run,
            topic=topic,
            evidence_items=evidence_items,
        )

        evidence_summary = build_evidence_summary(evidence_items)
        metrics = build_review_metrics(
            evidence_items=evidence_items,
            cached_evidence_count=cached_evidence_count,
            final_review=final_review,
        )

        review_run.final_review = final_review
        review_run.status = "completed"
        review_run.evidence_count = len(evidence_items)
        review_run.evidence_summary_json = safe_json_dumps(evidence_summary)
        review_run.metrics_json = safe_json_dumps(metrics)
        review_run.warnings_json = safe_json_dumps(warnings)
        review_run.cost_json = safe_json_dumps(
            {
                "generation_usage": generation_usage,
                "note": "Extraction token usage is stored in LLMTrace rows.",
            }
        )
        review_run.finished_at = datetime.utcnow()
        review_run.latency_ms = int(
            (review_run.finished_at - review_run.created_at).total_seconds() * 1000
        )

        if save_to_topic:
            topic.review = final_review
            db.add(topic)

        db.add(review_run)
        db.commit()

        return {
            "review_run_id": review_run.id,
            "topic_id": topic.id,
            "topic_title": topic.title,
            "paper_count": len(items),
            "evidence_count": len(evidence_items),
            "mode": mode,
            "status": review_run.status,
            "review": final_review,
            "metrics": metrics,
            "warnings": warnings,
            "cached_evidence_count": cached_evidence_count,
        }

    except Exception as exc:
        review_run.status = "failed"
        review_run.error = str(exc)[:4000]
        review_run.finished_at = datetime.utcnow()
        review_run.latency_ms = int(
            (review_run.finished_at - review_run.created_at).total_seconds() * 1000
        )
        db.add(review_run)
        db.commit()
        raise


def generate_review_from_evidence(
    db: Session,
    *,
    review_run: ReviewRun,
    topic: ResearchTopic,
    evidence_items: list[ReviewEvidence],
) -> tuple[str, dict]:
    evidence_cards = []
    for ev in evidence_items:
        evidence_cards.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "year": ev.year,
                "authors": ev.authors,
                "venue": ev.venue,
                "confidence": ev.confidence,
                "evidence": safe_json_loads(ev.evidence_json, {}),
            }
        )

    system_prompt = (
        "You write an academic literature review from structured evidence cards. "
        "Use only the provided evidence. "
        "Do not invent papers, methods, datasets, findings, or citations. "
        "Use citation markers like [PAPER_ID] or [PAPER_ID; PAPER_ID] after substantive claims. "
        "Prefer conservative wording when evidence is limited."
    )

    user_text = (
        f"Topic title: {topic.title}\n"
        f"Topic description: {topic.description}\n\n"
        "Write a concise literature review with these sections:\n"
        "1. Background and motivation\n"
        "2. Main methods and technical approaches\n"
        "3. Key findings and comparisons\n"
        "4. Limitations and research gaps\n"
        "5. Summary of future directions\n\n"
        "Rules:\n"
        "- Use only the evidence cards below.\n"
        "- Cite papers using [PAPER_ID].\n"
        "- Do not claim a method is best unless directly supported.\n"
        "- If evidence is limited, state that the evidence is limited.\n"
        "- Write in clear academic English.\n\n"
        f"Evidence cards:\n{safe_json_dumps(evidence_cards)}"
    )

    review, usage = chat_text(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.openai_review_model,
        temperature=0.2,
    )

    if not review.strip():
        review = fallback_review(topic, evidence_items)

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        stage="review_generate",
        model=usage.get("model", settings.openai_review_model),
        input_data={
            "review_run_id": review_run.id,
            "evidence_count": len(evidence_items),
        },
        output_data={
            "review_preview": review[:1200],
        },
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    return review, usage


def fallback_review(topic: ResearchTopic, evidence_items: list[ReviewEvidence]) -> str:
    lines = [f"# Literature Review: {topic.title}", ""]
    lines.append(
        "The saved papers collectively address the topic, but the model could not generate a full review. "
        "Below is a structured evidence summary that can be used as a draft basis."
    )
    lines.append("")
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        lines.append(f"## {ev.title} [{ev.paper_id}]")
        lines.append(f"- Problem: {data.get('research_problem', '')}")
        lines.append(f"- Method: {data.get('method', '')}")
        lines.append(f"- Findings: {', '.join(data.get('main_findings', []) or [])}")
        lines.append(f"- Limitations: {', '.join(data.get('limitations', []) or [])}")
        lines.append("")
    return "\n".join(lines).strip()


def build_evidence_summary(evidence_items: list[ReviewEvidence]) -> list[dict]:
    summary = []
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        summary.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "year": ev.year,
                "confidence": ev.confidence,
                "key_terms": data.get("key_terms", []),
                "main_findings_count": len(data.get("main_findings", []) or []),
                "limitations_count": len(data.get("limitations", []) or []),
            }
        )
    return summary


def build_review_metrics(
    *,
    evidence_items: list[ReviewEvidence],
    cached_evidence_count: int,
    final_review: str,
) -> dict:
    papers_used = 0
    for ev in evidence_items:
        if ev.paper_id and f"[{ev.paper_id}" in final_review:
            papers_used += 1

    avg_confidence = (
        sum(float(ev.confidence or 0.0) for ev in evidence_items) / len(evidence_items)
        if evidence_items
        else 0.0
    )

    return {
        "evidence_count": len(evidence_items),
        "cached_evidence_count": cached_evidence_count,
        "average_evidence_confidence": avg_confidence,
        "papers_cited_in_review_estimate": papers_used,
        "review_char_count": len(final_review or ""),
    }
