from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ReadingListItem, ResearchTopic, ReviewEvidence, ReviewRun
from ..settings import settings
from .review_cache import (
    create_review_evidence_from_cache,
    find_cached_evidence,
    save_evidence_to_cache,
)
from .review_retrieval import retrieve_paper_chunks_for_review
from .review_utils import safe_json_dumps, stable_hash, truncate_text
from .search_tracing import log_llm_trace


def build_source_payload(
    topic: ResearchTopic,
    item: ReadingListItem,
    chunks: list[dict],
    *,
    extraction_tier: str,
    prompt_version: str,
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
        "extraction_tier": extraction_tier,
        "prompt_version": prompt_version,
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
    extraction_tier: str = "full",
    enable_cache: bool = True,
    force_refresh_evidence: bool = False,
) -> tuple[ReviewEvidence, bool]:
    prompt_version = settings.review_cache_prompt_version

    if extraction_tier == "metadata_only":
        chunks: list[dict] = []
    elif extraction_tier == "short":
        chunks = retrieve_paper_chunks_for_review(
            topic=topic,
            item=item,
            chunk_k=min(chunk_k, 1),
            use_fulltext=use_fulltext,
            use_abstract_fallback=use_abstract_fallback,
        )
    else:
        chunks = retrieve_paper_chunks_for_review(
            topic=topic,
            item=item,
            chunk_k=chunk_k,
            use_fulltext=use_fulltext,
            use_abstract_fallback=use_abstract_fallback,
        )

    source_payload = build_source_payload(
        topic,
        item,
        chunks,
        extraction_tier=extraction_tier,
        prompt_version=prompt_version,
    )
    source_hash = stable_hash(source_payload)

    if enable_cache and not force_refresh_evidence:
        cache = find_cached_evidence(
            db,
            user_id=review_run.user_id,
            paper_id=item.paper_id,
            source_hash=source_hash,
            prompt_version=prompt_version,
            extraction_tier=extraction_tier,
        )
        if cache:
            evidence = create_review_evidence_from_cache(
                db,
                review_run=review_run,
                item=item,
                cache=cache,
            )
            return evidence, True

    if extraction_tier == "metadata_only":
        output = {
            "paper_id": item.paper_id,
            "title": item.paper.title,
            "research_problem": "",
            "method": "",
            "data_or_benchmark": "",
            "main_findings": [],
            "limitations": [],
            "relevance_to_topic": item.relevance_summary or "",
            "key_terms": [],
            "supported_claims": [],
            "confidence": 0.3,
            "warnings": ["Metadata-only evidence card; no LLM extraction was performed."],
            "extraction_tier": "metadata_only",
        }

        evidence_json = safe_json_dumps(output)
        source_chunks_json = safe_json_dumps(chunks)
        warnings_json = safe_json_dumps(output["warnings"])

        evidence = ReviewEvidence(
            review_run_id=review_run.id,
            user_id=review_run.user_id,
            topic_id=review_run.topic_id,
            reading_list_item_id=item.id,
            paper_id=item.paper_id,
            prompt_version=prompt_version,
            source_hash=source_hash,
            title=item.paper.title,
            year=item.paper.year,
            authors=item.paper.authors,
            venue=item.paper.venue,
            evidence_json=evidence_json,
            source_chunks_json=source_chunks_json,
            warnings_json=warnings_json,
            confidence=0.3,
        )
        db.add(evidence)
        db.flush()

        if enable_cache:
            save_evidence_to_cache(
                db,
                review_run=review_run,
                item=item,
                source_hash=source_hash,
                prompt_version=prompt_version,
                extraction_tier=extraction_tier,
                evidence_json=evidence_json,
                source_chunks_json=source_chunks_json,
                warnings_json=warnings_json,
                confidence=0.3,
            )

        return evidence, False

    system_prompt = (
        "You extract structured evidence for a literature review. "
        "Use only the provided paper metadata and chunks. "
        "Do not invent methods, datasets, results, or claims. "
        "Return one valid JSON object only."
    )

    if extraction_tier == "short":
        user_text = (
            "Extract a short evidence card for this paper. "
            "Focus only on research_problem, method, one or two main_findings, limitations, "
            "relevance_to_topic, key_terms, and confidence. "
            "Use only the provided abstract/chunks. Return JSON only.\n\n"
            f"Input:\n{safe_json_dumps(source_payload)}"
        )
    else:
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
        prompt_version=prompt_version,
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

    if enable_cache:
        save_evidence_to_cache(
            db,
            review_run=review_run,
            item=item,
            source_hash=source_hash,
            prompt_version=prompt_version,
            extraction_tier=extraction_tier,
            evidence_json=evidence.evidence_json,
            source_chunks_json=evidence.source_chunks_json,
            warnings_json=evidence.warnings_json,
            confidence=evidence.confidence,
        )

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
            "prompt_version": prompt_version,
            "extraction_tier": extraction_tier,
            "cache_enabled": enable_cache,
            "force_refresh_evidence": force_refresh_evidence,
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
