# Phase 6 Guide — STORM-lite Gap Detection and One-round Evidence Expansion

This guide is for an AI coding agent/Cursor to upgrade the `research_rag` project after Phase 1–5.

Previous phases should already provide:

```text
Phase 1: saved papers → EvidenceCards → evidence-grounded review
Phase 2: EvidenceCards → section plan → section-wise writing → paragraph-level verification
Phase 3: review history → trace viewer → token/cost tracking
Phase 4: prepare plan → user edits/approves plan → generate from approved plan
Phase 5: budget controls → evidence cache → selective extraction → cost optimization
```

Phase 6 adds a controlled **STORM-lite** workflow:

```text
draft review plan
→ detect missing coverage
→ generate targeted expansion queries
→ retrieve candidate papers
→ user approves extra papers
→ extract evidence for approved papers
→ refresh plan
→ generate final review
```

This is **not** a full autonomous research agent. It is a **one-round, user-approved, budget-limited expansion step**.

---

## 1. Phase 6 Goal

The current review pipeline uses only papers the user has already saved. That is safe and cheap, but the final literature review can be weak if the saved set is incomplete.

Phase 6 helps the system answer:

```text
- Are important methods, baselines, datasets, or metrics missing?
- Is any section weakly supported?
- Are recent works missing?
- Should the system search for a few extra papers before writing?
```

The key rule:

> The system may suggest extra papers, but the user must approve them before they affect the review.

---

## 2. Scope

### Must implement

```text
1. Add gap detection for a ReviewRun.
2. Add ReviewGap table.
3. Add ReviewExpansionQuery table.
4. Add ReviewExpansionCandidate table.
5. Generate up to a few targeted search queries using GPT-4o-mini.
6. Run one targeted expansion search using existing search services.
7. Save candidate papers.
8. Let user approve/reject candidates.
9. Add approved candidates to ReadingListItem and/or ReviewEvidence.
10. Refresh the review plan after approved expansion.
11. Add tests for gap detection, expansion search, approval, and plan refresh.
```

### Must not implement

```text
- multi-round autonomous search
- automatic candidate approval
- citation graph expansion
- snowballing from references
- scheduled/background jobs
- full systematic review screening
```

---

## 3. New Settings

### File

```text
src/research_rag/settings.py
```

Add:

```python
review_enable_gap_detection: bool = True
review_default_max_gaps: int = 5
review_hard_max_gaps: int = 8

review_default_max_expansion_queries: int = 3
review_hard_max_expansion_queries: int = 5

review_default_max_candidates_per_query: int = 5
review_hard_max_candidates_per_query: int = 10

review_default_max_approved_extra_papers: int = 5
review_hard_max_approved_extra_papers: int = 10

review_max_refinement_rounds: int = 1
review_expansion_min_gap_severity: float = 0.45
review_expansion_default_search_mode: str = "llm_text"
review_expansion_auto_save_approved_papers: bool = True
```

Update `.env.example` with the same keys.

---

## 4. Add Database Models

### File

```text
src/research_rag/models.py
```

Add these models near the other review models.

```python
class ReviewGap(Base):
    __tablename__ = "review_gaps"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    gap_type: Mapped[str] = mapped_column(String(64), default="coverage", index=True)
    section_title: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    rationale: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[float] = mapped_column(Float, default=0.0)

    suggested_queries_json: Mapped[str] = mapped_column(Text, default="[]")
    related_evidence_ids_json: Mapped[str] = mapped_column(Text, default="[]")

    status: Mapped[str] = mapped_column(String(32), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ReviewExpansionQuery(Base):
    __tablename__ = "review_expansion_queries"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)
    gap_id: Mapped[int | None] = mapped_column(ForeignKey("review_gaps.id"), nullable=True, index=True)

    query_text: Mapped[str] = mapped_column(Text, default="")
    rationale: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[int] = mapped_column(Integer, default=1, index=True)
    provider: Mapped[str] = mapped_column(String(64), default="multi")
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)

    candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    selected_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ReviewExpansionCandidate(Base):
    __tablename__ = "review_expansion_candidates"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    expansion_query_id: Mapped[int] = mapped_column(ForeignKey("review_expansion_queries.id"), index=True)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    provider: Mapped[str] = mapped_column(String(64), default="")
    provider_id: Mapped[str] = mapped_column(String(255), default="", index=True)

    title: Mapped[str] = mapped_column(Text, default="")
    abstract: Mapped[str] = mapped_column(Text, default="")
    authors: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[str] = mapped_column(String(32), default="")
    venue: Mapped[str] = mapped_column(String(255), default="")
    url: Mapped[str] = mapped_column(Text, default="")

    relevance_score: Mapped[float] = mapped_column(Float, default=0.0)
    rationale: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="suggested", index=True)

    reading_list_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("reading_list_items.id"), nullable=True, index=True
    )
    review_evidence_id: Mapped[int | None] = mapped_column(
        ForeignKey("review_evidence.id"), nullable=True, index=True
    )

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
```

Recommended statuses:

```text
ReviewGap: open, query_generated, resolved, ignored
ReviewExpansionQuery: pending, searched, failed
ReviewExpansionCandidate: suggested, approved, rejected, added_to_review
```

---

## 5. Update Cleanup Logic

### File

```text
src/research_rag/api.py
```

Import:

```python
ReviewGap,
ReviewExpansionQuery,
ReviewExpansionCandidate,
```

Update `_delete_review_run_children` so the order is:

```text
ReviewExpansionCandidate
→ ReviewExpansionQuery
→ ReviewGap
→ LLMTrace(review_run_id)
→ ReviewSectionDraft
→ ReviewEvidence
→ ReviewRun
```

Example:

```python
def _delete_review_run_children(db: Session, review_run_ids: list[int]) -> None:
    if not review_run_ids:
        return

    db.query(ReviewExpansionCandidate).filter(
        ReviewExpansionCandidate.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)

    db.query(ReviewExpansionQuery).filter(
        ReviewExpansionQuery.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)

    db.query(ReviewGap).filter(
        ReviewGap.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)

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

Also update `/admin/cleanup` using the same order with SQL deletes before deleting `review_runs`.

---

## 6. Add Schemas

### File

```text
src/research_rag/schemas.py
```

Add response schemas:

```python
class ReviewGapResponse(BaseModel):
    id: int
    gap_type: str
    section_title: str = ""
    description: str
    rationale: str = ""
    severity: float = 0.0
    suggested_queries: list[str] = []
    related_evidence_ids: list[int] = []
    status: str = "open"


class ReviewExpansionQueryResponse(BaseModel):
    id: int
    gap_id: int | None = None
    query_text: str
    rationale: str = ""
    priority: int = 1
    provider: str = "multi"
    status: str = "pending"
    candidate_count: int = 0
    selected_count: int = 0


class ReviewExpansionCandidateResponse(BaseModel):
    id: int
    expansion_query_id: int
    provider: str = ""
    provider_id: str = ""
    title: str
    abstract: str = ""
    authors: str = ""
    year: str = ""
    venue: str = ""
    url: str = ""
    relevance_score: float = 0.0
    rationale: str = ""
    status: str = "suggested"
    reading_list_item_id: int | None = None
    review_evidence_id: int | None = None
```

Add request/response schemas:

```python
class ReviewGapDetectionRequest(BaseModel):
    max_gaps: int = 5
    min_severity: float | None = None


class ReviewGapDetectionResponse(BaseModel):
    review_run_id: int
    gaps: list[ReviewGapResponse] = []
    warnings: list[str] = []


class ReviewExpansionSearchRequest(BaseModel):
    max_queries: int = 3
    max_candidates_per_query: int = 5
    min_gap_severity: float | None = None


class ReviewExpansionSearchResponse(BaseModel):
    review_run_id: int
    queries: list[ReviewExpansionQueryResponse] = []
    candidates: list[ReviewExpansionCandidateResponse] = []
    warnings: list[str] = []


class ReviewExpansionApprovalRequest(BaseModel):
    candidate_ids: list[int]
    max_approved_extra_papers: int | None = None
    add_to_reading_list: bool = True
    extract_evidence: bool = True


class ReviewExpansionApprovalResponse(BaseModel):
    review_run_id: int
    approved_count: int
    added_to_reading_list_count: int
    evidence_created_count: int
    candidates: list[ReviewExpansionCandidateResponse] = []
    warnings: list[str] = []


class ReviewPlanRefreshAfterExpansionRequest(BaseModel):
    max_sections: int = 5
    replace_existing_plan: bool = True


class ReviewPlanRefreshAfterExpansionResponse(BaseModel):
    review_run_id: int
    plan: dict = {}
    gaps: list[ReviewGapResponse] = []
    evidence_count: int
    warnings: list[str] = []
```

Use `Field(default_factory=list/dict)` if the project’s Pydantic style requires it.

---

## 7. Add Gap Detection Service

### New file

```text
src/research_rag/services/review_gap_detection.py
```

Purpose:

```text
Use GPT-4o-mini to inspect the current plan and EvidenceCards.
Save gaps as ReviewGap rows.
```

Implementation skeleton:

```python
from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ReviewEvidence, ReviewGap, ReviewRun
from ..settings import settings
from .review_utils import safe_json_dumps, safe_json_loads
from .search_tracing import log_llm_trace


def detect_review_gaps(
    db: Session,
    *,
    review_run: ReviewRun,
    max_gaps: int = 5,
    min_severity: float | None = None,
) -> tuple[list[ReviewGap], list[str]]:
    min_severity = min_severity if min_severity is not None else settings.review_expansion_min_gap_severity
    max_gaps = max(1, min(max_gaps, settings.review_hard_max_gaps))

    evidence_items = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .order_by(ReviewEvidence.id.asc())
        .all()
    )

    plan = safe_json_loads(review_run.plan_json, {})

    evidence_cards = []
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        evidence_cards.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "year": ev.year,
                "confidence": ev.confidence,
                "method": data.get("method", ""),
                "data_or_benchmark": data.get("data_or_benchmark", ""),
                "main_findings": data.get("main_findings", []),
                "limitations": data.get("limitations", []),
                "key_terms": data.get("key_terms", []),
            }
        )

    system_prompt = (
        "You identify missing coverage in an academic literature review plan. "
        "Use only the provided plan and evidence cards. Return one valid JSON object only."
    )

    user_text = (
        f"Identify at most {max_gaps} important gaps with severity >= {min_severity}.\n"
        "Gap types include: missing_baseline, missing_dataset, missing_method_family, "
        "weak_section_evidence, missing_recent_work, missing_evaluation_metric.\n\n"
        "Return JSON schema:\n"
        "{\n"
        '  "gaps": [\n'
        '    {"gap_type": "string", "section_title": "string", "description": "string", '
        '"rationale": "string", "severity": 0.0, "suggested_queries": ["string"], '
        '"related_evidence_ids": [1,2]}\n'
        "  ],\n"
        '  "warnings": ["string"]\n'
        "}\n\n"
        f"Plan:\n{safe_json_dumps(plan)}\n\n"
        f"Evidence cards:\n{safe_json_dumps(evidence_cards)}"
    )

    output, usage = chat_json(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.openai_review_model,
        temperature=0.1,
    )

    raw_gaps = output.get("gaps") if isinstance(output.get("gaps"), list) else []
    warnings = output.get("warnings") if isinstance(output.get("warnings"), list) else []

    db.query(ReviewGap).filter(ReviewGap.review_run_id == review_run.id).delete(synchronize_session=False)

    rows = []
    for raw in raw_gaps[:max_gaps]:
        severity = float(raw.get("severity", 0.0) or 0.0)
        if severity < min_severity:
            continue

        gap = ReviewGap(
            review_run_id=review_run.id,
            user_id=review_run.user_id,
            topic_id=review_run.topic_id,
            gap_type=str(raw.get("gap_type") or "coverage"),
            section_title=str(raw.get("section_title") or ""),
            description=str(raw.get("description") or ""),
            rationale=str(raw.get("rationale") or ""),
            severity=severity,
            suggested_queries_json=safe_json_dumps(raw.get("suggested_queries", [])),
            related_evidence_ids_json=safe_json_dumps(raw.get("related_evidence_ids", [])),
            status="open",
        )
        db.add(gap)
        db.flush()
        rows.append(gap)

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        review_run_id=review_run.id,
        stage="review_gap_detect",
        model=usage.get("model", settings.openai_review_model),
        input_data={"review_run_id": review_run.id, "evidence_count": len(evidence_cards)},
        output_data={"gap_count": len(rows), "warnings": warnings},
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    db.commit()
    return rows, warnings
```

---

## 8. Add Expansion Query Service

### New file

```text
src/research_rag/services/review_expansion.py
```

Purpose:

```text
Convert ReviewGap rows into targeted search queries.
```

Key function:

```python
def generate_expansion_queries(
    db: Session,
    *,
    review_run: ReviewRun,
    max_queries: int = 3,
    min_gap_severity: float | None = None,
) -> list[ReviewExpansionQuery]:
    # 1. Load open ReviewGap rows above min severity.
    # 2. Ask GPT-4o-mini for concise academic search queries.
    # 3. Save ReviewExpansionQuery rows.
    # 4. Log LLMTrace stage="review_expansion_query".
```

Prompt rules:

```text
- Generate at most max_queries.
- Each query must link to a gap_id.
- Queries must be suitable for Semantic Scholar/arXiv.
- Avoid duplicate and overly broad queries.
- Return JSON only.
```

Expected JSON:

```json
{
  "queries": [
    {
      "gap_id": 1,
      "query_text": "classical literature review automation baselines",
      "rationale": "Find baseline systems for comparison.",
      "priority": 1
    }
  ]
}
```

---

## 9. Add Expansion Search and Candidate Approval Service

### New file

```text
src/research_rag/services/review_expansion_search.py
```

Purpose:

```text
Run expansion queries through existing paper search services.
Save candidate papers.
Let user approve selected candidates.
```

Add these functions:

```python
def run_existing_paper_search(db: Session, *, user_id: int, topic_id: int, query: str, limit: int) -> list[dict]:
    """Wire this to the existing live retrieval / Semantic Scholar / arXiv service.

    Do not call the HTTP /search endpoint internally.

    Return normalized dicts:
    {
        "provider": "semantic_scholar",
        "provider_id": "...",
        "title": "...",
        "abstract": "...",
        "authors": "...",
        "year": "2025",
        "venue": "...",
        "url": "...",
        "relevance_score": 0.82,
    }
    """
    raise NotImplementedError("Wire this to the existing search service.")
```

```python
def search_expansion_candidates(
    db: Session,
    *,
    review_run: ReviewRun,
    queries: list[ReviewExpansionQuery],
    max_candidates_per_query: int = 5,
) -> list[ReviewExpansionCandidate]:
    # For each expansion query:
    # - run existing paper search
    # - deduplicate by provider/provider_id or title
    # - save ReviewExpansionCandidate rows with status="suggested"
    # - update query.status="searched" and query.candidate_count
```

```python
def approve_expansion_candidates(
    db: Session,
    *,
    review_run: ReviewRun,
    candidate_ids: list[int],
    max_approved_extra_papers: int = 5,
    add_to_reading_list: bool = True,
    extract_evidence: bool = True,
) -> tuple[list[ReviewExpansionCandidate], list[str]]:
    # For each approved candidate:
    # - upsert Paper
    # - optionally create/get ReadingListItem
    # - optionally extract ReviewEvidence using short extraction
    # - set candidate.status="added_to_review" when evidence is created
```

Approved expansion evidence should use:

```text
extraction_tier = "short"
enable_cache = true
force_refresh_evidence = false
```

---

## 10. Add Plan Refresh After Expansion

### File

```text
src/research_rag/services/review_plan_workflow.py
```

Add:

```python
def refresh_plan_after_expansion(
    db: Session,
    *,
    review_run: ReviewRun,
    max_sections: int = 5,
    replace_existing_plan: bool = True,
) -> dict:
    evidence_items = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .order_by(ReviewEvidence.id.asc())
        .all()
    )

    plan = build_review_plan(
        db,
        review_run=review_run,
        topic=review_run.topic,
        evidence_items=evidence_items,
        max_sections=max_sections,
    )

    if replace_existing_plan:
        review_run.plan_json = safe_json_dumps(plan)
        review_run.approved_plan_json = "{}"
        review_run.plan_status = "needs_user_review"
        review_run.status = "planned"
        review_run.section_count = len(plan.get("sections", []))
        db.add(review_run)
        db.commit()

    return plan
```

---

## 11. Add API Endpoints

### File

```text
src/research_rag/api.py
```

Add four endpoints:

```text
POST /review-runs/{review_run_id}/detect-gaps
POST /review-runs/{review_run_id}/expansion-search
POST /review-runs/{review_run_id}/expansion-approve
POST /review-runs/{review_run_id}/refresh-plan
```

All endpoints must check:

```python
run = db.query(ReviewRun).filter(
    ReviewRun.id == review_run_id,
    ReviewRun.user_id == current_user.id,
).first()
if not run:
    raise HTTPException(status_code=404, detail="Review run not found")
```

Hard cap validation:

```python
if payload.max_queries > settings.review_hard_max_expansion_queries:
    raise HTTPException(status_code=400, detail="max_queries exceeds hard cap")

if payload.max_candidates_per_query > settings.review_hard_max_candidates_per_query:
    raise HTTPException(status_code=400, detail="max_candidates_per_query exceeds hard cap")
```

---

## 12. Frontend UI

### File

```text
web/src/App.jsx
```

Add a simple **STORM-lite Expansion** panel below the review-plan approval UI.

State:

```javascript
const [reviewGaps, setReviewGaps] = useState([]);
const [expansionQueries, setExpansionQueries] = useState([]);
const [expansionCandidates, setExpansionCandidates] = useState([]);
const [selectedExpansionCandidateIds, setSelectedExpansionCandidateIds] = useState([]);
```

Buttons:

```text
Detect Gaps
Search Missing Evidence
Approve Selected Papers
Refresh Plan
```

Minimal functions:

```javascript
async function detectReviewGaps() {
  const data = await apiPost(`/review-runs/${preparedReviewPlan.review_run_id}/detect-gaps`, {
    max_gaps: 5,
  });
  setReviewGaps(data.gaps || []);
}

async function searchExpansionEvidence() {
  const data = await apiPost(`/review-runs/${preparedReviewPlan.review_run_id}/expansion-search`, {
    max_queries: 3,
    max_candidates_per_query: 5,
  });
  setExpansionQueries(data.queries || []);
  setExpansionCandidates(data.candidates || []);
}

async function approveSelectedExpansionCandidates() {
  await apiPost(`/review-runs/${preparedReviewPlan.review_run_id}/expansion-approve`, {
    candidate_ids: selectedExpansionCandidateIds,
    max_approved_extra_papers: 5,
    add_to_reading_list: true,
    extract_evidence: true,
  });
  setSelectedExpansionCandidateIds([]);
}

async function refreshPlanAfterExpansion() {
  const data = await apiPost(`/review-runs/${preparedReviewPlan.review_run_id}/refresh-plan`, {
    max_sections: 5,
    replace_existing_plan: true,
  });
  setEditableReviewPlan(data.plan || {});
}
```

Candidate list should use checkboxes. Do not auto-approve candidates.

---

## 13. Tests

### New file

```text
tests/test_review_storm_lite_expansion.py
```

Use monkeypatch to avoid real OpenAI and real external search.

Patch:

```text
research_rag.services.review_gap_detection.chat_json
research_rag.services.review_expansion.chat_json
research_rag.services.review_expansion_search.run_existing_paper_search
research_rag.services.review_extraction.chat_json
```

Required tests:

```text
1. test_detect_review_gaps_creates_gap_rows
2. test_expansion_search_creates_queries_and_candidates
3. test_approve_expansion_candidates_adds_reading_list_and_evidence
4. test_refresh_plan_after_expansion_updates_plan
5. test_other_user_cannot_use_expansion_endpoints
6. test_expansion_limits_are_enforced
7. test_delete_topic_removes_gap_and_expansion_rows
```

Example:

```python
def test_detect_review_gaps_creates_gap_rows(client, db_session, monkeypatch):
    response = client.post(f"/review-runs/{run.id}/detect-gaps", json={"max_gaps": 3})
    assert response.status_code == 200
    assert len(response.json()["gaps"]) >= 1
    assert db_session.query(ReviewGap).filter(ReviewGap.review_run_id == run.id).count() >= 1
```

---

## 14. Prompt Rules

Gap detection:

```text
- Use only the current plan and EvidenceCards.
- Do not invent missing topics without rationale.
- Include severity.
- Return JSON only.
```

Expansion query generation:

```text
- Generate concise academic search queries.
- Link each query to a gap_id.
- Avoid broad generic queries.
- Return JSON only.
```

Expansion search:

```text
- Do not auto-approve candidates.
- Deduplicate by provider_id or title.
- Save candidates as suggested only.
```

Candidate approval:

```text
- User must explicitly approve candidates.
- Approved candidates may be added to reading list.
- Approved candidates should use short extraction by default.
```

---

## 15. Cost and Safety Controls

Required controls:

```text
1. max_refinement_rounds = 1
2. max_expansion_queries default = 3
3. max_candidates_per_query default = 5
4. max_approved_extra_papers default = 5
5. no automatic second expansion round
6. no candidate affects final review unless user approves
7. expansion evidence uses short extraction by default
8. hard caps must return 400 or clamp safely
```

Recommended behavior:

```text
- 404 if another user tries to access the run
- 400 if max_queries exceeds hard cap
- 400 if max_candidates_per_query exceeds hard cap
- 400 if max_approved_extra_papers exceeds hard cap
```

---

## 16. Acceptance Criteria

Phase 6 is complete when:

```text
[ ] ReviewGap model/table exists.
[ ] ReviewExpansionQuery model/table exists.
[ ] ReviewExpansionCandidate model/table exists.
[ ] Gap detection endpoint works.
[ ] Expansion search endpoint works.
[ ] Candidate approval endpoint works.
[ ] Plan refresh endpoint works.
[ ] Gap detection logs LLMTrace stage review_gap_detect.
[ ] Expansion query generation logs LLMTrace stage review_expansion_query.
[ ] Candidates are not automatically approved.
[ ] Approved candidates can be added to reading list.
[ ] Approved candidates can create ReviewEvidence.
[ ] Plan can be refreshed after expansion.
[ ] Expansion limits are enforced.
[ ] Other users cannot access expansion endpoints.
[ ] Cleanup/delete removes gap and expansion rows.
[ ] Tests pass without real OpenAI or real external search calls.
```

Run:

```bash
pip install -r requirements.txt
pytest -q tests/test_review_storm_lite_expansion.py \
          tests/test_review_plan_approval.py \
          tests/test_review_cost_optimization.py \
          tests/test_literature_review_v2_sections.py \
          tests/test_review_history_and_traces.py
```

---

## 17. Suggested API Flow

### 1. Detect gaps

```http
POST /review-runs/42/detect-gaps
```

```json
{
  "max_gaps": 5,
  "min_severity": 0.45
}
```

### 2. Search expansion candidates

```http
POST /review-runs/42/expansion-search
```

```json
{
  "max_queries": 3,
  "max_candidates_per_query": 5,
  "min_gap_severity": 0.45
}
```

### 3. Approve candidates

```http
POST /review-runs/42/expansion-approve
```

```json
{
  "candidate_ids": [100, 101],
  "max_approved_extra_papers": 5,
  "add_to_reading_list": true,
  "extract_evidence": true
}
```

### 4. Refresh plan

```http
POST /review-runs/42/refresh-plan
```

```json
{
  "max_sections": 5,
  "replace_existing_plan": true
}
```

---

# Phase 6 Summary

After Phase 6, the project should support:

```text
draft review plan
→ gap detection
→ targeted expansion queries
→ suggested extra papers
→ user-approved extra evidence
→ refreshed plan
→ final generation
```

This is a controlled STORM-lite workflow: one round only, user-approved, budget-limited, and traceable.
