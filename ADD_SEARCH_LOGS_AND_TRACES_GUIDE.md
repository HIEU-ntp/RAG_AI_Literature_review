# Implementation Guide: Add Search History, Result Logs, and Pipeline Traces

## Goal

Add persistent logs/traces so the app can:

1. Review past searches by user/topic.
2. Re-open a previous search and see the exact returned papers.
3. Inspect why each paper was ranked: score breakdown, matched query variants, source, matched chunk.
4. Trace pipeline steps: query planning, each query variant retrieval, hybrid/Qdrant leg, LLM calls, errors, warnings, latency.
5. Reuse saved/search history later to improve personalization and ranking.

Current code already has these basic models:

- `SearchLog`: stores only `topic_id`, `query`, `created_at`.
- `QueryPlanLog`: stores LLM query plan JSON.
- `UserEvent`: stores coarse events like search/save/annotation/export.
- `ReadingListItem`: stores saved papers.
- `Annotation`: stores notes.

But current code does **not** persist full search results, score breakdown, matched query variants, variant-level traces, LLM traces, or a single `search_run_id` that links a search request to all its outputs.

This guide adds that missing layer.

---

## High-level design

Add a new persistent search trace structure:

```text
SearchRun
  ├── SearchResultLog[]
  ├── QueryVariantTrace[]
  ├── LLMTrace[]
  └── optional QueryPlanLog
```

The intended flow after implementation:

```text
POST /search
  ↓
Create SearchRun(status="running")
  ↓
Log SearchLog + UserEvent(search_run_id)
  ↓
Build or load QueryPlan
  ↓
Save QueryPlanLog and attach query_plan_log_id to SearchRun
  ↓
Run retrieval
  ↓
Log QueryVariantTrace for each query variant/source
  ↓
Score papers
  ↓
Persist SearchResultLog rows, including score_breakdown and matched_query_variants
  ↓
Finish SearchRun(status="completed", result_count, latency_ms, warnings_json)
  ↓
Return SearchResponse(search_run_id, results, query_plan, warnings)
```

---

## Files to modify

Backend:

```text
src/research_rag/models.py
src/research_rag/schemas.py
src/research_rag/api.py
src/research_rag/services/multi_query_retrieval.py
src/research_rag/services/query_planning.py        # optional but recommended for LLMTrace
src/research_rag/clients/openai_client.py          # optional but recommended for LLMTrace/token usage
src/research_rag/services/personalization.py       # add search_run_id to user events, optional
```

Frontend:

```text
web/src/App.jsx
```

Optional new backend service file:

```text
src/research_rag/services/search_tracing.py
```

Optional tests:

```text
tests/test_search_traces.py
tests/test_search_history_api.py
```

---

# Phase 1 — Add database models

## 1.1. Update imports in `src/research_rag/models.py`

Current import:

```python
from sqlalchemy import DateTime, Float, ForeignKey, String, Text, UniqueConstraint, Integer
```

Keep it. We will store JSON as `Text` to match the existing code style, where fields such as `plan_json`, `keyword_profile_json`, and `paper_profile_json` are already stored as text JSON.

---

## 1.2. Add relationships to existing models

In `User`, add:

```python
search_runs: Mapped[list["SearchRun"]] = relationship(back_populates="user")
```

In `ResearchTopic`, add:

```python
search_runs: Mapped[list["SearchRun"]] = relationship(back_populates="topic")
```

Optionally, in `QueryPlanLog`, add:

```python
search_runs: Mapped[list["SearchRun"]] = relationship(back_populates="query_plan_log")
```

---

## 1.3. Add new models after `QueryPlanLog`

Add these classes to `src/research_rag/models.py`.

```python
class SearchRun(Base):
    __tablename__ = "search_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    query: Mapped[str] = mapped_column(Text)
    search_mode: Mapped[str] = mapped_column(String(64), default="simple_live", index=True)

    # Full request payload, serialized as JSON text.
    request_json: Mapped[str] = mapped_column(Text, default="{}")

    # Optional links.
    query_plan_log_id: Mapped[int | None] = mapped_column(
        ForeignKey("query_plan_logs.id"), nullable=True, index=True
    )
    paper_context_id: Mapped[int | None] = mapped_column(
        ForeignKey("paper_contexts.id"), nullable=True, index=True
    )

    status: Mapped[str] = mapped_column(String(32), default="running", index=True)
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    error: Mapped[str] = mapped_column(Text, default="")

    result_count: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)

    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped[User] = relationship(back_populates="search_runs")
    topic: Mapped[ResearchTopic] = relationship(back_populates="search_runs")
    query_plan_log: Mapped[QueryPlanLog | None] = relationship(back_populates="search_runs")
    results: Mapped[list["SearchResultLog"]] = relationship(
        back_populates="search_run", cascade="all, delete-orphan"
    )
    variant_traces: Mapped[list["QueryVariantTrace"]] = relationship(
        back_populates="search_run", cascade="all, delete-orphan"
    )
    llm_traces: Mapped[list["LLMTrace"]] = relationship(
        back_populates="search_run", cascade="all, delete-orphan"
    )


class SearchResultLog(Base):
    __tablename__ = "search_result_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    search_run_id: Mapped[int] = mapped_column(ForeignKey("search_runs.id"), index=True)

    rank: Mapped[int] = mapped_column(Integer, default=0, index=True)
    provider: Mapped[str] = mapped_column(String(64), default="", index=True)
    provider_id: Mapped[str] = mapped_column(String(255), default="", index=True)

    title: Mapped[str] = mapped_column(Text, default="")
    abstract: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[str] = mapped_column(String(32), default="")
    authors: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, default="")
    venue: Mapped[str] = mapped_column(String(255), default="")
    citation_bibtex: Mapped[str] = mapped_column(Text, default="")

    relevance_score: Mapped[float] = mapped_column(Float, default=0.0)
    relevance_summary: Mapped[str] = mapped_column(Text, default="")

    matched_chunk: Mapped[str] = mapped_column(Text, default="")
    matched_chunk_count: Mapped[int] = mapped_column(Integer, default=0)

    # Serialized JSON text.
    score_breakdown_json: Mapped[str] = mapped_column(Text, default="{}")
    matched_query_variants_json: Mapped[str] = mapped_column(Text, default="[]")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    search_run: Mapped[SearchRun] = relationship(back_populates="results")


class QueryVariantTrace(Base):
    __tablename__ = "query_variant_traces"

    id: Mapped[int] = mapped_column(primary_key=True)
    search_run_id: Mapped[int] = mapped_column(ForeignKey("search_runs.id"), index=True)

    query_variant: Mapped[str] = mapped_column(Text)
    variant_type: Mapped[str] = mapped_column(String(64), default="expanded", index=True)
    priority: Mapped[float] = mapped_column(Float, default=0.0)

    # Examples: semantic_scholar, arxiv, live_combined, qdrant, paper_profile_seed, fallback.
    provider: Mapped[str] = mapped_column(String(64), default="live_combined", index=True)

    raw_candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    filtered_candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    deduped_candidate_count: Mapped[int] = mapped_column(Integer, default=0)

    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    search_run: Mapped[SearchRun] = relationship(back_populates="variant_traces")


class LLMTrace(Base):
    __tablename__ = "llm_traces"

    id: Mapped[int] = mapped_column(primary_key=True)

    # search_run_id is nullable because /query-plan preview may happen before /search.
    search_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_runs.id"), nullable=True, index=True
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("research_topics.id"), nullable=True, index=True)

    # Examples: query_planning, paper_profile_extraction, relevance_summary, literature_review.
    stage: Mapped[str] = mapped_column(String(64), default="", index=True)
    model: Mapped[str] = mapped_column(String(128), default="")

    input_json: Mapped[str] = mapped_column(Text, default="{}")
    output_json: Mapped[str] = mapped_column(Text, default="{}")

    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)

    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    search_run: Mapped[SearchRun | None] = relationship(back_populates="llm_traces")
```

---

## 1.4. Optional: extend `UserEvent`

To connect user actions back to the search that produced them, add optional `search_run_id` to `UserEvent`.

In `UserEvent`, add:

```python
search_run_id: Mapped[int | None] = mapped_column(
    ForeignKey("search_runs.id"), nullable=True, index=True
)
```

This is optional but recommended. It allows this analysis later:

```text
SearchRun X returned 10 papers.
User saved rank 3 and rank 7.
Therefore query variants that found those papers were useful.
```

---

# Phase 2 — Add schema objects

Modify `src/research_rag/schemas.py`.

## 2.1. Add `search_run_id` to `SearchResponse`

Current:

```python
class SearchResponse(BaseModel):
    query: str
    results: list[PaperResult]
    search_mode: str = "simple_live"
    query_plan: QueryPlan | None = None
    warnings: list[str] = Field(default_factory=list)
```

Change to:

```python
class SearchResponse(BaseModel):
    query: str
    results: list[PaperResult]
    search_mode: str = "simple_live"
    query_plan: QueryPlan | None = None
    warnings: list[str] = Field(default_factory=list)
    search_run_id: int | None = None
```

---

## 2.2. Add `search_run_id` to `SaveReadingRequest`

Current:

```python
class SaveReadingRequest(BaseModel):
    topic_id: int
    provider: str
    provider_id: str
    ...
```

Add:

```python
search_run_id: int | None = None
```

This allows the frontend to pass the search run that produced the saved paper.

---

## 2.3. Add response schemas for history and trace viewer

Add these schemas near the search schemas:

```python
class SearchRunSummaryResponse(BaseModel):
    id: int
    topic_id: int
    query: str
    search_mode: str
    status: str
    result_count: int
    latency_ms: int
    warnings: list[str] = Field(default_factory=list)
    error: str = ""
    started_at: datetime
    finished_at: datetime | None = None


class SearchResultLogResponse(BaseModel):
    id: int
    rank: int
    provider: str
    provider_id: str
    title: str
    abstract: str = ""
    year: str = ""
    authors: str = ""
    url: str = ""
    venue: str = ""
    relevance_score: float = 0.0
    relevance_summary: str = ""
    citation_bibtex: str = ""
    matched_chunk: str = ""
    matched_chunk_count: int = 0
    score_breakdown: dict[str, Any] = Field(default_factory=dict)
    matched_query_variants: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime


class QueryVariantTraceResponse(BaseModel):
    id: int
    query_variant: str
    variant_type: str
    priority: float
    provider: str
    raw_candidate_count: int
    filtered_candidate_count: int
    deduped_candidate_count: int
    latency_ms: int
    error: str = ""
    created_at: datetime


class LLMTraceResponse(BaseModel):
    id: int
    stage: str
    model: str
    input_json: dict[str, Any] = Field(default_factory=dict)
    output_json: dict[str, Any] = Field(default_factory=dict)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    error: str = ""
    created_at: datetime


class SearchRunDetailResponse(BaseModel):
    id: int
    topic_id: int
    query: str
    search_mode: str
    request_json: dict[str, Any] = Field(default_factory=dict)
    query_plan: dict[str, Any] | None = None
    paper_context_id: int | None = None
    status: str
    warnings: list[str] = Field(default_factory=list)
    error: str = ""
    result_count: int
    latency_ms: int
    started_at: datetime
    finished_at: datetime | None = None
    results: list[SearchResultLogResponse] = Field(default_factory=list)
    variant_traces: list[QueryVariantTraceResponse] = Field(default_factory=list)
    llm_traces: list[LLMTraceResponse] = Field(default_factory=list)
```

---

# Phase 3 — Add tracing helper service

Create a new file:

```text
src/research_rag/services/search_tracing.py
```

Add helper functions to avoid cluttering `api.py`.

```python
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
```

Important: do not store raw API keys, auth headers, or uploaded PDF full text in these trace rows. Store compact metadata and LLM outputs only.

---

# Phase 4 — Update `api.py` imports

In `src/research_rag/api.py`, update model imports:

```python
from .models import (
    Annotation,
    LLMTrace,
    Paper,
    PaperContext,
    QueryPlanLog,
    QueryVariantTrace,
    ReadingListItem,
    ResearchTopic,
    SearchLog,
    SearchResultLog,
    SearchRun,
    User,
    UserEvent,
    UserProfile,
)
```

Also import new schemas:

```python
from .schemas import (
    ...,
    SearchRunSummaryResponse,
    SearchRunDetailResponse,
    SearchResultLogResponse,
    QueryVariantTraceResponse,
    LLMTraceResponse,
)
```

Import helper functions:

```python
from .services.search_tracing import (
    create_search_run,
    finish_search_run,
    log_search_results,
    log_variant_trace,
    log_llm_trace,
    safe_json_loads,
    safe_json_dumps,
)
```

Also add:

```python
from datetime import datetime
import time
```

`json` is already imported at the top of `api.py`.

---

# Phase 5 — Modify `/search` to create and finish a `SearchRun`

## 5.1. At the beginning of `search_topic(...)`

After topic validation, create a `SearchRun` before `SearchLog`.

Current location:

```python
if not topic:
    raise HTTPException(status_code=404, detail="Topic not found")

 db.add(SearchLog(topic_id=topic.id, query=payload.query))
```

Replace with:

```python
if not topic:
    raise HTTPException(status_code=404, detail="Topic not found")

search_run = create_search_run(
    db,
    user_id=current_user.id,
    topic_id=topic.id,
    query=payload.query,
    search_mode=payload.search_mode,
    request_payload=payload.model_dump(),
    paper_context_id=payload.paper_context_id,
)

db.add(SearchLog(topic_id=topic.id, query=payload.query))
log_user_event(
    db,
    user_id=current_user.id,
    topic_id=topic.id,
    event_type="search",
    query=payload.query,
    # Add this argument only after updating log_user_event to accept it.
    search_run_id=search_run.id,
)
db.commit()
```

If you do not update `log_user_event` yet, keep the existing call and add `search_run_id` later.

---

## 5.2. Attach `QueryPlanLog` to `SearchRun`

Currently, code creates `QueryPlanLog` like this:

```python
db.add(
    QueryPlanLog(...)
)
db.commit()
```

Change each of the 3 blocks for `llm_text`, `paper_aware`, and `hybrid` to keep the object:

```python
query_plan_log = QueryPlanLog(
    user_id=current_user.id,
    topic_id=topic.id,
    plan_json=_query_plan_log_payload(...),
    original_query=payload.query,
    search_mode="llm_text",   # or paper_aware/hybrid
)
db.add(query_plan_log)
db.flush()
search_run.query_plan_log_id = query_plan_log.id
db.add(search_run)
db.commit()
```

Do this in all three places:

```text
/search llm_text block
/search paper_aware block
/search hybrid block
```

---

## 5.3. Pass `search_run_id` and `db` to retrieval services

Modify calls to `planned_multi_query_search(...)` and `hybrid_planned_search(...)` by adding:

```python
db=db,
search_run_id=search_run.id,
```

Example:

```python
results = planned_multi_query_search(
    query_plan=query_plan_out,
    topic_description=topic.description,
    original_query=payload.query,
    top_k=payload.top_k,
    topic_id=topic.id,
    user_id=current_user.id,
    use_personalization=payload.use_personalization,
    paper_profile=None,
    search_mode="llm_text",
    max_candidates_per_query=payload.max_candidates_per_query,
    excluded_keywords=payload.excluded_keywords,
    ai_extracted_keywords=payload.ai_extracted_keywords,
    topic_profile=topic_profile,
    relation_types=[],
    db=db,
    search_run_id=search_run.id,
)
```

For `simple_live`, you can log a single variant trace directly in `api.py` around `live_rag_search`:

```python
start_ms = int(time.time() * 1000)
try:
    raw_live = live_rag_search(...)
    log_variant_trace(
        db,
        search_run_id=search_run.id,
        query_variant=payload.query,
        variant_type="original",
        priority=1.0,
        provider="live_combined",
        raw_candidate_count=len(raw_live or []),
        filtered_candidate_count=len(results or []),
        deduped_candidate_count=len(results or []),
        latency_ms=int(time.time() * 1000) - start_ms,
    )
except Exception as exc:
    log_variant_trace(
        db,
        search_run_id=search_run.id,
        query_variant=payload.query,
        variant_type="original",
        priority=1.0,
        provider="live_combined",
        latency_ms=int(time.time() * 1000) - start_ms,
        error=str(exc),
    )
    raise
```

---

## 5.4. Persist final returned results

After building `paper_results`, but before returning `SearchResponse`, persist the exact results.

Current code ends with:

```python
return SearchResponse(
    query=payload.query,
    results=paper_results,
    search_mode=effective_mode,
    query_plan=query_plan_out,
    warnings=response_warnings,
)
```

Before return, add:

```python
# Convert Pydantic PaperResult back to dict for logging.
result_dicts = [p.model_dump() for p in paper_results]
log_search_results(db, search_run_id=search_run.id, results=result_dicts)
finish_search_run(
    db,
    search_run,
    status="completed",
    result_count=len(paper_results),
    warnings=response_warnings,
)
db.commit()
```

Then return:

```python
return SearchResponse(
    query=payload.query,
    results=paper_results,
    search_mode=effective_mode,
    query_plan=query_plan_out,
    warnings=response_warnings,
    search_run_id=search_run.id,
)
```

---

## 5.5. Handle exceptions inside `/search`

Wrap the retrieval and response-building part in a try/except so failed searches are also visible in history.

Simpler implementation:

```python
try:
    # existing search logic
    ...
except Exception as exc:
    finish_search_run(
        db,
        search_run,
        status="failed",
        result_count=0,
        warnings=response_warnings if "response_warnings" in locals() else [],
        error=str(exc),
    )
    db.commit()
    raise
```

Do not swallow the exception. Still return normal FastAPI errors, but persist the failed search first.

---

# Phase 6 — Modify retrieval services to log variant traces

Modify `src/research_rag/services/multi_query_retrieval.py`.

## 6.1. Update imports

Add:

```python
import time
from sqlalchemy.orm import Session
from ..services.search_tracing import log_variant_trace
```

---

## 6.2. Update function signatures

Current:

```python
def planned_multi_query_search(...):
```

Add optional args at the end:

```python
    db: Session | None = None,
    search_run_id: int | None = None,
```

Do the same for `hybrid_planned_search(...)`.

---

## 6.3. Trace each query variant

Inside the loop:

```python
for variant in ordered_variants:
    try:
        candidates = live_candidate_search(...)
    except Exception as e:
        print(...)
        continue
```

Replace with a traced version:

```python
for variant in ordered_variants:
    start_ms = int(time.time() * 1000)
    before_pool_size = len(pool)
    try:
        candidates = live_candidate_search(
            query=variant.query,
            topic_description=topic_description,
            source_limit=max_candidates_per_query,
            append_topic_description=False,
        )
    except Exception as e:
        if db is not None and search_run_id is not None:
            log_variant_trace(
                db,
                search_run_id=search_run_id,
                query_variant=variant.query,
                variant_type=variant.type,
                priority=variant.priority,
                provider="live_combined",
                latency_ms=int(time.time() * 1000) - start_ms,
                error=str(e),
            )
        print(f"Warning: Query variant '{variant.query}' failed: {e}")
        continue

    raw_count = len(candidates or [])
    filtered_count = 0

    for candidate in candidates:
        if contains_excluded_terms(candidate, excluded_keywords):
            continue
        filtered_count += 1
        # existing pool merge logic
        ...

    if db is not None and search_run_id is not None:
        log_variant_trace(
            db,
            search_run_id=search_run_id,
            query_variant=variant.query,
            variant_type=variant.type,
            priority=variant.priority,
            provider="live_combined",
            raw_candidate_count=raw_count,
            filtered_candidate_count=filtered_count,
            deduped_candidate_count=max(0, len(pool) - before_pool_size),
            latency_ms=int(time.time() * 1000) - start_ms,
        )
```

Do not call `db.commit()` inside the retrieval service. Commit from `/search` only.

---

## 6.4. Trace paper profile seed queries

In the block:

```python
for seed_query in paper_profile_seed_queries(paper_profile, max_queries=3):
```

Add the same pattern:

```python
start_ms = int(time.time() * 1000)
before_pool_size = len(pool)
...
log_variant_trace(
    db,
    search_run_id=search_run_id,
    query_variant=seed_query,
    variant_type="paper_profile_seed",
    priority=0.85,
    provider="live_combined",
    raw_candidate_count=raw_count,
    filtered_candidate_count=filtered_count,
    deduped_candidate_count=max(0, len(pool) - before_pool_size),
    latency_ms=int(time.time() * 1000) - start_ms,
)
```

---

## 6.5. Trace fallback query

In the `if not pool:` fallback block, add trace with:

```python
variant_type="fallback"
provider="live_combined"
```

---

## 6.6. Trace Qdrant leg in `hybrid_planned_search`

In `hybrid_planned_search`, update the call to `planned_multi_query_search` by passing:

```python
db=db,
search_run_id=search_run_id,
```

Then trace each Qdrant query:

```python
for v in query_plan.query_variants[:4]:
    start_ms = int(time.time() * 1000)
    try:
        hits = rag_search(...)
        ...
        if db is not None and search_run_id is not None:
            log_variant_trace(
                db,
                search_run_id=search_run_id,
                query_variant=v.query,
                variant_type="qdrant",
                priority=v.priority,
                provider="qdrant",
                raw_candidate_count=len(hits or []),
                filtered_candidate_count=len(hits or []),
                deduped_candidate_count=len(hits or []),
                latency_ms=int(time.time() * 1000) - start_ms,
            )
    except Exception as exc:
        if db is not None and search_run_id is not None:
            log_variant_trace(
                db,
                search_run_id=search_run_id,
                query_variant=v.query,
                variant_type="qdrant",
                priority=v.priority,
                provider="qdrant",
                latency_ms=int(time.time() * 1000) - start_ms,
                error=str(exc),
            )
```

---

# Phase 7 — Add search history endpoints

Add these endpoints to `src/research_rag/api.py`, near other search endpoints.

## 7.1. List search history

```python
@app.get("/search-history", response_model=list[SearchRunSummaryResponse])
def list_search_history(
    topic_id: int | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[SearchRunSummaryResponse]:
    q = db.query(SearchRun).filter(SearchRun.user_id == current_user.id)
    if topic_id is not None:
        q = q.filter(SearchRun.topic_id == topic_id)
    runs = q.order_by(SearchRun.started_at.desc()).limit(limit).all()

    return [
        SearchRunSummaryResponse(
            id=r.id,
            topic_id=r.topic_id,
            query=r.query,
            search_mode=r.search_mode,
            status=r.status,
            result_count=r.result_count,
            latency_ms=r.latency_ms,
            warnings=safe_json_loads(r.warnings_json, []),
            error=r.error or "",
            started_at=r.started_at,
            finished_at=r.finished_at,
        )
        for r in runs
    ]
```

---

## 7.2. Get one search run with full trace

```python
@app.get("/search-history/{search_run_id}", response_model=SearchRunDetailResponse)
def get_search_run_detail(
    search_run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SearchRunDetailResponse:
    run = (
        db.query(SearchRun)
        .filter(SearchRun.id == search_run_id, SearchRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Search run not found")

    results = (
        db.query(SearchResultLog)
        .filter(SearchResultLog.search_run_id == run.id)
        .order_by(SearchResultLog.rank.asc())
        .all()
    )
    variant_traces = (
        db.query(QueryVariantTrace)
        .filter(QueryVariantTrace.search_run_id == run.id)
        .order_by(QueryVariantTrace.created_at.asc())
        .all()
    )
    llm_traces = (
        db.query(LLMTrace)
        .filter(LLMTrace.search_run_id == run.id)
        .order_by(LLMTrace.created_at.asc())
        .all()
    )

    query_plan = None
    if run.query_plan_log:
        query_plan = safe_json_loads(run.query_plan_log.plan_json, {})

    return SearchRunDetailResponse(
        id=run.id,
        topic_id=run.topic_id,
        query=run.query,
        search_mode=run.search_mode,
        request_json=safe_json_loads(run.request_json, {}),
        query_plan=query_plan,
        paper_context_id=run.paper_context_id,
        status=run.status,
        warnings=safe_json_loads(run.warnings_json, []),
        error=run.error or "",
        result_count=run.result_count,
        latency_ms=run.latency_ms,
        started_at=run.started_at,
        finished_at=run.finished_at,
        results=[
            SearchResultLogResponse(
                id=x.id,
                rank=x.rank,
                provider=x.provider,
                provider_id=x.provider_id,
                title=x.title,
                abstract=x.abstract or "",
                year=x.year or "",
                authors=x.authors or "",
                url=x.url or "",
                venue=x.venue or "",
                relevance_score=x.relevance_score,
                relevance_summary=x.relevance_summary or "",
                citation_bibtex=x.citation_bibtex or "",
                matched_chunk=x.matched_chunk or "",
                matched_chunk_count=x.matched_chunk_count,
                score_breakdown=safe_json_loads(x.score_breakdown_json, {}),
                matched_query_variants=safe_json_loads(x.matched_query_variants_json, []),
                created_at=x.created_at,
            )
            for x in results
        ],
        variant_traces=[
            QueryVariantTraceResponse(
                id=x.id,
                query_variant=x.query_variant,
                variant_type=x.variant_type,
                priority=x.priority,
                provider=x.provider,
                raw_candidate_count=x.raw_candidate_count,
                filtered_candidate_count=x.filtered_candidate_count,
                deduped_candidate_count=x.deduped_candidate_count,
                latency_ms=x.latency_ms,
                error=x.error or "",
                created_at=x.created_at,
            )
            for x in variant_traces
        ],
        llm_traces=[
            LLMTraceResponse(
                id=x.id,
                stage=x.stage,
                model=x.model,
                input_json=safe_json_loads(x.input_json, {}),
                output_json=safe_json_loads(x.output_json, {}),
                prompt_tokens=x.prompt_tokens,
                completion_tokens=x.completion_tokens,
                total_tokens=x.total_tokens,
                latency_ms=x.latency_ms,
                error=x.error or "",
                created_at=x.created_at,
            )
            for x in llm_traces
        ],
    )
```

---

## 7.3. Optional: delete one search run

Useful for privacy and cleanup.

```python
@app.delete("/search-history/{search_run_id}")
def delete_search_run(
    search_run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    run = (
        db.query(SearchRun)
        .filter(SearchRun.id == search_run_id, SearchRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Search run not found")
    db.delete(run)
    db.commit()
    return {"ok": True}
```

---

# Phase 8 — Update `log_user_event` to accept `search_run_id`

Modify `src/research_rag/services/personalization.py`.

Current function likely looks like:

```python
def log_user_event(db, user_id, topic_id=None, provider="", provider_id="", event_type="", query=""):
    ...
```

Add an optional parameter:

```python
def log_user_event(
    db,
    user_id: int,
    topic_id: int | None = None,
    provider: str = "",
    provider_id: str = "",
    event_type: str = "",
    query: str = "",
    search_run_id: int | None = None,
):
```

When creating `UserEvent`, pass:

```python
search_run_id=search_run_id,
```

Then update calls in `api.py`:

- Search event: pass `search_run_id=search_run.id`.
- Save event: pass `search_run_id=payload.search_run_id`.
- Annotation event: if you later add `search_run_id` to annotation payload, pass it too. Otherwise leave blank.
- Export event: optional.

---

# Phase 9 — Add `search_run_id` when saving papers

## 9.1. Backend

In `SaveReadingRequest`, Phase 2 already added:

```python
search_run_id: int | None = None
```

In `/reading-list/save`, update the `log_user_event` call:

```python
log_user_event(
    db,
    user_id=current_user.id,
    topic_id=payload.topic_id,
    provider=payload.provider,
    provider_id=payload.provider_id,
    event_type="save",
    search_run_id=payload.search_run_id,
)
```

Optional but useful: add `search_run_id` to `ReadingListItem` model as well if you want saved papers to directly remember which search produced them.

```python
source_search_run_id: Mapped[int | None] = mapped_column(
    ForeignKey("search_runs.id"), nullable=True, index=True
)
```

Then when creating `ReadingListItem`, set:

```python
source_search_run_id=payload.search_run_id,
```

This is optional because `UserEvent` can already store the connection.

---

# Phase 10 — Optional LLM traces

This is recommended but can be done after the main search history works.

## 10.1. Trace `/query-plan` preview

In `/query-plan`, around `build_query_plan(...)`, measure latency:

```python
start_ms = int(time.time() * 1000)
try:
    plan = build_query_plan(...)
    log_llm_trace(
        db,
        search_run_id=None,
        user_id=current_user.id,
        topic_id=topic.id,
        stage="query_planning_preview",
        model="configured_openai_model",
        input_data={
            "original_query": payload.original_query,
            "search_mode": payload.search_mode,
            "topic_title": topic.title,
            "relation_types": relation_types,
            "paper_context_id": preview_ctx,
        },
        output_data=plan.model_dump(),
        latency_ms=int(time.time() * 1000) - start_ms,
    )
except Exception as e:
    log_llm_trace(
        db,
        search_run_id=None,
        user_id=current_user.id,
        topic_id=topic.id,
        stage="query_planning_preview",
        input_data={"original_query": payload.original_query},
        latency_ms=int(time.time() * 1000) - start_ms,
        error=str(e),
    )
    ...
```

## 10.2. Trace query planning inside `/search`

Inside `_query_plan_from_payload_or_llm`, there is no `db` or `search_run_id` right now. There are two options:

### Option A — Simple

Do not trace inside `_query_plan_from_payload_or_llm`. After it returns `query_plan_out`, add one `LLMTrace` in `/search`:

```python
log_llm_trace(
    db,
    search_run_id=search_run.id,
    user_id=current_user.id,
    topic_id=topic.id,
    stage="query_planning_search",
    input_data={
        "query": payload.query,
        "search_mode": effective_mode,
        "paper_context_id": payload.paper_context_id,
        "relation_types": [str(x) for x in payload.relation_types],
        "used_override": payload.query_plan_override is not None,
    },
    output_data=query_plan_out.model_dump() if query_plan_out else {},
)
```

This does not capture token usage but is easy.

### Option B — Better

Modify `build_query_plan(...)` in `services/query_planning.py` or OpenAI wrapper to return metadata:

```python
plan, trace_meta = build_query_plan(..., return_trace=True)
```

Then store:

```python
model
prompt_tokens
completion_tokens
total_tokens
latency_ms
```

This is better but more invasive.

---

# Phase 11 — Frontend updates in `web/src/App.jsx`

The frontend currently stores current search metadata in:

```javascript
const [lastSearchMeta, setLastSearchMeta] = useState(null);
```

and after search:

```javascript
setLastSearchMeta({
  search_mode: data.search_mode,
  query_plan: data.query_plan || null,
  warnings: data.warnings || [],
});
```

## 11.1. Store `search_run_id` after search

Change to:

```javascript
setLastSearchMeta({
  search_run_id: data.search_run_id || null,
  search_mode: data.search_mode,
  query_plan: data.query_plan || null,
  warnings: data.warnings || [],
});
```

---

## 11.2. Pass `search_run_id` when saving paper

Find the function that saves a result to reading list. In the body payload, add:

```javascript
search_run_id: lastSearchMeta?.search_run_id || null,
```

Example:

```javascript
await apiFetch("/reading-list/save", {
  method: "POST",
  body: JSON.stringify({
    topic_id: selectedTopicId,
    provider: paper.provider,
    provider_id: paper.provider_id,
    title: paper.title,
    abstract: paper.abstract || "",
    year: paper.year || "",
    authors: paper.authors || "",
    url: paper.url || "",
    venue: paper.venue || "",
    relevance_score: paper.relevance_score || 0,
    relevance_summary: paper.relevance_summary || "",
    citation_bibtex: paper.citation_bibtex || "",
    search_run_id: lastSearchMeta?.search_run_id || null,
  }),
});
```

---

## 11.3. Add state for history

Near other React states, add:

```javascript
const [searchHistory, setSearchHistory] = useState([]);
const [selectedSearchRun, setSelectedSearchRun] = useState(null);
const [isLoadingHistory, setIsLoadingHistory] = useState(false);
```

---

## 11.4. Add function to load history

```javascript
async function loadSearchHistory() {
  if (!selectedTopicId) return;
  setIsLoadingHistory(true);
  try {
    const data = await apiFetch(`/search-history?topic_id=${selectedTopicId}&limit=30`);
    setSearchHistory(data || []);
  } catch (err) {
    setError(err.message || "Failed to load search history");
  } finally {
    setIsLoadingHistory(false);
  }
}
```

Call it after successful search:

```javascript
await loadSearchHistory();
```

or use a button to manually refresh.

---

## 11.5. Add function to open one history run

```javascript
async function openSearchRun(searchRunId) {
  try {
    const data = await apiFetch(`/search-history/${searchRunId}`);
    setSelectedSearchRun(data);
  } catch (err) {
    setError(err.message || "Failed to open search run");
  }
}
```

---

## 11.6. Add UI section: Search History

Add this inside the Research tab, preferably below the search controls or next to the result list.

```jsx
<section className="panel" style={{ marginTop: 16 }}>
  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
    <h3 style={{ margin: 0 }}>Search History</h3>
    <button className="button button-secondary" onClick={loadSearchHistory} disabled={isLoadingHistory || !selectedTopicId}>
      {isLoadingHistory ? "Loading..." : "Refresh"}
    </button>
  </div>

  {searchHistory.length === 0 ? (
    <p style={{ color: "#607473" }}>No search history yet.</p>
  ) : (
    <div style={{ display: "grid", gap: 8, marginTop: 12 }}>
      {searchHistory.map((run) => (
        <button
          key={run.id}
          className="button button-secondary"
          onClick={() => openSearchRun(run.id)}
          style={{ textAlign: "left", justifyContent: "flex-start" }}
        >
          <div>
            <div><strong>{run.query}</strong></div>
            <div style={{ fontSize: 12, color: "#607473" }}>
              {run.search_mode} · {run.status} · {run.result_count} results · {run.latency_ms} ms
            </div>
          </div>
        </button>
      ))}
    </div>
  )}
</section>
```

---

## 11.7. Add UI section: Trace Viewer

When `selectedSearchRun` is not null, render:

```jsx
{selectedSearchRun && (
  <section className="panel" style={{ marginTop: 16 }}>
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
      <h3 style={{ margin: 0 }}>Search Trace</h3>
      <button className="button button-secondary" onClick={() => setSelectedSearchRun(null)}>Close</button>
    </div>

    <p style={{ color: "#607473" }}>
      <strong>Query:</strong> {selectedSearchRun.query}<br />
      <strong>Mode:</strong> {selectedSearchRun.search_mode}<br />
      <strong>Status:</strong> {selectedSearchRun.status}<br />
      <strong>Latency:</strong> {selectedSearchRun.latency_ms} ms
    </p>

    {selectedSearchRun.query_plan && (
      <details open>
        <summary><strong>Query plan</strong></summary>
        <pre style={{ whiteSpace: "pre-wrap" }}>
          {JSON.stringify(selectedSearchRun.query_plan, null, 2)}
        </pre>
      </details>
    )}

    <details open>
      <summary><strong>Variant traces</strong></summary>
      <div style={{ display: "grid", gap: 8, marginTop: 8 }}>
        {(selectedSearchRun.variant_traces || []).map((t) => (
          <div key={t.id} style={{ border: "1px solid #d8e2df", borderRadius: 8, padding: 8 }}>
            <div><strong>{t.query_variant}</strong></div>
            <div style={{ fontSize: 12, color: "#607473" }}>
              {t.provider} · {t.variant_type} · raw {t.raw_candidate_count} · filtered {t.filtered_candidate_count} · deduped {t.deduped_candidate_count} · {t.latency_ms} ms
            </div>
            {t.error && <div style={{ color: "#b91c1c" }}>{t.error}</div>}
          </div>
        ))}
      </div>
    </details>

    <details>
      <summary><strong>Returned results</strong></summary>
      <div style={{ display: "grid", gap: 8, marginTop: 8 }}>
        {(selectedSearchRun.results || []).map((r) => (
          <div key={r.id} style={{ border: "1px solid #d8e2df", borderRadius: 8, padding: 8 }}>
            <div><strong>#{r.rank} — {r.title}</strong></div>
            <div style={{ fontSize: 12, color: "#607473" }}>
              {r.provider} · {r.year} · score {r.relevance_score}
            </div>
            <details>
              <summary>Score breakdown</summary>
              <pre style={{ whiteSpace: "pre-wrap" }}>
                {JSON.stringify(r.score_breakdown, null, 2)}
              </pre>
            </details>
            <details>
              <summary>Matched query variants</summary>
              <pre style={{ whiteSpace: "pre-wrap" }}>
                {JSON.stringify(r.matched_query_variants, null, 2)}
              </pre>
            </details>
          </div>
        ))}
      </div>
    </details>

    {(selectedSearchRun.llm_traces || []).length > 0 && (
      <details>
        <summary><strong>LLM traces</strong></summary>
        <pre style={{ whiteSpace: "pre-wrap" }}>
          {JSON.stringify(selectedSearchRun.llm_traces, null, 2)}
        </pre>
      </details>
    )}
  </section>
)}
```

---

# Phase 12 — Migration / DB initialization

The current app uses:

```python
Base.metadata.create_all(bind=get_engine())
```

So new tables will be created automatically on a fresh DB.

However, for an existing database, `create_all` does not add new columns to existing tables. Therefore:

## Minimum local/dev solution

If using local SQLite and losing old logs is acceptable:

```bash
rm research_rag.db
python run_server.py
```

This recreates all tables.

## Better solution

Add Alembic migrations. Recommended migration operations:

```text
create_table search_runs
create_table search_result_logs
create_table query_variant_traces
create_table llm_traces
add_column user_events.search_run_id nullable
optional add_column reading_list_items.source_search_run_id nullable
```

## Temporary no-Alembic solution

Add a startup fixer similar to `_fix_user_profiles_table()` for:

```text
user_events.search_run_id
reading_list_items.source_search_run_id
```

But do not rely on manual startup fixers long-term. Use Alembic before production.

---

# Phase 13 — Privacy and security rules

Do **not** store:

```text
API keys
JWT tokens
Firebase tokens
Authorization headers
full PDF text
raw uploaded files
user passwords
```

For `LLMTrace.input_json`, store compact metadata such as:

```json
{
  "original_query": "...",
  "search_mode": "paper_aware",
  "topic_title": "...",
  "paper_context_id": 3,
  "relation_types": ["same_problem"]
}
```

Avoid storing the complete uploaded PDF content. If needed, store only:

```text
filename
paper_context_id
extracted_text_length
paper profile summary
```

---

# Phase 14 — Acceptance criteria

After implementation, these checks should pass.

## Backend checks

1. `POST /search` returns:

```json
{
  "search_run_id": 123,
  "query": "...",
  "results": [...]
}
```

2. Database contains one row in `search_runs` per search.

3. Database contains one row in `search_result_logs` per returned result.

4. For `llm_text`, `paper_aware`, and `hybrid`, database contains rows in `query_variant_traces`.

5. If a query variant fails, `query_variant_traces.error` stores the failure while the search can still continue if other variants work.

6. `GET /search-history?topic_id=...` returns recent searches.

7. `GET /search-history/{search_run_id}` returns:

```text
request_json
query_plan
results
variant_traces
llm_traces, if implemented
```

8. A failed search creates a `search_runs` row with:

```text
status = failed
error != ""
finished_at != null
```

## Frontend checks

1. After search, `lastSearchMeta.search_run_id` is populated.

2. Saving a paper sends `search_run_id` to `/reading-list/save`.

3. Search History panel lists previous searches.

4. Clicking a history item opens the trace viewer.

5. Trace viewer shows:

```text
query plan
variant traces
returned results
score breakdown
matched query variants
```

---

# Phase 15 — Recommended implementation order

Follow this exact order to reduce bugs:

```text
1. Add models in models.py.
2. Add schemas in schemas.py.
3. Add search_tracing.py helper file.
4. Update imports in api.py.
5. Modify /search to create SearchRun and return search_run_id.
6. Persist SearchResultLog rows.
7. Add /search-history endpoints.
8. Update multi_query_retrieval.py to log QueryVariantTrace.
9. Add search_run_id to SaveReadingRequest and save events.
10. Update frontend App.jsx.
11. Add tests.
12. Add Alembic migration or reset local DB for development.
```

---

# Notes for the AI coding agent

- Keep existing `SearchLog` and `QueryPlanLog`; do not delete them.
- New `SearchRun` is the canonical parent object for future history/trace features.
- Use `Text` columns for JSON fields to match current code style.
- Do not commit `.env`, Firebase service account keys, `research_rag.db`, `node_modules`, `dist`, or `.git` into any new ZIP/repo.
- Avoid changing the search ranking logic while adding traces. The first implementation should only observe and persist what already happens.
- Do not call `db.commit()` inside retrieval services. Use `db.add(...)` there and commit in `api.py`.
- Make sure history endpoints filter by `SearchRun.user_id == current_user.id` so users cannot see other users' traces.
- Make `search_run_id` optional in request/response schemas for backward compatibility.

