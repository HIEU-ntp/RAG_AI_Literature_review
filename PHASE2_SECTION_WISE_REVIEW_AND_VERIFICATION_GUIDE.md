# Phase 2 Guide — Section-wise Literature Review Synthesis + Claim Verification

This guide is for an AI coding agent/Cursor to upgrade the current `research_rag` project after Phase 1.

Phase 1 target state:

```text
saved papers
→ extract structured EvidenceCards with GPT-4o-mini
→ generate one literature review from EvidenceCards
→ save ReviewRun + ReviewEvidence + LLM traces
```

Phase 2 target state:

```text
saved papers
→ EvidenceCards
→ review section plan
→ section-wise generation
→ paragraph-level verification
→ assemble final review
→ save sections + verification + traces
```

The goal is to improve structure, controllability, and factual grounding while keeping the system cheap.

---

## 1. Phase 2 Scope

### Must implement

```text
1. Add a section plan step using existing EvidenceCards.
2. Add ReviewSectionDraft model/table.
3. Generate each literature-review section independently.
4. Verify each section against selected EvidenceCards.
5. Assemble final review from verified section drafts.
6. Save section drafts, verification JSON, warnings, citations, and traces.
7. Update /literature-review-v2 to return sections + plan + verification metrics.
8. Update GET /review-runs/{id} to return evidence + section drafts.
9. Add tests with mocked GPT-4o-mini calls.
```

### Must not implement in Phase 2

```text
- full STORM-lite gap retrieval
- multi-round retrieval
- extra paper search during review writing
- user approval/edit workflow
- sentence-level exhaustive verification
- GPT-4o premium final polish
- complex frontend editor
```

---

## 2. Target Pipeline

```mermaid
flowchart TD
    A[Saved papers] --> B[Phase 1 EvidenceCards]
    B --> C[Build review section plan]
    C --> D[Select EvidenceCards per section]
    D --> E[GPT-4o-mini writes each section]
    E --> F[GPT-4o-mini verifies each section]
    F --> G[Save ReviewSectionDraft]
    G --> H[Assemble final review]
    H --> I[Save ReviewRun final_review + metrics]
    I --> J[Return final review + sections + verification]
```

---

## 3. Files to Modify or Add

### Modify

```text
src/research_rag/models.py
src/research_rag/schemas.py
src/research_rag/api.py
src/research_rag/services/literature_review_v2.py
```

### Add

```text
src/research_rag/services/review_planning.py
src/research_rag/services/review_synthesis.py
src/research_rag/services/review_verification.py
tests/test_literature_review_v2_sections.py
```

Optional frontend update:

```text
web/src/App.jsx
```

---

# Task A — Add ReviewSectionDraft Model

## File

```text
src/research_rag/models.py
```

## Update ReviewRun

Inside `ReviewRun`, add:

```python
section_count: Mapped[int] = mapped_column(Integer, default=0)
plan_json: Mapped[str] = mapped_column(Text, default="{}")

section_drafts: Mapped[list["ReviewSectionDraft"]] = relationship(
    back_populates="review_run",
    cascade="all, delete-orphan",
)
```

If `section_count` or `plan_json` already exists, do not duplicate it.

## Add model

Add after `ReviewEvidence`:

```python
class ReviewSectionDraft(Base):
    __tablename__ = "review_section_drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)

    section_order: Mapped[int] = mapped_column(Integer, default=0, index=True)
    title: Mapped[str] = mapped_column(Text, default="")
    purpose: Mapped[str] = mapped_column(Text, default="")

    questions_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    citations_json: Mapped[str] = mapped_column(Text, default="[]")
    verification_json: Mapped[str] = mapped_column(Text, default="{}")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")

    section_text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="drafted", index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    review_run: Mapped["ReviewRun"] = relationship(back_populates="section_drafts")
```

Possible `status` values:

```text
drafted
verified
needs_review
failed
```

---

# Task B — Add Schema Support for Sections

## File

```text
src/research_rag/schemas.py
```

Add this schema after `ReviewEvidenceResponse`.

```python
class ReviewSectionDraftResponse(BaseModel):
    id: int
    section_order: int
    title: str
    purpose: str = ""
    questions: list[str] = []
    evidence_ids: list[int] = []
    section_text: str
    citations: list[dict] = []
    verification: dict = {}
    warnings: list[str] = []
    status: str = "drafted"
```

If the project uses strict Pydantic style, use `Field(default_factory=list)` and `Field(default_factory=dict)`.

Update `LiteratureReviewV2Request`:

```python
class LiteratureReviewV2Request(BaseModel):
    topic_id: int
    mode: str = "evidence_first"
    max_papers: int | None = None
    max_sections: int = 5
    save_to_topic: bool = True
    retrieval: ReviewRetrievalConfig = ReviewRetrievalConfig()
```

Update `LiteratureReviewV2Response`:

```python
class LiteratureReviewV2Response(BaseModel):
    review_run_id: int
    topic_id: int
    topic_title: str
    paper_count: int
    evidence_count: int
    section_count: int = 0
    mode: str
    status: str
    review: str
    plan: dict = {}
    metrics: dict = {}
    warnings: list[str] = []
    cached_evidence_count: int = 0
    sections: list[ReviewSectionDraftResponse] = []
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
    evidence: list[ReviewEvidenceResponse] = []
    sections: list[ReviewSectionDraftResponse] = []
```

---

# Task C — Add Startup Fixer for Existing DBs

## File

```text
src/research_rag/api.py
```

If the project has existing SQLite DBs, adding fields to `review_runs` requires a small fixer.

Add near `_fix_trace_tables()`:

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
```

Call it during startup:

```python
try:
    _fix_review_tables()
except Exception as exc:
    print(f"Warning: review table schema fixer failed: {exc}")
```

Place this after:

```python
Base.metadata.create_all(bind=get_engine())
```

---

# Task D — Add Review Planning Service

## New file

```text
src/research_rag/services/review_planning.py
```

Purpose:

```text
Create a compact section plan from EvidenceCards.
No iterative retrieval.
No user approval yet.
```

Output contract:

```json
{
  "sections": [
    {
      "title": "string",
      "purpose": "string",
      "questions": ["string"],
      "evidence_ids": [1, 2, 3]
    }
  ],
  "warnings": ["string"],
  "must_not_claim": ["string"]
}
```

Implementation:

```python
from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ResearchTopic, ReviewEvidence, ReviewRun
from ..settings import settings
from .review_utils import safe_json_dumps, safe_json_loads
from .search_tracing import log_llm_trace


def build_review_plan(
    db: Session,
    *,
    review_run: ReviewRun,
    topic: ResearchTopic,
    evidence_items: list[ReviewEvidence],
    max_sections: int = 5,
) -> dict:
    cards = []
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        cards.append({
            "evidence_id": ev.id,
            "paper_id": ev.paper_id,
            "title": ev.title,
            "year": ev.year,
            "research_problem": data.get("research_problem", ""),
            "method": data.get("method", ""),
            "data_or_benchmark": data.get("data_or_benchmark", ""),
            "main_findings": data.get("main_findings", []),
            "limitations": data.get("limitations", []),
            "key_terms": data.get("key_terms", []),
            "confidence": data.get("confidence", ev.confidence),
        })

    system_prompt = (
        "You plan a concise academic literature review from structured evidence cards. "
        "Return one valid JSON object only. Use only the provided evidence cards."
    )

    user_text = (
        f"Topic title: {topic.title}\n"
        f"Topic description: {topic.description}\n\n"
        f"Create at most {max_sections} sections.\n"
        "Rules:\n"
        "- Each section must have a clear academic purpose.\n"
        "- Each section must include 2-4 guiding questions.\n"
        "- Each section must list relevant evidence_ids from the provided cards.\n"
        "- Add warnings for missing coverage.\n"
        "- Add must_not_claim rules to prevent unsupported claims.\n\n"
        "Return JSON schema:\n"
        "{\n"
        '  "sections": [{"title": "string", "purpose": "string", "questions": ["string"], "evidence_ids": [1, 2]}],\n'
        '  "warnings": ["string"],\n'
        '  "must_not_claim": ["string"]\n'
        "}\n\n"
        f"Evidence cards:\n{safe_json_dumps(cards)}"
    )

    output, usage = chat_json(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.openai_review_model,
        temperature=0.2,
    )

    if not isinstance(output.get("sections"), list) or not output["sections"]:
        output = fallback_review_plan(evidence_items, max_sections=max_sections)

    output = normalize_review_plan(output, evidence_items, max_sections=max_sections)

    review_run.plan_json = safe_json_dumps(output)
    review_run.section_count = len(output.get("sections", []))
    db.add(review_run)

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        stage="review_plan",
        model=usage.get("model", settings.openai_review_model),
        input_data={
            "review_run_id": review_run.id,
            "evidence_count": len(evidence_items),
            "max_sections": max_sections,
        },
        output_data={
            "section_count": len(output.get("sections", [])),
            "warnings": output.get("warnings", []),
        },
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    return output


def normalize_review_plan(plan: dict, evidence_items: list[ReviewEvidence], max_sections: int) -> dict:
    valid_ids = {ev.id for ev in evidence_items}
    normalized_sections = []

    for section in plan.get("sections", [])[:max_sections]:
        evidence_ids = []
        for eid in section.get("evidence_ids", []):
            try:
                eid_int = int(eid)
            except Exception:
                continue
            if eid_int in valid_ids and eid_int not in evidence_ids:
                evidence_ids.append(eid_int)

        if not evidence_ids:
            evidence_ids = list(valid_ids)

        normalized_sections.append({
            "title": section.get("title") or "Untitled Section",
            "purpose": section.get("purpose") or "",
            "questions": section.get("questions") if isinstance(section.get("questions"), list) else [],
            "evidence_ids": evidence_ids,
        })

    if not normalized_sections:
        return fallback_review_plan(evidence_items, max_sections=max_sections)

    return {
        "sections": normalized_sections,
        "warnings": plan.get("warnings") if isinstance(plan.get("warnings"), list) else [],
        "must_not_claim": plan.get("must_not_claim") if isinstance(plan.get("must_not_claim"), list) else [],
    }


def fallback_review_plan(evidence_items: list[ReviewEvidence], max_sections: int = 5) -> dict:
    ids = [ev.id for ev in evidence_items]
    sections = [
        {
            "title": "Background and Motivation",
            "purpose": "Introduce the research area and explain why the topic matters.",
            "questions": ["What problem does this body of work address?"],
            "evidence_ids": ids,
        },
        {
            "title": "Methods and Technical Approaches",
            "purpose": "Compare the main methodological patterns.",
            "questions": ["What methods are commonly used?", "How do the approaches differ?"],
            "evidence_ids": ids,
        },
        {
            "title": "Key Findings and Comparative Insights",
            "purpose": "Synthesize main findings and comparisons.",
            "questions": ["What findings are reported?", "Where do the papers agree or differ?"],
            "evidence_ids": ids,
        },
        {
            "title": "Limitations and Research Gaps",
            "purpose": "Identify limitations and open problems.",
            "questions": ["What limitations remain?", "What future work is suggested?"],
            "evidence_ids": ids,
        },
    ][:max_sections]

    return {
        "sections": sections,
        "warnings": ["Used fallback review plan because the model did not return valid sections."],
        "must_not_claim": ["Do not claim findings that are not supported by evidence cards."],
    }
```

---

# Task E — Add Section Synthesis Service

## New file

```text
src/research_rag/services/review_synthesis.py
```

Purpose:

```text
Write one section at a time from selected EvidenceCards.
Save output as ReviewSectionDraft.
```

Implementation:

```python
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
        except Exception:
            continue
        if eid_int in evidence_by_id and eid_int not in evidence_ids:
            evidence_ids.append(eid_int)

    selected_cards = []
    for eid in evidence_ids:
        ev = evidence_by_id[eid]
        selected_cards.append({
            "evidence_id": ev.id,
            "paper_id": ev.paper_id,
            "title": ev.title,
            "year": ev.year,
            "venue": ev.venue,
            "confidence": ev.confidence,
            "evidence": safe_json_loads(ev.evidence_json, {}),
        })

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
            citations.append({
                "marker": match.group(0),
                "paper_ids": paper_ids,
                "start": match.start(),
                "end": match.end(),
            })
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
```

---

# Task F — Add Section Verification Service

## New file

```text
src/research_rag/services/review_verification.py
```

Purpose:

```text
Verify section support against selected EvidenceCards.
Use paragraph-level verification, not sentence-level verification.
```

Output schema:

```json
{
  "overall_status": "SUPPORTED|WEAKLY_SUPPORTED|UNSUPPORTED",
  "supported_paragraph_ratio": 0.0,
  "issues": [
    {
      "text": "string",
      "status": "SUPPORTED|WEAKLY_SUPPORTED|UNSUPPORTED",
      "reason": "string",
      "suggested_rewrite": "string"
    }
  ],
  "warnings": ["string"]
}
```

Implementation:

```python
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
    selected_cards = []

    for eid in evidence_ids:
        try:
            eid_int = int(eid)
        except Exception:
            continue
        if eid_int not in evidence_by_id:
            continue

        ev = evidence_by_id[eid_int]
        selected_cards.append({
            "evidence_id": ev.id,
            "paper_id": ev.paper_id,
            "title": ev.title,
            "year": ev.year,
            "evidence": safe_json_loads(ev.evidence_json, {}),
        })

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
        stage="review_verify",
        model=usage.get("model", settings.openai_review_model),
        input_data={
            "review_run_id": review_run.id,
            "section_draft_id": draft.id,
            "section_title": draft.title,
            "evidence_ids": evidence_ids,
        },
        output_data=output,
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    return output
```

---

# Task G — Update V2 Orchestrator

## File

```text
src/research_rag/services/literature_review_v2.py
```

Phase 1 path probably has:

```text
extract EvidenceCards
→ generate one full review directly from EvidenceCards
```

Change it to:

```text
extract EvidenceCards
→ build section plan
→ synthesize sections
→ verify sections
→ assemble final review
```

## Add imports

```python
from .review_planning import build_review_plan
from .review_synthesis import synthesize_section
from .review_verification import verify_section
```

## Update function signature

```python
def build_evidence_first_review(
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
    save_to_topic: bool = True,
) -> dict:
```

## Add validation inside service or API

```python
max_sections = max(1, min(max_sections, 6))
```

## Replace direct final generation with section pipeline

After evidence extraction:

```python
plan = build_review_plan(
    db,
    review_run=review_run,
    topic=topic,
    evidence_items=evidence_items,
    max_sections=max_sections,
)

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
```

## Save ReviewRun

```python
metrics = build_review_metrics(
    evidence_items=evidence_items,
    section_drafts=section_drafts,
    cached_evidence_count=cached_evidence_count,
    final_review=final_review,
)

review_run.plan_json = safe_json_dumps(plan)
review_run.final_review = final_review
review_run.status = "completed"
review_run.evidence_count = len(evidence_items)
review_run.section_count = len(section_drafts)
review_run.evidence_summary_json = safe_json_dumps(evidence_summary)
review_run.metrics_json = safe_json_dumps(metrics)
review_run.warnings_json = safe_json_dumps((plan.get("warnings") or []) + collect_section_warnings(section_drafts))
```

Return:

```python
return {
    "review_run_id": review_run.id,
    "topic_id": topic.id,
    "topic_title": topic.title,
    "paper_count": len(items),
    "evidence_count": len(evidence_items),
    "section_count": len(section_drafts),
    "mode": mode,
    "status": review_run.status,
    "review": final_review,
    "plan": plan,
    "metrics": metrics,
    "warnings": safe_json_loads(review_run.warnings_json, []),
    "cached_evidence_count": cached_evidence_count,
    "sections": build_section_responses(section_drafts),
}
```

## Add helper functions

```python
def assemble_final_review(topic_title: str, section_drafts: list, plan: dict) -> str:
    parts = [f"# Literature Review: {topic_title}".strip(), ""]

    for draft in sorted(section_drafts, key=lambda item: item.section_order):
        parts.append(f"## {draft.title}")
        parts.append("")
        parts.append((draft.section_text or "").strip())
        parts.append("")

    warnings = plan.get("warnings") or []
    if warnings:
        parts.append("## Coverage Notes")
        parts.append("")
        for warning in warnings:
            parts.append(f"- {warning}")
        parts.append("")

    return "\n".join(parts).strip()


def collect_section_warnings(section_drafts: list) -> list[str]:
    warnings = []
    for draft in section_drafts:
        for warning in safe_json_loads(draft.warnings_json, []):
            warnings.append(f"{draft.title}: {warning}")
    return warnings


def build_section_responses(section_drafts: list) -> list[dict]:
    sections = []
    for draft in sorted(section_drafts, key=lambda item: item.section_order):
        sections.append({
            "id": draft.id,
            "section_order": draft.section_order,
            "title": draft.title,
            "purpose": draft.purpose,
            "questions": safe_json_loads(draft.questions_json, []),
            "evidence_ids": safe_json_loads(draft.evidence_ids_json, []),
            "section_text": draft.section_text,
            "citations": safe_json_loads(draft.citations_json, []),
            "verification": safe_json_loads(draft.verification_json, {}),
            "warnings": safe_json_loads(draft.warnings_json, []),
            "status": draft.status,
        })
    return sections
```

## Replace metrics function

```python
def build_review_metrics(
    *,
    evidence_items: list,
    section_drafts: list,
    cached_evidence_count: int,
    final_review: str,
) -> dict:
    papers_used = 0
    for ev in evidence_items:
        if ev.paper_id and f"[{ev.paper_id}" in final_review:
            papers_used += 1

    avg_confidence = (
        sum(float(ev.confidence or 0.0) for ev in evidence_items) / len(evidence_items)
        if evidence_items else 0.0
    )

    verification_outputs = [safe_json_loads(d.verification_json, {}) for d in section_drafts]
    ratios = [
        float(v.get("supported_paragraph_ratio", 0.0) or 0.0)
        for v in verification_outputs
        if isinstance(v, dict)
    ]
    avg_supported_ratio = sum(ratios) / len(ratios) if ratios else 0.0

    unsupported_issue_count = 0
    weak_issue_count = 0
    for v in verification_outputs:
        if not isinstance(v, dict):
            continue
        for issue in v.get("issues", []) or []:
            if issue.get("status") == "UNSUPPORTED":
                unsupported_issue_count += 1
            elif issue.get("status") == "WEAKLY_SUPPORTED":
                weak_issue_count += 1

    return {
        "evidence_count": len(evidence_items),
        "section_count": len(section_drafts),
        "cached_evidence_count": cached_evidence_count,
        "average_evidence_confidence": avg_confidence,
        "average_supported_paragraph_ratio": avg_supported_ratio,
        "unsupported_issue_count": unsupported_issue_count,
        "weakly_supported_issue_count": weak_issue_count,
        "papers_cited_in_review_estimate": papers_used,
        "review_char_count": len(final_review or ""),
    }
```

---

# Task H — Update API

## File

```text
src/research_rag/api.py
```

## Update imports

Add:

```python
ReviewSectionDraft,
ReviewSectionDraftResponse,
```

## Update `/literature-review-v2`

Add validation:

```python
if payload.max_sections < 1 or payload.max_sections > 6:
    raise HTTPException(status_code=400, detail="max_sections must be between 1 and 6")
```

Pass to service:

```python
max_sections=payload.max_sections,
```

## Update `GET /review-runs/{review_run_id}`

Add section response construction:

```python
section_responses = []
for section in sorted(run.section_drafts, key=lambda item: item.section_order):
    section_responses.append(
        ReviewSectionDraftResponse(
            id=section.id,
            section_order=section.section_order,
            title=section.title,
            purpose=section.purpose,
            questions=safe_json_loads(section.questions_json, []),
            evidence_ids=safe_json_loads(section.evidence_ids_json, []),
            section_text=section.section_text,
            citations=safe_json_loads(section.citations_json, []),
            verification=safe_json_loads(section.verification_json, {}),
            warnings=safe_json_loads(section.warnings_json, []),
            status=section.status,
        )
    )
```

Return:

```python
return ReviewRunDetailResponse(
    id=run.id,
    topic_id=run.topic_id,
    topic_title=topic.title if topic else "",
    mode=run.mode,
    model=run.model,
    status=run.status,
    paper_count=run.paper_count,
    evidence_count=run.evidence_count,
    section_count=run.section_count,
    final_review=run.final_review,
    plan=safe_json_loads(run.plan_json, {}),
    metrics=safe_json_loads(run.metrics_json, {}),
    warnings=safe_json_loads(run.warnings_json, []),
    evidence=evidence_responses,
    sections=section_responses,
)
```

---

# Task I — Update Cleanup Logic

## File

```text
src/research_rag/api.py
```

Update `_delete_review_run_children`:

```python
def _delete_review_run_children(db: Session, review_run_ids: list[int]) -> None:
    if not review_run_ids:
        return

    db.query(ReviewSectionDraft).filter(
        ReviewSectionDraft.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)

    db.query(ReviewEvidence).filter(
        ReviewEvidence.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)
```

Update `/admin/cleanup` deletion order:

```text
review_section_drafts
→ review_evidence
→ review_runs
```

Add before deleting `review_evidence`:

```python
db.execute(
    text(
        """
        DELETE FROM review_section_drafts
        WHERE review_run_id IN (
            SELECT id FROM review_runs WHERE user_id != :uid
        )
        """
    ),
    params,
)
```

---

# Task J — Minimal Frontend Update

## File

```text
web/src/App.jsx
```

If Phase 1 already added an evidence-first button, update the display to include:

```text
review_run_id
paper_count
evidence_count
section_count
average_supported_paragraph_ratio
unsupported_issue_count
warnings
final review
```

Optional detail view:

```text
GET /review-runs/{review_run_id}
```

Show each section:

```text
section title
status
supported_paragraph_ratio
warnings
section text
```

Do not implement editing or approval yet.

---

# Task K — Tests

## New file

```text
tests/test_literature_review_v2_sections.py
```

Use monkeypatch to avoid real OpenAI and Qdrant calls.

Patch:

```python
research_rag.services.review_extraction.chat_json
research_rag.services.review_planning.chat_json
research_rag.services.review_synthesis.chat_text
research_rag.services.review_verification.chat_json
research_rag.services.review_retrieval.retrieve_paper_chunks_for_review
```

## Fake outputs

Fake planning:

```python
def fake_plan_chat_json(*args, **kwargs):
    return {
        "sections": [
            {
                "title": "Background and Motivation",
                "purpose": "Explain the topic background.",
                "questions": ["What problem is addressed?"],
                "evidence_ids": [1],
            },
            {
                "title": "Limitations and Research Gaps",
                "purpose": "Identify limitations.",
                "questions": ["What gaps remain?"],
                "evidence_ids": [1],
            },
        ],
        "warnings": [],
        "must_not_claim": ["Do not claim superiority without direct evidence."],
    }, {
        "model": "gpt-4o-mini",
        "prompt_tokens": 10,
        "completion_tokens": 10,
        "total_tokens": 20,
        "latency_ms": 1,
    }
```

Fake synthesis:

```python
def fake_section_chat_text(*args, **kwargs):
    return (
        "Prior work addresses the test problem using a test method [1]. "
        "The evidence suggests useful findings, but limitations remain [1]."
    ), {
        "model": "gpt-4o-mini",
        "prompt_tokens": 20,
        "completion_tokens": 20,
        "total_tokens": 40,
        "latency_ms": 1,
    }
```

Fake verification:

```python
def fake_verify_chat_json(*args, **kwargs):
    return {
        "overall_status": "SUPPORTED",
        "supported_paragraph_ratio": 1.0,
        "issues": [],
        "warnings": [],
    }, {
        "model": "gpt-4o-mini",
        "prompt_tokens": 10,
        "completion_tokens": 10,
        "total_tokens": 20,
        "latency_ms": 1,
    }
```

## Test cases

### Test 1 — v2 creates sections

```python
def test_literature_review_v2_creates_section_drafts(client, db_session, monkeypatch):
    # Arrange user, topic, paper, reading list item.
    # Monkeypatch evidence extraction, planning, synthesis, verification, retrieval.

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
    assert data["section_count"] == 2
    assert len(data["sections"]) == 2
    assert data["metrics"]["average_supported_paragraph_ratio"] == 1.0
    assert db_session.query(ReviewSectionDraft).count() == 2
```

### Test 2 — detail endpoint returns sections

```python
def test_review_run_detail_returns_sections(client, db_session, monkeypatch):
    # Generate review first.
    review_run_id = response.json()["review_run_id"]

    detail = client.get(f"/review-runs/{review_run_id}")

    assert detail.status_code == 200
    data = detail.json()
    assert data["id"] == review_run_id
    assert len(data["sections"]) == 2
    assert data["sections"][0]["verification"]["overall_status"] == "SUPPORTED"
```

### Test 3 — traces are saved

```python
def test_literature_review_v2_saves_phase2_llm_traces(client, db_session, monkeypatch):
    # Generate review first.
    stages = {trace.stage for trace in db_session.query(LLMTrace).all()}

    assert "review_extract" in stages
    assert "review_plan" in stages
    assert "review_synthesize" in stages
    assert "review_verify" in stages
```

### Test 4 — delete topic cleans section drafts

```python
def test_delete_topic_removes_review_section_drafts(client, db_session, monkeypatch):
    # Generate review.
    assert db_session.query(ReviewSectionDraft).count() > 0

    response = client.delete(f"/topics/{topic.id}")
    assert response.status_code == 200

    assert db_session.query(ReviewSectionDraft).count() == 0
    assert db_session.query(ReviewEvidence).count() == 0
    assert db_session.query(ReviewRun).count() == 0
```

---

# Task L — Prompt Rules

Planning prompt:

```text
- Return JSON only.
- Use only EvidenceCards.
- Do not invent sections unrelated to evidence.
- Include warnings for missing coverage.
```

Synthesis prompt:

```text
- Write one section only.
- Use only selected EvidenceCards.
- Cite with [PAPER_ID].
- Do not cite evidence_id.
- Do not invent findings or comparisons.
- Use cautious academic language.
```

Verification prompt:

```text
- Return JSON only.
- Verify against selected EvidenceCards only.
- Be conservative.
- Label unsupported content clearly.
```

Temperature:

```text
planning: 0.2
synthesis: 0.2
verification: 0.1
```

---

# Task M — Cost Controls

Add these controls:

```text
1. max_sections default = 5.
2. max_sections hard cap = 6.
3. chunk_k_per_paper default = 3.
4. Use GPT-4o-mini only.
5. Paragraph-level verification only.
6. No gap retrieval yet.
7. Reuse cached EvidenceCards from Phase 1.
8. Do not regenerate EvidenceCards if source_hash matches.
```

API validation:

```python
if payload.max_sections < 1 or payload.max_sections > 6:
    raise HTTPException(status_code=400, detail="max_sections must be between 1 and 6")
```

---

# Task N — Acceptance Criteria

The implementation is complete when:

```text
[ ] Existing POST /literature-review still works.
[ ] POST /literature-review-v2 still works.
[ ] ReviewRun is created.
[ ] ReviewEvidence rows are created/reused.
[ ] ReviewSectionDraft rows are created.
[ ] ReviewRun.plan_json is saved.
[ ] ReviewRun.final_review is assembled from section drafts.
[ ] /literature-review-v2 returns section_count.
[ ] /literature-review-v2 returns sections.
[ ] GET /review-runs/{id} returns evidence and sections.
[ ] LLMTrace has review_extract, review_plan, review_synthesize, review_verify.
[ ] Metrics include average_supported_paragraph_ratio.
[ ] Metrics include unsupported_issue_count.
[ ] delete_topic deletes ReviewSectionDraft before ReviewRun.
[ ] admin_delete_user deletes ReviewSectionDraft before ReviewRun.
[ ] /admin/cleanup deletes review_section_drafts before review_runs.
[ ] Tests pass without real OpenAI calls.
```

Run:

```bash
pip install -r requirements.txt
pytest -q tests/test_literature_review_v2.py tests/test_literature_review_v2_sections.py tests/test_search_history.py tests/test_schema_fixers.py
```

---

# Suggested Phase 2 API Response

```json
{
  "review_run_id": 42,
  "topic_id": 7,
  "topic_title": "Agentic Literature Search",
  "paper_count": 12,
  "evidence_count": 12,
  "section_count": 4,
  "mode": "evidence_first",
  "status": "completed",
  "review": "# Literature Review: Agentic Literature Search\n\n## Background and Motivation\n...",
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
  "metrics": {
    "evidence_count": 12,
    "section_count": 4,
    "cached_evidence_count": 4,
    "average_evidence_confidence": 0.84,
    "average_supported_paragraph_ratio": 0.91,
    "unsupported_issue_count": 1,
    "weakly_supported_issue_count": 2,
    "papers_cited_in_review_estimate": 10,
    "review_char_count": 9200
  },
  "warnings": [],
  "cached_evidence_count": 4,
  "sections": [
    {
      "id": 101,
      "section_order": 1,
      "title": "Background and Motivation",
      "purpose": "Introduce the research area.",
      "questions": ["What problem does this body of work address?"],
      "evidence_ids": [1, 2, 3],
      "section_text": "Prior work frames the problem as...",
      "citations": [{"marker": "[12]", "paper_ids": [12], "start": 100, "end": 104}],
      "verification": {
        "overall_status": "SUPPORTED",
        "supported_paragraph_ratio": 1.0,
        "issues": [],
        "warnings": []
      },
      "warnings": [],
      "status": "verified"
    }
  ]
}
```

---

# Phase 2 Summary

After this phase, the project should support:

```text
saved papers
→ EvidenceCards
→ section plan
→ section-wise writing
→ paragraph-level verification
→ assembled literature review
→ review history with evidence + sections + verification
```

This is not yet STORM-lite or a full agentic reviewer. It is a controlled, cheap, evidence-grounded upgrade that should significantly improve literature-review quality.
