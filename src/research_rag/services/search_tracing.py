from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ..models import (
    LLMTrace,
    QueryVariantTrace,
    SearchResultLog,
    SearchRun,
)


def safe_json_dumps(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except Exception:
        return json.dumps({"serialization_error": str(value)[:1000]}, ensure_ascii=False)


def safe_json_loads(value: str | None, default: Any):
    if not value:
        return default
    try:
        return json.loads(value)
    except Exception:
        return default


def now_ms() -> int:
    return int(time.time() * 1000)


def create_search_run(
    db: Session,
    *,
    user_id: int,
    topic_id: int,
    query: str,
    search_mode: str,
    request_payload: dict[str, Any],
    paper_context_id: int | None = None,
) -> SearchRun:
    run = SearchRun(
        user_id=user_id,
        topic_id=topic_id,
        query=query,
        search_mode=search_mode,
        request_json=safe_json_dumps(request_payload),
        paper_context_id=paper_context_id,
        status="running",
        started_at=datetime.utcnow(),
    )
    db.add(run)
    db.flush()
    return run


def finish_search_run(
    db: Session,
    run: SearchRun,
    *,
    status: str,
    result_count: int = 0,
    warnings: list[str] | None = None,
    error: str = "",
) -> None:
    run.status = status
    run.result_count = result_count
    run.warnings_json = safe_json_dumps(warnings or [])
    run.error = error or ""
    run.finished_at = datetime.utcnow()
    if run.started_at and run.finished_at:
        run.latency_ms = int((run.finished_at - run.started_at).total_seconds() * 1000)
    db.add(run)


def log_search_results(db: Session, *, search_run_id: int, results: list[dict]) -> None:
    for idx, item in enumerate(results, start=1):
        db.add(
            SearchResultLog(
                search_run_id=search_run_id,
                rank=idx,
                provider=item.get("provider", "") or "",
                provider_id=item.get("provider_id", "") or "",
                title=item.get("title", "") or "",
                abstract=item.get("abstract", "") or "",
                year=str(item.get("year", "") or ""),
                authors=item.get("authors", "") or "",
                url=item.get("url", "") or "",
                venue=item.get("venue", "") or "",
                citation_bibtex=item.get("citation_bibtex", "") or "",
                relevance_score=float(item.get("relevance_score", 0.0) or 0.0),
                relevance_summary=item.get("relevance_summary", "") or "",
                matched_chunk=item.get("matched_chunk", "") or "",
                matched_chunk_count=int(item.get("matched_chunk_count", 0) or 0),
                score_breakdown_json=safe_json_dumps(item.get("score_breakdown") or {}),
                matched_query_variants_json=safe_json_dumps(item.get("matched_query_variants") or []),
            )
        )


def log_variant_trace(
    db: Session,
    *,
    search_run_id: int,
    query_variant: str,
    variant_type: str = "expanded",
    priority: float = 0.0,
    provider: str = "live_combined",
    raw_candidate_count: int = 0,
    filtered_candidate_count: int = 0,
    deduped_candidate_count: int = 0,
    latency_ms: int = 0,
    error: str = "",
) -> None:
    db.add(
        QueryVariantTrace(
            search_run_id=search_run_id,
            query_variant=query_variant,
            variant_type=variant_type,
            priority=float(priority or 0.0),
            provider=provider,
            raw_candidate_count=int(raw_candidate_count or 0),
            filtered_candidate_count=int(filtered_candidate_count or 0),
            deduped_candidate_count=int(deduped_candidate_count or 0),
            latency_ms=int(latency_ms or 0),
            error=error or "",
        )
    )


def log_llm_trace(
    db: Session,
    *,
    search_run_id: int | None = None,
    review_run_id: int | None = None,
    user_id: int | None = None,
    topic_id: int | None = None,
    stage: str,
    model: str = "",
    input_data: dict[str, Any] | None = None,
    output_data: dict[str, Any] | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    latency_ms: int = 0,
    error: str = "",
) -> None:
    db.add(
        LLMTrace(
            search_run_id=search_run_id,
            review_run_id=review_run_id,
            user_id=user_id,
            topic_id=topic_id,
            stage=stage,
            model=model or "",
            input_json=safe_json_dumps(input_data or {}),
            output_json=safe_json_dumps(output_data or {}),
            prompt_tokens=int(prompt_tokens or 0),
            completion_tokens=int(completion_tokens or 0),
            total_tokens=int(total_tokens or 0),
            latency_ms=int(latency_ms or 0),
            error=error or "",
        )
    )
