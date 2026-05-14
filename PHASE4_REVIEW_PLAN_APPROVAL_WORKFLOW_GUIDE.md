# Phase 4 Guide — Human-in-the-loop Review Plan Approval Workflow

This guide is for an AI coding agent/Cursor to upgrade the current `research_rag` project after Phase 1, Phase 2, and Phase 3.

Previous phases should already provide:

```text
Phase 1:
saved papers → EvidenceCards → evidence-grounded review

Phase 2:
EvidenceCards → section plan → section-wise writing → verification

Phase 3:
review history → trace viewer → cost tracking → inspectable evidence/sections
```

Phase 4 adds a **human-in-the-loop approval workflow** before final generation.

The goal is to let the user inspect and adjust the review plan before GPT-4o-mini writes the final literature review.

---

## 1. Phase 4 Goal

Current v2 flow is mostly automatic:

```text
POST /literature-review-v2
→ extract evidence
→ build plan
→ write sections
→ verify
→ save review
```

Phase 4 target flow:

```text
Step 1: Prepare review plan
saved papers
→ extract/reuse EvidenceCards
→ build section plan
→ return plan to user

Step 2: User reviews/edits plan
user can edit:
- section titles
- section purposes
- guiding questions
- evidence IDs per section
- must_not_claim rules
- max section count
- generation notes

Step 3: User approves plan
approved plan is saved to ReviewRun

Step 4: Generate final review from approved plan
approved plan
→ section-wise writing
→ paragraph-level verification
→ final review
```

This makes the literature-review feature safer for academic writing because the user controls the structure before the model writes.

---

## 2. Phase 4 Scope

### Must implement

```text
1. Add plan-only review preparation endpoint.
2. Add approve/update review plan endpoint.
3. Add generate-from-approved-plan endpoint.
4. Store draft plan and approved plan separately.
5. Allow user to edit section plan before generation.
6. Validate that approved evidence_ids exist in the review run.
7. Prevent generation unless a valid plan exists.
8. Keep old one-shot /literature-review-v2 working.
9. Add frontend Plan Approval UI.
10. Add tests for plan creation, approval, validation, generation, and permissions.
```

### Must not implement yet

```text
- STORM-lite gap retrieval
- automatic additional paper search
- multi-round refinement
- collaborative editing
- Word/PDF export
- premium GPT-4o final polish
- human scoring/feedback dataset
```

---

## 3. Target User Flow

```text
Review tab
→ Click "Prepare Evidence-first Review Plan"
→ System extracts/reuses EvidenceCards and generates a plan
→ User sees:
   - sections
   - questions
   - evidence cards assigned to each section
   - warnings
   - must_not_claim rules
→ User edits plan
→ User clicks "Approve Plan"
→ User clicks "Generate Review"
→ System writes/verify sections from approved plan
→ Final review appears
```

---

## 4. Target Backend Flow

```mermaid
flowchart TD
    A[POST /review-plan] --> B[Load topic + saved papers]
    B --> C[Create ReviewRun status=planned]
    C --> D[Extract/reuse EvidenceCards]
    D --> E[Build section plan]
    E --> F[Return ReviewRun + Plan + Evidence Summary]

    F --> G[User edits plan in UI]
    G --> H[PATCH /review-runs/{id}/plan]
    H --> I[Validate plan evidence IDs]
    I --> J[Save approved_plan_json and status=plan_approved]

    J --> K[POST /review-runs/{id}/generate]
    K --> L[Synthesize sections]
    L --> M[Verify sections]
    M --> N[Assemble final review]
    N --> O[Save status=completed]
```

---

## 5. Files to Modify or Add

### Modify

```text
src/research_rag/models.py
src/research_rag/schemas.py
src/research_rag/api.py
src/research_rag/services/literature_review_v2.py
src/research_rag/services/review_planning.py
src/research_rag/services/review_serialization.py
web/src/App.jsx
```

### Add

```text
src/research_rag/services/review_plan_workflow.py
tests/test_review_plan_approval.py
```

---

# Task A — Update ReviewRun Model for Plan Approval

## File

```text
src/research_rag/models.py
```

Add these fields to `ReviewRun`:

```python
plan_status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
approved_plan_json: Mapped[str] = mapped_column(Text, default="{}")
approval_notes: Mapped[str] = mapped_column(Text, default="")
approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
generated_from_approved_plan: Mapped[bool] = mapped_column(default=False)
```

Recommended `plan_status` values:

```text
draft
needs_user_review
approved
generation_started
completed
rejected
```

Recommended `ReviewRun.status` values after Phase 4:

```text
planned          # evidence + draft plan exists, not generated yet
plan_approved    # user approved/edited plan
running          # generation is running
completed        # final review generated
failed           # generation failed
empty            # no saved papers
```

Notes:

```text
- Keep existing plan_json as the model-generated draft plan.
- Store user-approved or edited plan in approved_plan_json.
- If user does not edit anything, approved_plan_json can equal plan_json.
```

---

# Task B — Add Startup Fixer for New ReviewRun Columns

## File

```text
src/research_rag/api.py
```

If the project uses SQLite with startup fixers, extend `_fix_review_tables()`.

Add:

```python
def _fix_review_tables() -> None:
    engine = get_engine()
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    if "review_runs" not in tables:
        return

    columns = {column["name"] for column in inspector.get_columns("review_runs")}

    with engine.begin() as conn:
        if "section_count" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN section_count INTEGER DEFAULT 0"))
        if "plan_json" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN plan_json TEXT DEFAULT '{}'"))

        # Phase 4 columns.
        if "plan_status" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN plan_status VARCHAR(32) DEFAULT 'draft'"))
        if "approved_plan_json" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN approved_plan_json TEXT DEFAULT '{}'"))
        if "approval_notes" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN approval_notes TEXT DEFAULT ''"))
        if "approved_at" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN approved_at DATETIME"))
        if "generated_from_approved_plan" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN generated_from_approved_plan BOOLEAN DEFAULT 0"))
```

Make sure it is called during startup:

```python
Base.metadata.create_all(bind=get_engine())

try:
    _fix_review_tables()
except Exception as exc:
    print(f"Warning: review table schema fixer failed: {exc}")
```

If the project uses Alembic, create a migration instead.

---

# Task C — Add Schemas for Plan Workflow

## File

```text
src/research_rag/schemas.py
```

Add these schemas near existing review schemas.

## Section plan schema

```python
class ReviewPlanSection(BaseModel):
    title: str
    purpose: str = ""
    questions: list[str] = []
    evidence_ids: list[int] = []
```

Use `Field(default_factory=list)` if needed.

## Request: prepare plan

```python
class ReviewPlanPrepareRequest(BaseModel):
    topic_id: int
    mode: str = "evidence_first"
    max_papers: int | None = None
    max_sections: int = 5
    retrieval: ReviewRetrievalConfig = ReviewRetrievalConfig()
```

## Response: prepare plan

```python
class ReviewPlanPrepareResponse(BaseModel):
    review_run_id: int
    topic_id: int
    topic_title: str
    status: str
    plan_status: str
    paper_count: int
    evidence_count: int
    plan: dict = {}
    warnings: list[str] = []
    evidence: list[ReviewEvidenceResponse] = []
    metrics: dict = {}
    cached_evidence_count: int = 0
```

## Request: approve/update plan

```python
class ReviewPlanApprovalRequest(BaseModel):
    plan: dict
    approval_notes: str = ""
```

The `plan` should contain:

```json
{
  "sections": [
    {
      "title": "Background and Motivation",
      "purpose": "Introduce the topic.",
      "questions": ["What problem does this literature address?"],
      "evidence_ids": [1, 2, 3]
    }
  ],
  "warnings": [],
  "must_not_claim": []
}
```

## Response: approve/update plan

```python
class ReviewPlanApprovalResponse(BaseModel):
    review_run_id: int
    status: str
    plan_status: str
    approved_plan: dict = {}
    warnings: list[str] = []
```

## Request: generate from approved plan

```python
class ReviewGenerateFromPlanRequest(BaseModel):
    save_to_topic: bool = True
    force: bool = False
```

`force=true` allows regeneration even if the run is already completed. Default should be `False`.

---

# Task D — Add Plan Validation Helpers

## New file

```text
src/research_rag/services/review_plan_workflow.py
```

Add validation helper.

```python
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..models import ResearchTopic, ReviewEvidence, ReviewRun
from .review_utils import safe_json_dumps, safe_json_loads


def validate_review_plan(plan: dict, valid_evidence_ids: set[int], max_sections: int = 6) -> tuple[dict, list[str]]:
    warnings: list[str] = []

    if not isinstance(plan, dict):
        raise ValueError("Plan must be a JSON object.")

    sections = plan.get("sections")
    if not isinstance(sections, list) or not sections:
        raise ValueError("Plan must contain at least one section.")

    if len(sections) > max_sections:
        warnings.append(f"Plan has more than {max_sections} sections. Extra sections were removed.")
        sections = sections[:max_sections]

    normalized_sections = []

    for idx, section in enumerate(sections, start=1):
        if not isinstance(section, dict):
            warnings.append(f"Section {idx} was ignored because it is not an object.")
            continue

        title = str(section.get("title") or "").strip()
        if not title:
            title = f"Section {idx}"
            warnings.append(f"Section {idx} had no title and was renamed.")

        purpose = str(section.get("purpose") or "").strip()

        questions = section.get("questions", [])
        if not isinstance(questions, list):
            questions = []
            warnings.append(f"Section {idx} questions were invalid and reset to empty list.")
        questions = [str(q).strip() for q in questions if str(q).strip()][:4]

        raw_evidence_ids = section.get("evidence_ids", [])
        if not isinstance(raw_evidence_ids, list):
            raw_evidence_ids = []

        evidence_ids: list[int] = []
        for eid in raw_evidence_ids:
            try:
                eid_int = int(eid)
            except Exception:
                continue
            if eid_int in valid_evidence_ids and eid_int not in evidence_ids:
                evidence_ids.append(eid_int)

        if not evidence_ids:
            # Assign all evidence IDs to avoid generation with no evidence.
            evidence_ids = sorted(valid_evidence_ids)
            warnings.append(f"Section '{title}' had no valid evidence_ids; all evidence was assigned.")

        normalized_sections.append(
            {
                "title": title,
                "purpose": purpose,
                "questions": questions,
                "evidence_ids": evidence_ids,
            }
        )

    if not normalized_sections:
        raise ValueError("No valid sections remain after validation.")

    must_not_claim = plan.get("must_not_claim", [])
    if not isinstance(must_not_claim, list):
        must_not_claim = []
        warnings.append("must_not_claim was invalid and reset to empty list.")
    must_not_claim = [str(item).strip() for item in must_not_claim if str(item).strip()]

    plan_warnings = plan.get("warnings", [])
    if not isinstance(plan_warnings, list):
        plan_warnings = []
    plan_warnings = [str(item).strip() for item in plan_warnings if str(item).strip()]

    normalized = {
        "sections": normalized_sections,
        "warnings": plan_warnings,
        "must_not_claim": must_not_claim,
    }

    return normalized, warnings


def approve_review_plan(
    db: Session,
    *,
    review_run: ReviewRun,
    plan: dict,
    approval_notes: str = "",
) -> tuple[ReviewRun, list[str]]:
    valid_ids = {
        ev.id
        for ev in db.query(ReviewEvidence).filter(ReviewEvidence.review_run_id == review_run.id).all()
    }

    normalized_plan, warnings = validate_review_plan(plan, valid_ids)

    review_run.approved_plan_json = safe_json_dumps(normalized_plan)
    review_run.approval_notes = approval_notes or ""
    review_run.plan_status = "approved"
    review_run.status = "plan_approved"
    review_run.approved_at = datetime.utcnow()

    db.add(review_run)
    db.commit()
    db.refresh(review_run)

    return review_run, warnings


def get_effective_plan(review_run: ReviewRun) -> dict:
    approved_plan = safe_json_loads(getattr(review_run, "approved_plan_json", None), {})
    if approved_plan.get("sections"):
        return approved_plan

    draft_plan = safe_json_loads(getattr(review_run, "plan_json", None), {})
    return draft_plan
```

---

# Task E — Split Review V2 Orchestrator Into Plan and Generate Steps

## File

```text
src/research_rag/services/literature_review_v2.py
```

You should keep the existing one-shot function working, but internally it can call the new two-step functions.

Add imports:

```python
from .review_plan_workflow import get_effective_plan
from .review_planning import build_review_plan
from .review_synthesis import synthesize_section
from .review_verification import verify_section
from .review_costing import aggregate_review_run_cost
```

---

## Add `prepare_evidence_first_review_plan`

This function creates a ReviewRun, extracts/reuses evidence, builds a draft plan, and stops before generation.

```python
def prepare_evidence_first_review_plan(
    db: Session,
    *,
    topic_id: int,
    user_id: int,
    mode: str = "evidence_first",
    max_papers: int | None = None,
    max_sections: int = 5,
    chunk_k_per_paper: int = 3,
    use_fulltext: bool = True,
    use_abstract_fallback: bool = True,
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
        .filter(ReadingListItem.user_id == user_id, ReadingListItem.topic_id == topic_id)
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
            "status": "empty",
            "plan_status": "empty",
            "paper_count": 0,
            "evidence_count": 0,
            "plan": {},
            "warnings": ["No saved papers for this topic."],
            "evidence": [],
            "metrics": {},
            "cached_evidence_count": 0,
        }

    review_run = ReviewRun(
        user_id=user_id,
        topic_id=topic_id,
        mode=mode,
        model=settings.openai_review_model,
        status="planned",
        plan_status="needs_user_review",
        paper_count=len(items),
        request_json=safe_json_dumps(
            {
                "topic_id": topic_id,
                "mode": mode,
                "max_papers": max_papers,
                "max_sections": max_sections,
                "chunk_k_per_paper": chunk_k_per_paper,
                "use_fulltext": use_fulltext,
                "use_abstract_fallback": use_abstract_fallback,
                "phase": "prepare_plan",
            }
        ),
        created_at=datetime.utcnow(),
    )
    db.add(review_run)
    db.flush()

    cached_evidence_count = 0
    warnings: list[str] = []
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
        evidence_items.append(evidence)
        warnings.extend(safe_json_loads(evidence.warnings_json, []))

    plan = build_review_plan(
        db,
        review_run=review_run,
        topic=topic,
        evidence_items=evidence_items,
        max_sections=max_sections,
    )

    evidence_summary = build_evidence_summary(evidence_items)

    review_run.evidence_count = len(evidence_items)
    review_run.evidence_summary_json = safe_json_dumps(evidence_summary)
    review_run.warnings_json = safe_json_dumps((plan.get("warnings") or []) + warnings)
    review_run.plan_json = safe_json_dumps(plan)
    review_run.section_count = len(plan.get("sections", []))
    review_run.finished_at = datetime.utcnow()
    review_run.latency_ms = int((review_run.finished_at - review_run.created_at).total_seconds() * 1000)

    db.flush()
    review_run.cost_json = safe_json_dumps(aggregate_review_run_cost(db, review_run_id=review_run.id))

    db.add(review_run)
    db.commit()
    db.refresh(review_run)

    return {
        "review_run_id": review_run.id,
        "topic_id": topic.id,
        "topic_title": topic.title,
        "status": review_run.status,
        "plan_status": review_run.plan_status,
        "paper_count": len(items),
        "evidence_count": len(evidence_items),
        "plan": plan,
        "warnings": safe_json_loads(review_run.warnings_json, []),
        "evidence": [serialize_review_evidence(ev) for ev in evidence_items],
        "metrics": safe_json_loads(review_run.metrics_json, {}),
        "cached_evidence_count": cached_evidence_count,
    }
```

If `serialize_review_evidence` is in `review_serialization.py`, import it.

---

## Add `generate_review_from_approved_plan`

This function resumes from an existing ReviewRun and generates final sections.

```python
def generate_review_from_approved_plan(
    db: Session,
    *,
    review_run_id: int,
    user_id: int,
    save_to_topic: bool = True,
    force: bool = False,
) -> dict:
    review_run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == user_id)
        .first()
    )
    if not review_run:
        raise ValueError("Review run not found")

    if review_run.status == "completed" and not force:
        raise ValueError("Review run is already completed. Use force=true to regenerate.")

    topic = review_run.topic
    if not topic:
        raise ValueError("Topic not found")

    evidence_items = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .order_by(ReviewEvidence.id.asc())
        .all()
    )
    if not evidence_items:
        raise ValueError("No evidence cards found for this review run.")

    plan = get_effective_plan(review_run)
    if not plan.get("sections"):
        raise ValueError("No approved or draft plan found for this review run.")

    # If generation is forced, remove old sections first.
    if force:
        db.query(ReviewSectionDraft).filter(
            ReviewSectionDraft.review_run_id == review_run.id
        ).delete(synchronize_session=False)

    existing_sections = (
        db.query(ReviewSectionDraft)
        .filter(ReviewSectionDraft.review_run_id == review_run.id)
        .count()
    )
    if existing_sections and not force:
        raise ValueError("Review run already has generated sections. Use force=true to regenerate.")

    review_run.status = "running"
    review_run.plan_status = "generation_started"
    db.add(review_run)
    db.flush()

    evidence_by_id = {ev.id: ev for ev in evidence_items}
    must_not_claim = plan.get("must_not_claim", [])

    section_drafts = []
    for idx, section in enumerate(plan.get("sections", []), start=1):
        draft = synthesize_section(
            db,
            review_run=review_run,
            section=section,
            evidence_by_id=evidence_by_id,
            must_not_claim=must_not_claim,
            section_order=idx,
        )
        verify_section(
            db,
            review_run=review_run,
            draft=draft,
            evidence_by_id=evidence_by_id,
        )
        section_drafts.append(draft)

    final_review = assemble_final_review(topic.title, section_drafts, plan)

    metrics = build_review_metrics(
        evidence_items=evidence_items,
        section_drafts=section_drafts,
        cached_evidence_count=0,
        final_review=final_review,
    )

    review_run.final_review = final_review
    review_run.status = "completed"
    review_run.plan_status = "completed"
    review_run.generated_from_approved_plan = bool(safe_json_loads(review_run.approved_plan_json, {}).get("sections"))
    review_run.section_count = len(section_drafts)
    review_run.metrics_json = safe_json_dumps(metrics)
    review_run.warnings_json = safe_json_dumps((plan.get("warnings") or []) + collect_section_warnings(section_drafts))
    review_run.finished_at = datetime.utcnow()
    review_run.latency_ms = int((review_run.finished_at - review_run.created_at).total_seconds() * 1000)

    if save_to_topic:
        topic.review = final_review
        db.add(topic)

    db.flush()
    review_run.cost_json = safe_json_dumps(aggregate_review_run_cost(db, review_run_id=review_run.id))

    db.add(review_run)
    db.commit()
    db.refresh(review_run)

    return {
        "review_run_id": review_run.id,
        "topic_id": topic.id,
        "topic_title": topic.title,
        "paper_count": review_run.paper_count,
        "evidence_count": review_run.evidence_count,
        "section_count": review_run.section_count,
        "mode": review_run.mode,
        "status": review_run.status,
        "review": final_review,
        "plan": plan,
        "metrics": safe_json_loads(review_run.metrics_json, {}),
        "warnings": safe_json_loads(review_run.warnings_json, []),
        "cached_evidence_count": 0,
        "sections": build_section_responses(section_drafts),
    }
```

---

## Update one-shot `build_evidence_first_review`

Keep old endpoint behavior by calling the two-step flow internally.

```python
def build_evidence_first_review(...):
    prepared = prepare_evidence_first_review_plan(...)
    review_run_id = prepared.get("review_run_id")

    if not review_run_id:
        return {
            "review_run_id": 0,
            "topic_id": topic_id,
            "topic_title": prepared.get("topic_title", ""),
            "paper_count": 0,
            "evidence_count": 0,
            "section_count": 0,
            "mode": mode,
            "status": prepared.get("status", "empty"),
            "review": "No saved papers yet. Save papers to the reading list before generating a literature review.",
            "plan": {},
            "metrics": {},
            "warnings": prepared.get("warnings", []),
            "cached_evidence_count": 0,
            "sections": [],
        }

    # Auto-approve the draft plan for backward compatibility.
    run = db.query(ReviewRun).filter(ReviewRun.id == review_run_id, ReviewRun.user_id == user_id).first()
    if run:
        run.approved_plan_json = run.plan_json
        run.plan_status = "approved"
        run.status = "plan_approved"
        run.approved_at = datetime.utcnow()
        db.add(run)
        db.commit()

    return generate_review_from_approved_plan(
        db,
        review_run_id=review_run_id,
        user_id=user_id,
        save_to_topic=save_to_topic,
        force=False,
    )
```

This preserves:

```text
POST /literature-review-v2
```

as a one-shot endpoint.

---

# Task F — Add API Endpoints

## File

```text
src/research_rag/api.py
```

## Add imports

Schemas:

```python
ReviewPlanPrepareRequest,
ReviewPlanPrepareResponse,
ReviewPlanApprovalRequest,
ReviewPlanApprovalResponse,
ReviewGenerateFromPlanRequest,
```

Services:

```python
from .services.literature_review_v2 import (
    prepare_evidence_first_review_plan,
    generate_review_from_approved_plan,
)
from .services.review_plan_workflow import approve_review_plan
```

---

## Endpoint 1: prepare plan

Add:

```python
@app.post("/review-plan", response_model=ReviewPlanPrepareResponse)
def prepare_review_plan(
    payload: ReviewPlanPrepareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewPlanPrepareResponse:
    if payload.mode != "evidence_first":
        raise HTTPException(status_code=400, detail="Only mode='evidence_first' is supported in Phase 4")

    if payload.max_sections < 1 or payload.max_sections > 6:
        raise HTTPException(status_code=400, detail="max_sections must be between 1 and 6")

    topic = (
        db.query(ResearchTopic)
        .filter(ResearchTopic.id == payload.topic_id, ResearchTopic.user_id == current_user.id)
        .first()
    )
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    try:
        result = prepare_evidence_first_review_plan(
            db,
            topic_id=payload.topic_id,
            user_id=current_user.id,
            mode=payload.mode,
            max_papers=payload.max_papers,
            max_sections=payload.max_sections,
            chunk_k_per_paper=payload.retrieval.chunk_k_per_paper,
            use_fulltext=payload.retrieval.use_fulltext,
            use_abstract_fallback=payload.retrieval.use_abstract_fallback,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Review plan preparation failed: {str(exc)[:500]}")

    return ReviewPlanPrepareResponse(**result)
```

---

## Endpoint 2: approve/update plan

Add:

```python
@app.patch("/review-runs/{review_run_id}/plan", response_model=ReviewPlanApprovalResponse)
def update_review_run_plan(
    review_run_id: int,
    payload: ReviewPlanApprovalRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewPlanApprovalResponse:
    run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    if run.status == "completed":
        raise HTTPException(status_code=400, detail="Cannot approve plan for a completed review run")

    try:
        run, warnings = approve_review_plan(
            db,
            review_run=run,
            plan=payload.plan,
            approval_notes=payload.approval_notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return ReviewPlanApprovalResponse(
        review_run_id=run.id,
        status=run.status,
        plan_status=run.plan_status,
        approved_plan=safe_json_loads(run.approved_plan_json, {}),
        warnings=warnings,
    )
```

---

## Endpoint 3: generate from approved plan

Add:

```python
@app.post("/review-runs/{review_run_id}/generate", response_model=LiteratureReviewV2Response)
def generate_review_from_plan(
    review_run_id: int,
    payload: ReviewGenerateFromPlanRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> LiteratureReviewV2Response:
    run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    approved_plan = safe_json_loads(run.approved_plan_json, {})
    draft_plan = safe_json_loads(run.plan_json, {})

    if not approved_plan.get("sections") and not draft_plan.get("sections"):
        raise HTTPException(status_code=400, detail="Review run has no valid plan")

    if run.plan_status not in {"approved", "completed"} and not approved_plan.get("sections"):
        raise HTTPException(status_code=400, detail="Please approve the review plan before generation")

    try:
        result = generate_review_from_approved_plan(
            db,
            review_run_id=review_run_id,
            user_id=current_user.id,
            save_to_topic=payload.save_to_topic,
            force=payload.force,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Review generation failed: {str(exc)[:500]}")

    return LiteratureReviewV2Response(**result)
```

---

# Task G — Update Serialization

## File

```text
src/research_rag/services/review_serialization.py
```

Update `serialize_review_run_summary` to include:

```python
"plan_status": getattr(run, "plan_status", ""),
"generated_from_approved_plan": bool(getattr(run, "generated_from_approved_plan", False)),
```

Update `serialize_review_run_detail` to include:

```python
"plan_status": getattr(run, "plan_status", ""),
"approved_plan": safe_json_loads(getattr(run, "approved_plan_json", None), {}),
"approval_notes": getattr(run, "approval_notes", "") or "",
"approved_at": getattr(run, "approved_at", None),
"generated_from_approved_plan": bool(getattr(run, "generated_from_approved_plan", False)),
```

Update schemas accordingly if these fields are returned in API responses.

---

# Task H — Frontend Plan Approval UI

## File

```text
web/src/App.jsx
```

Phase 4 frontend should add a simple but functional plan approval workflow.

## Add state

```javascript
const [preparedReviewPlan, setPreparedReviewPlan] = useState(null);
const [editableReviewPlan, setEditableReviewPlan] = useState(null);
const [isPreparingReviewPlan, setIsPreparingReviewPlan] = useState(false);
const [isApprovingReviewPlan, setIsApprovingReviewPlan] = useState(false);
const [isGeneratingApprovedReview, setIsGeneratingApprovedReview] = useState(false);
const [reviewPlanWarnings, setReviewPlanWarnings] = useState([]);
```

## Add prepare function

```javascript
async function prepareEvidenceFirstReviewPlan() {
  if (!selectedTopicId) return;

  setIsPreparingReviewPlan(true);
  try {
    const data = await apiPost("/review-plan", {
      topic_id: selectedTopicId,
      mode: "evidence_first",
      max_papers: null,
      max_sections: 5,
      retrieval: {
        chunk_k_per_paper: 3,
        use_fulltext: true,
        use_abstract_fallback: true,
      },
    });

    setPreparedReviewPlan(data);
    setEditableReviewPlan(data.plan || {});
    setReviewPlanWarnings(data.warnings || []);
  } catch (err) {
    console.error("Failed to prepare review plan", err);
  } finally {
    setIsPreparingReviewPlan(false);
  }
}
```

## Add approve function

```javascript
async function approveEvidenceFirstReviewPlan() {
  if (!preparedReviewPlan?.review_run_id || !editableReviewPlan) return;

  setIsApprovingReviewPlan(true);
  try {
    const data = await apiPatch(`/review-runs/${preparedReviewPlan.review_run_id}/plan`, {
      plan: editableReviewPlan,
      approval_notes: "",
    });

    setPreparedReviewPlan((prev) => ({
      ...prev,
      status: data.status,
      plan_status: data.plan_status,
      plan: data.approved_plan,
    }));
    setEditableReviewPlan(data.approved_plan);
    setReviewPlanWarnings(data.warnings || []);
  } catch (err) {
    console.error("Failed to approve review plan", err);
  } finally {
    setIsApprovingReviewPlan(false);
  }
}
```

## Add generate function

```javascript
async function generateApprovedReview() {
  if (!preparedReviewPlan?.review_run_id) return;

  setIsGeneratingApprovedReview(true);
  try {
    const data = await apiPost(`/review-runs/${preparedReviewPlan.review_run_id}/generate`, {
      save_to_topic: true,
      force: false,
    });

    // Reuse existing state used to show generated review.
    setCurrentReview(data.review || "");
    setLastReviewRunId(data.review_run_id);
    await loadReviewRuns(selectedTopicId);
  } catch (err) {
    console.error("Failed to generate approved review", err);
  } finally {
    setIsGeneratingApprovedReview(false);
  }
}
```

Adapt `apiPost`, `apiPatch`, and state names to the current app.

## Minimal plan editor

Display editable sections:

```jsx
{editableReviewPlan?.sections?.map((section, index) => (
  <div key={index} className="review-plan-section">
    <input
      value={section.title || ""}
      onChange={(e) => updatePlanSection(index, { title: e.target.value })}
      placeholder="Section title"
    />

    <textarea
      value={section.purpose || ""}
      onChange={(e) => updatePlanSection(index, { purpose: e.target.value })}
      placeholder="Section purpose"
    />

    <textarea
      value={(section.questions || []).join("\\n")}
      onChange={(e) =>
        updatePlanSection(index, {
          questions: e.target.value.split("\\n").map((x) => x.trim()).filter(Boolean),
        })
      }
      placeholder="One question per line"
    />

    <input
      value={(section.evidence_ids || []).join(", ")}
      onChange={(e) =>
        updatePlanSection(index, {
          evidence_ids: e.target.value
            .split(",")
            .map((x) => parseInt(x.trim(), 10))
            .filter((x) => !Number.isNaN(x)),
        })
      }
      placeholder="Evidence IDs, e.g., 1, 2, 3"
    />
  </div>
))}
```

Helper:

```javascript
function updatePlanSection(index, patch) {
  setEditableReviewPlan((prev) => {
    const sections = [...(prev.sections || [])];
    sections[index] = { ...sections[index], ...patch };
    return { ...prev, sections };
  });
}
```

## Add buttons

```jsx
<button onClick={prepareEvidenceFirstReviewPlan} disabled={isPreparingReviewPlan}>
  Prepare Evidence-first Review Plan
</button>

<button onClick={approveEvidenceFirstReviewPlan} disabled={!editableReviewPlan || isApprovingReviewPlan}>
  Approve Plan
</button>

<button onClick={generateApprovedReview} disabled={!preparedReviewPlan || isGeneratingApprovedReview}>
  Generate Review from Approved Plan
</button>
```

## Show evidence cards next to plan

Use `preparedReviewPlan.evidence`:

```jsx
<h4>Evidence Cards</h4>
{(preparedReviewPlan?.evidence || []).map((ev) => (
  <details key={ev.id}>
    <summary>Evidence #{ev.id}: {ev.title} ({ev.year})</summary>
    <pre>{JSON.stringify(ev.evidence, null, 2)}</pre>
  </details>
))}
```

This lets users choose evidence IDs for each section.

---

# Task I — Update Existing One-shot Endpoint

`POST /literature-review-v2` should still work exactly like before.

Expected behavior:

```text
/literature-review-v2
→ prepare plan
→ auto-approve plan
→ generate review
```

Do not break any existing frontend buttons or tests.

---

# Task J — Tests

## New file

```text
tests/test_review_plan_approval.py
```

Use monkeypatch to avoid real OpenAI/Qdrant calls.

Patch the same functions used in Phase 2 tests:

```python
research_rag.services.review_extraction.chat_json
research_rag.services.review_planning.chat_json
research_rag.services.review_synthesis.chat_text
research_rag.services.review_verification.chat_json
research_rag.services.review_retrieval.retrieve_paper_chunks_for_review
```

---

## Test 1 — prepare plan creates ReviewRun but no sections yet

```python
def test_prepare_review_plan_creates_run_and_evidence_but_no_sections(client, db_session, monkeypatch):
    # Arrange user, topic, paper, reading list item.
    response = client.post(
        "/review-plan",
        json={
            "topic_id": topic.id,
            "mode": "evidence_first",
            "max_sections": 2,
            "retrieval": {"chunk_k_per_paper": 1},
        },
    )

    assert response.status_code == 200
    data = response.json()

    assert data["review_run_id"] > 0
    assert data["status"] == "planned"
    assert data["plan_status"] == "needs_user_review"
    assert data["evidence_count"] == 1
    assert data["plan"]["sections"]

    assert db_session.query(ReviewRun).count() == 1
    assert db_session.query(ReviewEvidence).count() == 1
    assert db_session.query(ReviewSectionDraft).count() == 0
```

---

## Test 2 — approve plan stores approved_plan_json

```python
def test_approve_review_plan_stores_approved_plan(client, db_session, monkeypatch):
    # First call /review-plan.
    review_run_id = prepare_response.json()["review_run_id"]

    edited_plan = {
        "sections": [
            {
                "title": "Edited Background",
                "purpose": "Edited purpose.",
                "questions": ["Edited question?"],
                "evidence_ids": [1],
            }
        ],
        "warnings": [],
        "must_not_claim": ["Do not overclaim."],
    }

    response = client.patch(
        f"/review-runs/{review_run_id}/plan",
        json={"plan": edited_plan, "approval_notes": "Looks good."},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["plan_status"] == "approved"
    assert data["approved_plan"]["sections"][0]["title"] == "Edited Background"

    run = db_session.query(ReviewRun).filter(ReviewRun.id == review_run_id).first()
    assert run.status == "plan_approved"
    assert run.approved_plan_json
```

---

## Test 3 — generate from approved plan creates sections and final review

```python
def test_generate_from_approved_plan_creates_final_review(client, db_session, monkeypatch):
    # Prepare plan.
    # Approve plan.
    # Generate.

    response = client.post(
        f"/review-runs/{review_run_id}/generate",
        json={"save_to_topic": True, "force": False},
    )

    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "completed"
    assert data["review"]
    assert data["section_count"] >= 1
    assert len(data["sections"]) >= 1

    run = db_session.query(ReviewRun).filter(ReviewRun.id == review_run_id).first()
    assert run.status == "completed"
    assert run.generated_from_approved_plan is True
    assert run.final_review
```

---

## Test 4 — invalid evidence IDs are normalized or rejected

```python
def test_approve_review_plan_rejects_or_normalizes_invalid_evidence_ids(client, db_session, monkeypatch):
    # Prepare plan with one valid evidence id.
    # Submit plan with invalid evidence_id 999999.

    response = client.patch(
        f"/review-runs/{review_run_id}/plan",
        json={
            "plan": {
                "sections": [
                    {
                        "title": "Invalid Evidence Section",
                        "purpose": "",
                        "questions": [],
                        "evidence_ids": [999999],
                    }
                ],
                "warnings": [],
                "must_not_claim": [],
            }
        },
    )

    assert response.status_code == 200
    data = response.json()

    # The service should normalize to valid evidence IDs and return warnings.
    assert data["warnings"]
    assert data["approved_plan"]["sections"][0]["evidence_ids"] != [999999]
```

---

## Test 5 — cannot view/approve/generate another user's review run

```python
def test_other_user_cannot_approve_or_generate_review_run(client, db_session):
    # Create run owned by user A.
    # Auth as user B.

    approve = client.patch(
        f"/review-runs/{run_a.id}/plan",
        json={"plan": {"sections": []}},
    )
    assert approve.status_code == 404

    generate = client.post(
        f"/review-runs/{run_a.id}/generate",
        json={"save_to_topic": True},
    )
    assert generate.status_code == 404
```

---

## Test 6 — one-shot endpoint still works

```python
def test_literature_review_v2_one_shot_still_works(client, db_session, monkeypatch):
    response = client.post(
        "/literature-review-v2",
        json={
            "topic_id": topic.id,
            "mode": "evidence_first",
            "max_sections": 2,
            "save_to_topic": True,
            "retrieval": {"chunk_k_per_paper": 1},
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "completed"
    assert data["review_run_id"] > 0
    assert data["sections"]
```

---

# Task K — Prompt Rules

Planning prompt:

```text
- Return JSON only.
- Use only EvidenceCards.
- Do not invent unsupported sections.
- Add warnings for missing coverage.
```

Approval:

```text
- No LLM call.
- Validate user-edited plan deterministically.
- Remove invalid evidence IDs.
- Keep warnings visible.
```

Generation:

```text
- Use approved_plan_json if available.
- If no approved_plan_json exists, use plan_json only for one-shot backward compatibility.
- Use only selected EvidenceCards per section.
- Cite with [PAPER_ID].
```

---

# Task L — Cost Controls

Phase 4 should not increase model cost except when the user explicitly prepares a plan and later generates from it.

Controls:

```text
1. Preparing a plan only runs evidence extraction and planning.
2. Generating from approved plan reuses existing evidence cards.
3. Do not re-extract evidence during generation.
4. Do not perform extra retrieval during generation.
5. Keep max_sections hard cap = 6.
6. Keep GPT-4o-mini only.
7. Keep old one-shot behavior for simple usage.
```

---

# Task M — Acceptance Criteria

Phase 4 is complete when:

```text
[ ] POST /review-plan creates ReviewRun with status=planned.
[ ] POST /review-plan extracts/reuses ReviewEvidence.
[ ] POST /review-plan saves draft plan_json.
[ ] POST /review-plan does not create ReviewSectionDraft.
[ ] PATCH /review-runs/{id}/plan validates and saves approved_plan_json.
[ ] PATCH /review-runs/{id}/plan sets status=plan_approved.
[ ] POST /review-runs/{id}/generate uses approved_plan_json.
[ ] POST /review-runs/{id}/generate creates ReviewSectionDraft rows.
[ ] POST /review-runs/{id}/generate verifies sections.
[ ] POST /review-runs/{id}/generate saves final_review.
[ ] POST /literature-review-v2 still works as one-shot auto-approve flow.
[ ] Invalid evidence IDs are handled safely.
[ ] Other users cannot approve/generate someone else's run.
[ ] Frontend can prepare, edit, approve, and generate from plan.
[ ] Tests pass without real OpenAI calls.
```

Run:

```bash
pip install -r requirements.txt
pytest -q tests/test_review_plan_approval.py \
          tests/test_literature_review_v2.py \
          tests/test_literature_review_v2_sections.py \
          tests/test_review_history_and_traces.py
```

---

# Suggested Phase 4 API Flow

## 1. Prepare plan

```http
POST /review-plan
```

Request:

```json
{
  "topic_id": 7,
  "mode": "evidence_first",
  "max_sections": 4,
  "max_papers": 20,
  "retrieval": {
    "chunk_k_per_paper": 3,
    "use_fulltext": true,
    "use_abstract_fallback": true
  }
}
```

Response:

```json
{
  "review_run_id": 42,
  "topic_id": 7,
  "topic_title": "Agentic Literature Search",
  "status": "planned",
  "plan_status": "needs_user_review",
  "paper_count": 12,
  "evidence_count": 12,
  "plan": {
    "sections": [
      {
        "title": "Background and Motivation",
        "purpose": "Introduce the research area.",
        "questions": ["What problem does this body of work address?"],
        "evidence_ids": [1, 2, 3]
      }
    ],
    "warnings": [],
    "must_not_claim": ["Do not claim superiority without direct evidence."]
  },
  "warnings": [],
  "evidence": [],
  "metrics": {},
  "cached_evidence_count": 5
}
```

## 2. Approve edited plan

```http
PATCH /review-runs/42/plan
```

Request:

```json
{
  "approval_notes": "I merged the methods and findings sections.",
  "plan": {
    "sections": [
      {
        "title": "Background and Motivation",
        "purpose": "Introduce the research area.",
        "questions": ["What problem does this body of work address?"],
        "evidence_ids": [1, 2, 3]
      }
    ],
    "warnings": [],
    "must_not_claim": ["Do not claim superiority without direct evidence."]
  }
}
```

Response:

```json
{
  "review_run_id": 42,
  "status": "plan_approved",
  "plan_status": "approved",
  "approved_plan": {
    "sections": [
      {
        "title": "Background and Motivation",
        "purpose": "Introduce the research area.",
        "questions": ["What problem does this body of work address?"],
        "evidence_ids": [1, 2, 3]
      }
    ],
    "warnings": [],
    "must_not_claim": ["Do not claim superiority without direct evidence."]
  },
  "warnings": []
}
```

## 3. Generate from approved plan

```http
POST /review-runs/42/generate
```

Request:

```json
{
  "save_to_topic": true,
  "force": false
}
```

Response:

```json
{
  "review_run_id": 42,
  "status": "completed",
  "review": "# Literature Review: Agentic Literature Search\n\n## Background and Motivation\n...",
  "section_count": 4,
  "sections": [],
  "metrics": {
    "average_supported_paragraph_ratio": 0.91,
    "unsupported_issue_count": 1
  }
}
```

---

# Phase 4 Summary

After Phase 4, the literature-review feature should support:

```text
prepare evidence and plan
→ user edits/approves plan
→ generate from approved plan
→ inspect review history/traces
```

This is the first phase where the user becomes an active reviewer rather than only receiving an automatically generated draft. It is especially important for academic writing because it lets the user control the structure and evidence assignment before generation.
