# Phase 3 Guide — Review History, Trace Viewer, Cost Tracking, and Inspectable Review UI

This guide is for an AI coding agent/Cursor to upgrade the current `research_rag` project after Phase 1 and Phase 2.

Phase 1 added:

```text
saved papers
→ EvidenceCards
→ one evidence-grounded literature review
→ ReviewRun + ReviewEvidence + LLMTrace
```

Phase 2 added:

```text
EvidenceCards
→ section plan
→ section-wise writing
→ paragraph-level verification
→ ReviewSectionDraft + verification
```

Phase 3 should make the review pipeline **inspectable, debuggable, auditable, and reusable**.

The goal is to let users and developers answer:

```text
Which review runs were generated?
Which papers and evidence cards were used?
Which sections were generated?
Which claims were weak or unsupported?
Which LLM calls happened?
How many tokens were used?
How much did the run approximately cost?
Can I reopen, inspect, or delete a previous review run?
```

---

## 1. Phase 3 Scope

### Must implement

```text
1. Add review-run history API.
2. Add review-run trace API.
3. Add review-run delete API.
4. Add nullable review_run_id to LLMTrace.
5. Update review services to log review_run_id in LLMTrace.
6. Add token/cost aggregation for each ReviewRun.
7. Update ReviewRun detail endpoint to return evidence, sections, traces, metrics, and cost.
8. Add frontend Review History panel.
9. Add frontend Review Trace Viewer.
10. Add tests for review history, trace isolation, delete behavior, and cost aggregation.
```

### Must not implement yet

```text
- user approval loop before generation
- section editing workflow
- STORM-lite gap retrieval
- multi-round refinement
- side-by-side review comparison UI
- Word/PDF export
- premium GPT-4o polishing mode
```

---

## 2. Files to Modify or Add

### Modify

```text
src/research_rag/models.py
src/research_rag/schemas.py
src/research_rag/api.py
src/research_rag/services/search_tracing.py
src/research_rag/services/literature_review_v2.py
src/research_rag/services/review_extraction.py
src/research_rag/services/review_planning.py
src/research_rag/services/review_synthesis.py
src/research_rag/services/review_verification.py
web/src/App.jsx
```

### Add

```text
src/research_rag/services/review_serialization.py
src/research_rag/services/review_costing.py
tests/test_review_history_and_traces.py
```

---

# Task A — Add `review_run_id` to LLMTrace

## File

```text
src/research_rag/models.py
```

Find `LLMTrace` and add:

```python
review_run_id: Mapped[int | None] = mapped_column(
    ForeignKey("review_runs.id"),
    nullable=True,
    index=True,
)
```

Optional relationship:

```python
review_run: Mapped["ReviewRun | None"] = relationship()
```

Important:

```text
- review_run_id must be nullable.
- Search traces should still use search_run_id.
- Review traces should use review_run_id.
- Some query-plan preview traces may have neither search_run_id nor review_run_id.
```

---

# Task B — Add Startup Fixer for Old Databases

## File

```text
src/research_rag/api.py
```

Add a schema fixer near `_fix_trace_tables()` or `_fix_review_tables()`:

```python
def _fix_review_trace_tables() -> None:
    engine = get_engine()
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    if "llm_traces" not in tables:
        return

    columns = {column["name"] for column in inspector.get_columns("llm_traces")}

    with engine.begin() as conn:
        if "review_run_id" not in columns:
            conn.execute(text("ALTER TABLE llm_traces ADD COLUMN review_run_id INTEGER"))

        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_llm_traces_review_run_id "
                "ON llm_traces (review_run_id)"
            )
        )
```

Call it during startup after:

```python
Base.metadata.create_all(bind=get_engine())
```

Example:

```python
try:
    _fix_review_trace_tables()
except Exception as exc:
    print(f"Warning: review trace table schema fixer failed: {exc}")
```

If the project uses Alembic, create a proper migration instead of relying only on startup fixers.

---

# Task C — Update `log_llm_trace` to Accept `review_run_id`

## File

```text
src/research_rag/services/search_tracing.py
```

Find:

```python
def log_llm_trace(...):
```

Add optional argument:

```python
review_run_id: int | None = None,
```

Then set it when creating the `LLMTrace` row:

```python
trace = LLMTrace(
    search_run_id=search_run_id,
    review_run_id=review_run_id,
    user_id=user_id,
    topic_id=topic_id,
    stage=stage,
    model=model,
    input_json=safe_json_dumps(input_data or {}),
    output_json=safe_json_dumps(output_data or {}),
    prompt_tokens=prompt_tokens,
    completion_tokens=completion_tokens,
    total_tokens=total_tokens,
    latency_ms=latency_ms,
    error=error or "",
)
```

Do not break existing search traces. `review_run_id` must default to `None`.

---

# Task D — Pass `review_run_id` from Review Services

## Files

```text
src/research_rag/services/review_extraction.py
src/research_rag/services/review_planning.py
src/research_rag/services/review_synthesis.py
src/research_rag/services/review_verification.py
src/research_rag/services/literature_review_v2.py
```

Every review-stage `log_llm_trace(...)` call should include:

```python
review_run_id=review_run.id,
```

Example:

```python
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
    },
    output_data={
        "evidence_id": evidence.id,
        "confidence": confidence,
    },
    prompt_tokens=usage.get("prompt_tokens", 0),
    completion_tokens=usage.get("completion_tokens", 0),
    total_tokens=usage.get("total_tokens", 0),
    latency_ms=usage.get("latency_ms", 0),
    error=usage.get("error", ""),
)
```

Expected review stages:

```text
review_extract
review_plan
review_synthesize
review_verify
review_generate  # only if the old direct-generation fallback still exists
```

---

# Task E — Add Cost Aggregation Service

## New file

```text
src/research_rag/services/review_costing.py
```

Purpose:

```text
Aggregate LLMTrace token usage for one ReviewRun and estimate GPT-4o-mini cost.
```

Implementation:

```python
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import LLMTrace


# Default GPT-4o-mini pricing in USD per 1M tokens.
# Keep this centralized so it can be updated later.
MODEL_PRICING_USD_PER_1M = {
    "gpt-4o-mini": {
        "input": 0.15,
        "output": 0.60,
    }
}


def estimate_trace_cost_usd(
    *,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    pricing = MODEL_PRICING_USD_PER_1M.get(model)
    if not pricing:
        return 0.0

    input_cost = (prompt_tokens / 1_000_000.0) * pricing["input"]
    output_cost = (completion_tokens / 1_000_000.0) * pricing["output"]
    return input_cost + output_cost


def aggregate_review_run_cost(db: Session, *, review_run_id: int) -> dict:
    traces = (
        db.query(LLMTrace)
        .filter(LLMTrace.review_run_id == review_run_id)
        .all()
    )

    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_tokens = 0
    total_latency_ms = 0
    estimated_cost_usd = 0.0
    stages: dict[str, dict] = {}

    for trace in traces:
        prompt_tokens = int(getattr(trace, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(trace, "completion_tokens", 0) or 0)
        trace_total_tokens = int(getattr(trace, "total_tokens", 0) or 0)
        latency_ms = int(getattr(trace, "latency_ms", 0) or 0)
        model = getattr(trace, "model", "") or ""
        stage = getattr(trace, "stage", "unknown") or "unknown"

        total_prompt_tokens += prompt_tokens
        total_completion_tokens += completion_tokens
        total_tokens += trace_total_tokens
        total_latency_ms += latency_ms

        cost = estimate_trace_cost_usd(
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        estimated_cost_usd += cost

        if stage not in stages:
            stages[stage] = {
                "call_count": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "latency_ms": 0,
                "estimated_cost_usd": 0.0,
            }

        stages[stage]["call_count"] += 1
        stages[stage]["prompt_tokens"] += prompt_tokens
        stages[stage]["completion_tokens"] += completion_tokens
        stages[stage]["total_tokens"] += trace_total_tokens
        stages[stage]["latency_ms"] += latency_ms
        stages[stage]["estimated_cost_usd"] += cost

    return {
        "trace_count": len(traces),
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "total_tokens": total_tokens,
        "total_latency_ms": total_latency_ms,
        "estimated_cost_usd": round(estimated_cost_usd, 6),
        "stages": stages,
        "pricing_note": "Estimated from configured per-1M-token prices; actual billing may differ.",
    }
```

---

# Task F — Save Cost Summary in ReviewRun

## File

```text
src/research_rag/services/literature_review_v2.py
```

Add import:

```python
from .review_costing import aggregate_review_run_cost
```

After all review LLM traces are created and flushed, calculate cost:

```python
db.flush()
cost_summary = aggregate_review_run_cost(db, review_run_id=review_run.id)
review_run.cost_json = safe_json_dumps(cost_summary)
```

Important:

```text
- Do this after review_extract, review_plan, review_synthesize, and review_verify traces are saved.
- If traces are created but not visible to the query yet, call db.flush() first.
- Do not call additional LLMs for cost calculation.
```

---

# Task G — Add Review Serialization Service

## New file

```text
src/research_rag/services/review_serialization.py
```

Purpose:

```text
Centralize ReviewRun → API response formatting.
```

Implementation:

```python
from __future__ import annotations

from ..models import LLMTrace, ReviewEvidence, ReviewRun, ReviewSectionDraft
from .review_utils import safe_json_loads


def serialize_review_evidence(ev: ReviewEvidence) -> dict:
    return {
        "id": ev.id,
        "paper_id": ev.paper_id,
        "reading_list_item_id": ev.reading_list_item_id,
        "title": ev.title,
        "year": ev.year,
        "confidence": ev.confidence,
        "evidence": safe_json_loads(ev.evidence_json, {}),
        "warnings": safe_json_loads(ev.warnings_json, []),
    }


def serialize_review_section(section: ReviewSectionDraft) -> dict:
    return {
        "id": section.id,
        "section_order": section.section_order,
        "title": section.title,
        "purpose": section.purpose,
        "questions": safe_json_loads(section.questions_json, []),
        "evidence_ids": safe_json_loads(section.evidence_ids_json, []),
        "section_text": section.section_text,
        "citations": safe_json_loads(section.citations_json, []),
        "verification": safe_json_loads(section.verification_json, {}),
        "warnings": safe_json_loads(section.warnings_json, []),
        "status": section.status,
    }


def serialize_llm_trace(trace: LLMTrace) -> dict:
    return {
        "id": trace.id,
        "stage": trace.stage,
        "model": trace.model,
        "prompt_tokens": getattr(trace, "prompt_tokens", 0) or 0,
        "completion_tokens": getattr(trace, "completion_tokens", 0) or 0,
        "total_tokens": getattr(trace, "total_tokens", 0) or 0,
        "latency_ms": getattr(trace, "latency_ms", 0) or 0,
        "error": getattr(trace, "error", "") or "",
        "input": safe_json_loads(getattr(trace, "input_json", None), {}),
        "output": safe_json_loads(getattr(trace, "output_json", None), {}),
        "created_at": trace.created_at,
    }


def serialize_review_run_summary(run: ReviewRun) -> dict:
    topic = run.topic
    return {
        "id": run.id,
        "topic_id": run.topic_id,
        "topic_title": topic.title if topic else "",
        "mode": run.mode,
        "model": run.model,
        "status": run.status,
        "paper_count": run.paper_count,
        "evidence_count": run.evidence_count,
        "section_count": getattr(run, "section_count", 0) or 0,
        "created_at": run.created_at,
        "finished_at": run.finished_at,
        "latency_ms": run.latency_ms,
        "metrics": safe_json_loads(run.metrics_json, {}),
        "cost": safe_json_loads(run.cost_json, {}),
        "review_preview": (run.final_review or "")[:500],
    }


def serialize_review_run_detail(run: ReviewRun, traces: list[LLMTrace] | None = None) -> dict:
    topic = run.topic
    trace_payload = [serialize_llm_trace(trace) for trace in traces] if traces is not None else []

    return {
        "id": run.id,
        "topic_id": run.topic_id,
        "topic_title": topic.title if topic else "",
        "mode": run.mode,
        "model": run.model,
        "status": run.status,
        "paper_count": run.paper_count,
        "evidence_count": run.evidence_count,
        "section_count": getattr(run, "section_count", 0) or 0,
        "final_review": run.final_review,
        "plan": safe_json_loads(getattr(run, "plan_json", None), {}),
        "metrics": safe_json_loads(run.metrics_json, {}),
        "warnings": safe_json_loads(run.warnings_json, []),
        "cost": safe_json_loads(run.cost_json, {}),
        "evidence": [serialize_review_evidence(ev) for ev in sorted(run.evidence_items, key=lambda item: item.id)],
        "sections": [serialize_review_section(s) for s in sorted(getattr(run, "section_drafts", []), key=lambda item: item.section_order)],
        "traces": trace_payload,
        "created_at": run.created_at,
        "finished_at": run.finished_at,
        "latency_ms": run.latency_ms,
    }
```

---

# Task H — Update Schemas

## File

```text
src/research_rag/schemas.py
```

Add or update these schemas.

```python
class ReviewLLMTraceResponse(BaseModel):
    id: int
    stage: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    error: str = ""
    input: dict = {}
    output: dict = {}
    created_at: datetime | None = None


class ReviewRunSummaryResponse(BaseModel):
    id: int
    topic_id: int
    topic_title: str = ""
    mode: str
    model: str
    status: str
    paper_count: int = 0
    evidence_count: int = 0
    section_count: int = 0
    created_at: datetime | None = None
    finished_at: datetime | None = None
    latency_ms: int = 0
    metrics: dict = {}
    cost: dict = {}
    review_preview: str = ""


class ReviewRunListResponse(BaseModel):
    items: list[ReviewRunSummaryResponse]
    total: int
    limit: int
    offset: int
```

Update `ReviewRunDetailResponse`:

```python
class ReviewRunDetailResponse(BaseModel):
    id: int
    topic_id: int
    topic_title: str
    mode: str
    model: str
    status: str
    paper_count: int
    evidence_count: int
    section_count: int = 0
    final_review: str
    plan: dict = {}
    metrics: dict = {}
    warnings: list[str] = []
    cost: dict = {}
    evidence: list[ReviewEvidenceResponse] = []
    sections: list[ReviewSectionDraftResponse] = []
    traces: list[ReviewLLMTraceResponse] = []
    created_at: datetime | None = None
    finished_at: datetime | None = None
    latency_ms: int = 0
```

If using strict Pydantic style, replace mutable defaults with `Field(default_factory=list)` or `Field(default_factory=dict)`.

---

# Task I — Add Review History APIs

## File

```text
src/research_rag/api.py
```

Add imports:

```python
ReviewRunListResponse,
ReviewRunSummaryResponse,
ReviewLLMTraceResponse,
```

Add service imports:

```python
from .services.review_serialization import (
    serialize_llm_trace,
    serialize_review_run_detail,
    serialize_review_run_summary,
)
```

## 1. GET `/review-runs`

```python
@app.get("/review-runs", response_model=ReviewRunListResponse)
def list_review_runs(
    topic_id: int | None = None,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewRunListResponse:
    limit = max(1, min(limit, 100))
    offset = max(0, offset)

    query = db.query(ReviewRun).filter(ReviewRun.user_id == current_user.id)

    if topic_id is not None:
        query = query.filter(ReviewRun.topic_id == topic_id)
    if status:
        query = query.filter(ReviewRun.status == status)

    total = query.count()
    runs = (
        query.order_by(ReviewRun.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    items = [ReviewRunSummaryResponse(**serialize_review_run_summary(run)) for run in runs]
    return ReviewRunListResponse(items=items, total=total, limit=limit, offset=offset)
```

## 2. Update GET `/review-runs/{review_run_id}`

If this endpoint already exists, replace its body with serializer-based logic:

```python
@app.get("/review-runs/{review_run_id}", response_model=ReviewRunDetailResponse)
def get_review_run(
    review_run_id: int,
    include_traces: bool = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewRunDetailResponse:
    run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    traces = []
    if include_traces:
        traces = (
            db.query(LLMTrace)
            .filter(LLMTrace.review_run_id == run.id, LLMTrace.user_id == current_user.id)
            .order_by(LLMTrace.created_at.asc(), LLMTrace.id.asc())
            .all()
        )

    return ReviewRunDetailResponse(**serialize_review_run_detail(run, traces=traces))
```

## 3. GET `/review-runs/{review_run_id}/traces`

```python
@app.get("/review-runs/{review_run_id}/traces", response_model=list[ReviewLLMTraceResponse])
def get_review_run_traces(
    review_run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ReviewLLMTraceResponse]:
    run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    traces = (
        db.query(LLMTrace)
        .filter(LLMTrace.review_run_id == review_run_id, LLMTrace.user_id == current_user.id)
        .order_by(LLMTrace.created_at.asc(), LLMTrace.id.asc())
        .all()
    )

    return [ReviewLLMTraceResponse(**serialize_llm_trace(trace)) for trace in traces]
```

## 4. DELETE `/review-runs/{review_run_id}`

```python
@app.delete("/review-runs/{review_run_id}")
def delete_review_run(
    review_run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    db.query(LLMTrace).filter(
        LLMTrace.review_run_id == review_run_id,
        LLMTrace.user_id == current_user.id,
    ).delete(synchronize_session=False)

    db.query(ReviewSectionDraft).filter(
        ReviewSectionDraft.review_run_id == review_run_id
    ).delete(synchronize_session=False)

    db.query(ReviewEvidence).filter(
        ReviewEvidence.review_run_id == review_run_id
    ).delete(synchronize_session=False)

    db.delete(run)
    db.commit()

    return {"status": "deleted", "review_run_id": review_run_id}
```

Do not automatically clear `ResearchTopic.review`. A deleted run may still have produced the current topic review text. Add an explicit clear option later if needed.

---

# Task J — Update Existing Cleanup Logic

## File

```text
src/research_rag/api.py
```

Update `_delete_review_run_children`:

```python
def _delete_review_run_children(db: Session, review_run_ids: list[int]) -> None:
    if not review_run_ids:
        return

    db.query(LLMTrace).filter(
        LLMTrace.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)

    db.query(ReviewSectionDraft).filter(
        ReviewSectionDraft.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)

    db.query(ReviewEvidence).filter(
        ReviewEvidence.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)
```

Update `delete_topic`, `admin_delete_user`, and `/admin/cleanup` so the order is:

```text
LLMTrace(review_run_id)
→ ReviewSectionDraft
→ ReviewEvidence
→ ReviewRun
→ ReadingListItem / ResearchTopic / User
```

For `/admin/cleanup`, add before deleting review section drafts/evidence/runs:

```python
db.execute(
    text(
        """
        DELETE FROM llm_traces
        WHERE review_run_id IN (
            SELECT id FROM review_runs WHERE user_id != :uid
        )
        """
    ),
    params,
)
```

Then keep:

```text
DELETE FROM review_section_drafts ...
DELETE FROM review_evidence ...
DELETE FROM review_runs ...
```

---

# Task K — Minimal Frontend Review History Panel

## File

```text
web/src/App.jsx
```

Add state:

```javascript
const [reviewRuns, setReviewRuns] = useState([]);
const [selectedReviewRun, setSelectedReviewRun] = useState(null);
const [isLoadingReviewRuns, setIsLoadingReviewRuns] = useState(false);
const [isLoadingReviewRunDetail, setIsLoadingReviewRunDetail] = useState(false);
```

Add API functions using the existing frontend request helper style:

```javascript
async function loadReviewRuns(topicId) {
  if (!topicId) return;
  setIsLoadingReviewRuns(true);
  try {
    const data = await apiGet(`/review-runs?topic_id=${topicId}&limit=20`);
    setReviewRuns(data.items || []);
  } finally {
    setIsLoadingReviewRuns(false);
  }
}

async function openReviewRun(reviewRunId) {
  setIsLoadingReviewRunDetail(true);
  try {
    const data = await apiGet(`/review-runs/${reviewRunId}?include_traces=true`);
    setSelectedReviewRun(data);
  } finally {
    setIsLoadingReviewRunDetail(false);
  }
}

async function deleteReviewRun(reviewRunId) {
  if (!window.confirm("Delete this review run?")) return;
  await apiDelete(`/review-runs/${reviewRunId}`);
  setSelectedReviewRun(null);
  await loadReviewRuns(selectedTopicId);
}
```

Load history when selected topic changes:

```javascript
useEffect(() => {
  if (selectedTopicId) {
    loadReviewRuns(selectedTopicId);
    setSelectedReviewRun(null);
  }
}, [selectedTopicId]);
```

Show Review History card in the Review tab:

```text
Review History
- run id
- status
- created time
- paper/evidence/section count
- estimated cost
- open button
- delete button
```

Show detail with tabs or sections:

```text
Final Review
Plan
Evidence Cards
Sections + Verification
LLM Traces
Cost Summary
```

Keep UI simple. Do not build section editing yet.

---

# Task L — Tests

## New file

```text
tests/test_review_history_and_traces.py
```

Use existing fixtures and auth override style.

## Test 1 — list review runs only returns current user's runs

```python
def test_list_review_runs_returns_current_user_runs(client, db_session):
    # Arrange user A and user B, each with one ReviewRun.
    # Authenticate as user A.
    response = client.get(f"/review-runs?topic_id={topic_a.id}")

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert len(data["items"]) == 1
    assert data["items"][0]["topic_id"] == topic_a.id
```

## Test 2 — detail includes evidence, sections, and traces

```python
def test_review_run_detail_includes_traces(client, db_session):
    # Arrange ReviewRun, ReviewEvidence, ReviewSectionDraft, LLMTrace(review_run_id=run.id).
    response = client.get(f"/review-runs/{run.id}?include_traces=true")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == run.id
    assert len(data["evidence"]) == 1
    assert len(data["sections"]) == 1
    assert len(data["traces"]) == 1
    assert data["traces"][0]["stage"] == "review_extract"
```

## Test 3 — other user cannot view review run

```python
def test_review_run_detail_forbidden_for_other_user(client, db_session):
    # Arrange run owned by user A, authenticate as user B.
    response = client.get(f"/review-runs/{run_a.id}")
    assert response.status_code == 404
```

Use `404` instead of `403` to avoid leaking existence of another user's review run.

## Test 4 — traces endpoint returns only matching traces

```python
def test_review_run_traces_returns_only_matching_review_run(client, db_session):
    # Arrange two runs for the same user, one trace for each run.
    response = client.get(f"/review-runs/{run_1.id}/traces")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["stage"] == "review_extract"
```

## Test 5 — delete review run removes children and traces

```python
def test_delete_review_run_removes_children_and_traces(client, db_session):
    response = client.delete(f"/review-runs/{run.id}")

    assert response.status_code == 200
    assert response.json()["status"] == "deleted"
    assert db_session.query(ReviewRun).count() == 0
    assert db_session.query(ReviewEvidence).count() == 0
    assert db_session.query(ReviewSectionDraft).count() == 0
    assert db_session.query(LLMTrace).filter(LLMTrace.review_run_id == run.id).count() == 0
```

## Test 6 — cost aggregation

```python
def test_aggregate_review_run_cost(db_session):
    # Arrange ReviewRun and two LLMTrace rows:
    # trace 1: prompt_tokens=1000, completion_tokens=500, model="gpt-4o-mini"
    # trace 2: prompt_tokens=2000, completion_tokens=1000, model="gpt-4o-mini"
    result = aggregate_review_run_cost(db_session, review_run_id=run.id)

    assert result["trace_count"] == 2
    assert result["total_prompt_tokens"] == 3000
    assert result["total_completion_tokens"] == 1500
    assert result["estimated_cost_usd"] > 0
```

---

# Task M — Trace Privacy and Size Policy

For review traces, save compact data.

## Save

```text
review_run_id
stage
model
token usage
latency
input summary
output summary
warnings
error
```

## Do not save

```text
full raw PDFs
very large chunks
API keys
private auth tokens
huge prompts containing full paper text
```

For input trace data, prefer:

```python
input_data={
    "review_run_id": review_run.id,
    "evidence_count": len(evidence_items),
    "section_title": section.get("title", ""),
    "evidence_ids": evidence_ids,
}
```

For output trace data, prefer:

```python
output_data={
    "section_draft_id": draft.id,
    "text_preview": text[:1200],
}
```

---

# Task N — Cost Controls

Phase 3 should not add generation cost.

```text
1. Do not add extra LLM calls.
2. Aggregate existing traces only.
3. Store trace summaries, not huge prompts.
4. Review history default limit = 20.
5. Review history hard cap = 100.
6. Traces endpoint returns traces for one run only.
```

---

# Task O — Acceptance Criteria

Phase 3 is complete when:

```text
[ ] LLMTrace has nullable review_run_id.
[ ] Startup fixer adds llm_traces.review_run_id for old DBs.
[ ] log_llm_trace accepts review_run_id without breaking SearchRun traces.
[ ] Review services pass review_run_id into all review LLMTrace rows.
[ ] ReviewRun.cost_json is populated after generation.
[ ] GET /review-runs lists current user's review runs.
[ ] GET /review-runs supports topic_id filter.
[ ] GET /review-runs/{id} returns evidence, sections, traces, metrics, and cost.
[ ] GET /review-runs/{id}/traces returns traces only for that run.
[ ] DELETE /review-runs/{id} deletes review run, evidence, sections, and review traces.
[ ] Other users cannot view/delete another user's review run.
[ ] delete_topic/admin_delete_user/admin_cleanup remove review traces safely.
[ ] Frontend shows review history.
[ ] Frontend can open review-run detail.
[ ] Tests pass without real OpenAI calls.
```

Run:

```bash
pip install -r requirements.txt
pytest -q tests/test_literature_review_v2.py \
          tests/test_literature_review_v2_sections.py \
          tests/test_review_history_and_traces.py \
          tests/test_search_history.py \
          tests/test_schema_fixers.py
```

---

# Suggested API Response Examples

## GET `/review-runs?topic_id=7`

```json
{
  "items": [
    {
      "id": 42,
      "topic_id": 7,
      "topic_title": "Agentic Literature Search",
      "mode": "evidence_first",
      "model": "gpt-4o-mini",
      "status": "completed",
      "paper_count": 12,
      "evidence_count": 12,
      "section_count": 4,
      "created_at": "2026-05-15T10:00:00",
      "finished_at": "2026-05-15T10:01:12",
      "latency_ms": 72000,
      "metrics": {
        "average_supported_paragraph_ratio": 0.91,
        "unsupported_issue_count": 1
      },
      "cost": {
        "total_tokens": 54000,
        "estimated_cost_usd": 0.0132
      },
      "review_preview": "The literature on agentic literature search..."
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

## GET `/review-runs/42/traces`

```json
[
  {
    "id": 1001,
    "stage": "review_extract",
    "model": "gpt-4o-mini",
    "prompt_tokens": 1200,
    "completion_tokens": 320,
    "total_tokens": 1520,
    "latency_ms": 1600,
    "error": "",
    "input": {
      "review_run_id": 42,
      "paper_id": 12
    },
    "output": {
      "evidence_id": 501,
      "confidence": 0.87
    },
    "created_at": "2026-05-15T10:00:10"
  }
]
```

---

# Phase 3 Summary

After Phase 3, the project should support:

```text
review generation
→ review run history
→ inspectable evidence
→ inspectable sections
→ verifier warnings
→ LLM traces
→ token/cost summary
→ delete/reopen old review runs
```

This makes the literature-review feature much easier to debug, trust, improve, and demonstrate.
