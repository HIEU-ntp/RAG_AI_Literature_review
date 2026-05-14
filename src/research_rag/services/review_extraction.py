from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ReadingListItem, ResearchTopic, ReviewEvidence, ReviewRun
from ..settings import settings
from .review_retrieval import retrieve_paper_chunks_for_review
from .review_utils import safe_json_dumps, stable_hash, truncate_text
from .search_tracing import log_llm_trace


EVIDENCE_PROMPT_VERSION = "evidence_card_v1"


def build_source_payload(
    topic: ResearchTopic,
    item: ReadingListItem,
    chunks: list[dict],
) -> dict:
    paper = item.paper
    return {
        "topic": {
            "title": topic.title,
            "description": topic.description,
        },
        "paper": {
            "reading_list_item_id": item.id,
            "paper_id": item.paper_id,
            "title": paper.title,
            "authors": paper.authors,
            "year": paper.year,
            "venue": paper.venue,
            "abstract": truncate_text(paper.abstract, 2500),
            "relevance_summary": item.relevance_summary,
            "relevance_score": item.relevance_score,
        },
        "chunks": chunks,
        "prompt_version": EVIDENCE_PROMPT_VERSION,
    }


def extract_evidence_card(
    db: Session,
    *,
    review_run: ReviewRun,
    topic: ResearchTopic,
    item: ReadingListItem,
    chunk_k: int = 3,
    use_fulltext: bool = True,
    use_abstract_fallback: bool = True,
) -> tuple[ReviewEvidence, bool]:
    chunks = retrieve_paper_chunks_for_review(
        topic=topic,
        item=item,
        chunk_k=chunk_k,
        use_fulltext=use_fulltext,
        use_abstract_fallback=use_abstract_fallback,
    )
    source_payload = build_source_payload(topic, item, chunks)
    source_hash = stable_hash(source_payload)

    cached = (
        db.query(ReviewEvidence)
        .filter(
            ReviewEvidence.user_id == review_run.user_id,
            ReviewEvidence.topic_id == review_run.topic_id,
            ReviewEvidence.paper_id == item.paper_id,
            ReviewEvidence.source_hash == source_hash,
            ReviewEvidence.prompt_version == EVIDENCE_PROMPT_VERSION,
        )
        .order_by(ReviewEvidence.created_at.desc())
        .first()
    )

    if cached:
        copied = ReviewEvidence(
            review_run_id=review_run.id,
            user_id=review_run.user_id,
            topic_id=review_run.topic_id,
            reading_list_item_id=item.id,
            paper_id=item.paper_id,
            prompt_version=EVIDENCE_PROMPT_VERSION,
            source_hash=source_hash,
            title=cached.title,
            year=cached.year,
            authors=cached.authors,
            venue=cached.venue,
            evidence_json=cached.evidence_json,
            source_chunks_json=cached.source_chunks_json,
            warnings_json=cached.warnings_json,
            confidence=cached.confidence,
        )
        db.add(copied)
        db.flush()
        return copied, True

    system_prompt = (
        "You extract structured evidence for a literature review. "
        "Use only the provided paper metadata and chunks. "
        "Do not invent methods, datasets, results, or claims. "
        "Return one valid JSON object only."
    )

    user_text = (
        "Extract an evidence card for this paper.\n\n"
        "Rules:\n"
        "- Use only the provided abstract and chunks.\n"
        "- If information is missing, use an empty string or empty list.\n"
        "- Every supported_claim must cite one or more supporting_chunk_ids.\n"
        "- confidence must be between 0 and 1.\n\n"
        "Required JSON schema:\n"
        "{\n"
        '  "paper_id": 123,\n'
        '  "title": "string",\n'
        '  "research_problem": "string",\n'
        '  "method": "string",\n'
        '  "data_or_benchmark": "string",\n'
        '  "main_findings": ["string"],\n'
        '  "limitations": ["string"],\n'
        '  "relevance_to_topic": "string",\n'
        '  "key_terms": ["string"],\n'
        '  "supported_claims": [\n'
        '    {"claim": "string", "supporting_chunk_ids": ["string"]}\n'
        "  ],\n"
        '  "confidence": 0.0,\n'
        '  "warnings": ["string"]\n'
        "}\n\n"
        f"Input:\n{safe_json_dumps(source_payload)}"
    )

    output, usage = chat_json(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.openai_review_model,
        temperature=0.1,
    )

    if not output:
        output = {
            "paper_id": item.paper_id,
            "title": item.paper.title,
            "research_problem": "",
            "method": "",
            "data_or_benchmark": "",
            "main_findings": [],
            "limitations": [],
            "relevance_to_topic": "",
            "key_terms": [],
            "supported_claims": [],
            "confidence": 0.0,
            "warnings": ["Evidence extraction failed or returned invalid JSON."],
        }

    warnings = output.get("warnings") if isinstance(output.get("warnings"), list) else []
    confidence = float(output.get("confidence", 0.0) or 0.0)

    evidence = ReviewEvidence(
        review_run_id=review_run.id,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        reading_list_item_id=item.id,
        paper_id=item.paper_id,
        prompt_version=EVIDENCE_PROMPT_VERSION,
        source_hash=source_hash,
        title=item.paper.title,
        year=item.paper.year,
        authors=item.paper.authors,
        venue=item.paper.venue,
        evidence_json=safe_json_dumps(output),
        source_chunks_json=safe_json_dumps(chunks),
        warnings_json=safe_json_dumps(warnings),
        confidence=confidence,
    )
    db.add(evidence)
    db.flush()

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        review_run_id=review_run.id,
        stage="review_extract",
        model=usage.get("model", settings.openai_review_model),
        input_data={
            "review_run_id": review_run.id,
            "paper_id": item.paper_id,
            "reading_list_item_id": item.id,
            "source_hash": source_hash,
            "prompt_version": EVIDENCE_PROMPT_VERSION,
        },
        output_data={
            "evidence_id": evidence.id,
            "confidence": confidence,
            "warnings": warnings,
        },
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    return evidence, False
