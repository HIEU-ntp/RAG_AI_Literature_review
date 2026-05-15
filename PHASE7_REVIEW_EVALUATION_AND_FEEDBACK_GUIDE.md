# Phase 7 Guide — Evaluation, Quality Metrics, Human Feedback, and Benchmarking for Literature Review Generation

This guide is for an AI coding agent/Cursor to upgrade the `research_rag` project after Phase 1–6.

Previous phases should already provide:

```text
Phase 1: saved papers → EvidenceCards → evidence-grounded review
Phase 2: EvidenceCards → section plan → section-wise writing → paragraph-level verification
Phase 3: review history → trace viewer → token/cost tracking
Phase 4: prepare plan → user edits/approves plan → generate from approved plan
Phase 5: budget controls → evidence cache → selective extraction → cost optimization
Phase 6: STORM-lite gap detection → user-approved evidence expansion → refreshed plan
```

Phase 7 adds a formal **evaluation and quality-control layer** for generated literature reviews.

The goal is to make the system answer:

```text
How good is this generated literature review?
Are citations valid?
Are claims supported?
Are all saved/approved papers used?
Which sections are weak?
Which gaps remain?
Did the user accept, edit, or reject the review?
How does the v2 pipeline compare to the old fast-draft baseline?
```

This phase should not add a new generation method. It should add measurement, feedback, and benchmarking.

---

## 1. Phase 7 Goal

The project currently generates literature reviews and stores traces. However, quality is still mostly judged manually.

Phase 7 should add:

```text
1. automatic quality metrics
2. citation coverage checks
3. evidence coverage checks
4. verification summary metrics
5. optional low-cost LLM judge
6. human feedback collection
7. baseline comparison between Fast Draft and Evidence-first Review
8. benchmark/export data for future research or debugging
```

The main principle:

> Every generated review should have a measurable quality profile.

---

## 2. Scope

### Must implement

```text
1. Add ReviewEvaluationRun table.
2. Add ReviewMetric table.
3. Add ReviewHumanFeedback table.
4. Add automated evaluation service.
5. Add optional GPT-4o-mini judge service.
6. Add API endpoint to evaluate a review run.
7. Add API endpoint to view evaluation results.
8. Add API endpoint to save human feedback.
9. Add evaluation summary to review-run detail response.
10. Add frontend quality panel.
11. Add tests for automated metrics, feedback, and evaluation permissions.
```

### Should implement if easy

```text
1. Export review evaluation dataset as JSON.
2. Compare two review runs from the same topic.
3. Compare old /literature-review baseline vs /literature-review-v2.
4. Store user edited final review.
5. Track whether user accepted the generated review.
```

### Must not implement yet

```text
- full external benchmark integration
- paid human evaluation workflow
- training/fine-tuning from feedback
- complex inter-annotator agreement
- automatic paper submission generation
```

---

## 3. Target Evaluation Pipeline

```mermaid
flowchart TD
    A[Completed ReviewRun] --> B[Load final review]
    B --> C[Load EvidenceCards]
    B --> D[Load SectionDrafts]
    C --> E[Citation validity metrics]
    D --> F[Verification summary metrics]
    C --> G[Evidence coverage metrics]
    B --> H[Structure/readability metrics]
    H --> I[Optional GPT-4o-mini judge]
    E --> J[Save ReviewEvaluationRun]
    F --> J
    G --> J
    I --> J
    J --> K[Display Quality Panel]
    K --> L[Collect Human Feedback]
```

---

## 4. Files to Modify or Add

### Modify

```text
src/research_rag/models.py
src/research_rag/schemas.py
src/research_rag/api.py
src/research_rag/services/review_serialization.py
src/research_rag/services/review_utils.py
web/src/App.jsx
```

### Add

```text
src/research_rag/services/review_evaluation.py
src/research_rag/services/review_llm_judge.py
src/research_rag/services/review_feedback.py
tests/test_review_evaluation.py
tests/test_review_feedback.py
```

---

# Task A — Add Evaluation Settings

## File

```text
src/research_rag/settings.py
```

Add:

```python
review_enable_llm_judge: bool = False
review_judge_model: str = "gpt-4o-mini"
review_judge_temperature: float = 0.1

review_min_citation_coverage: float = 0.60
review_min_evidence_coverage: float = 0.50
review_max_unsupported_issue_rate: float = 0.20

review_evaluation_default_include_llm_judge: bool = False
review_evaluation_max_review_chars: int = 20000
```

Update `.env.example`:

```text
REVIEW_ENABLE_LLM_JUDGE=false
REVIEW_JUDGE_MODEL=gpt-4o-mini
REVIEW_JUDGE_TEMPERATURE=0.1
REVIEW_MIN_CITATION_COVERAGE=0.60
REVIEW_MIN_EVIDENCE_COVERAGE=0.50
REVIEW_MAX_UNSUPPORTED_ISSUE_RATE=0.20
REVIEW_EVALUATION_DEFAULT_INCLUDE_LLM_JUDGE=false
REVIEW_EVALUATION_MAX_REVIEW_CHARS=20000
```

Notes:

```text
- LLM judge is optional and disabled by default to keep cost low.
- Most metrics should be deterministic and free.
```

---

# Task B — Add Evaluation Models

## File

```text
src/research_rag/models.py
```

Add three models.

## 1. ReviewEvaluationRun

```python
class ReviewEvaluationRun(Base):
    __tablename__ = "review_evaluation_runs"

    id: Mapped[int] = mapped_column(primary_key=True)

    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    evaluator_version: Mapped[str] = mapped_column(String(64), default="review_eval_v1")
    include_llm_judge: Mapped[bool] = mapped_column(default=False)

    status: Mapped[str] = mapped_column(String(32), default="completed", index=True)
    error: Mapped[str] = mapped_column(Text, default="")

    summary_json: Mapped[str] = mapped_column(Text, default="{}")
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    judge_json: Mapped[str] = mapped_column(Text, default="{}")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
```

## 2. ReviewMetric

```python
class ReviewMetric(Base):
    __tablename__ = "review_metrics"

    id: Mapped[int] = mapped_column(primary_key=True)

    evaluation_run_id: Mapped[int] = mapped_column(
        ForeignKey("review_evaluation_runs.id"), index=True
    )
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    metric_name: Mapped[str] = mapped_column(String(128), index=True)
    metric_value: Mapped[float] = mapped_column(Float, default=0.0)
    metric_json: Mapped[str] = mapped_column(Text, default="{}")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
```

## 3. ReviewHumanFeedback

```python
class ReviewHumanFeedback(Base):
    __tablename__ = "review_human_feedback"

    id: Mapped[int] = mapped_column(primary_key=True)

    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    evaluation_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("review_evaluation_runs.id"),
        nullable=True,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    rating_overall: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating_structure: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating_evidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating_writing: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating_citation_quality: Mapped[int | None] = mapped_column(Integer, nullable=True)

    accepted: Mapped[bool | None] = mapped_column(nullable=True)
    edited: Mapped[bool] = mapped_column(default=False)

    feedback_text: Mapped[str] = mapped_column(Text, default="")
    edited_review: Mapped[str] = mapped_column(Text, default="")

    issue_tags_json: Mapped[str] = mapped_column(Text, default="[]")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
```

Recommended issue tags:

```text
unsupported_claim
missing_citation
weak_structure
too_generic
too_verbose
missing_key_paper
wrong_method_description
poor_academic_style
```

---

# Task C — Update Cleanup Logic

## File

```text
src/research_rag/api.py
```

Import:

```python
ReviewEvaluationRun,
ReviewMetric,
ReviewHumanFeedback,
```

Update `_delete_review_run_children` order:

```text
ReviewHumanFeedback
→ ReviewMetric
→ ReviewEvaluationRun
→ ReviewExpansionCandidate
→ ReviewExpansionQuery
→ ReviewGap
→ LLMTrace
→ ReviewSectionDraft
→ ReviewEvidence
```

Example:

```python
db.query(ReviewHumanFeedback).filter(
    ReviewHumanFeedback.review_run_id.in_(review_run_ids)
).delete(synchronize_session=False)

db.query(ReviewMetric).filter(
    ReviewMetric.review_run_id.in_(review_run_ids)
).delete(synchronize_session=False)

db.query(ReviewEvaluationRun).filter(
    ReviewEvaluationRun.review_run_id.in_(review_run_ids)
).delete(synchronize_session=False)
```

Update `/admin/cleanup` similarly before deleting review runs.

---

# Task D — Add Evaluation Schemas

## File

```text
src/research_rag/schemas.py
```

Add:

```python
class ReviewEvaluationRequest(BaseModel):
    include_llm_judge: bool = False
    force: bool = False


class ReviewMetricResponse(BaseModel):
    metric_name: str
    metric_value: float
    metric: dict = {}


class ReviewEvaluationResponse(BaseModel):
    id: int
    review_run_id: int
    status: str
    evaluator_version: str
    include_llm_judge: bool = False
    summary: dict = {}
    metrics: dict = {}
    judge: dict = {}
    warnings: list[str] = []
    metric_items: list[ReviewMetricResponse] = []
    created_at: datetime | None = None
    latency_ms: int = 0


class ReviewHumanFeedbackRequest(BaseModel):
    evaluation_run_id: int | None = None

    rating_overall: int | None = None
    rating_structure: int | None = None
    rating_evidence: int | None = None
    rating_writing: int | None = None
    rating_citation_quality: int | None = None

    accepted: bool | None = None
    edited: bool = False
    feedback_text: str = ""
    edited_review: str = ""
    issue_tags: list[str] = []


class ReviewHumanFeedbackResponse(BaseModel):
    id: int
    review_run_id: int
    evaluation_run_id: int | None = None
    rating_overall: int | None = None
    rating_structure: int | None = None
    rating_evidence: int | None = None
    rating_writing: int | None = None
    rating_citation_quality: int | None = None
    accepted: bool | None = None
    edited: bool = False
    feedback_text: str = ""
    edited_review: str = ""
    issue_tags: list[str] = []
    created_at: datetime | None = None
```

Use `Field(default_factory=dict/list)` if needed.

---

# Task E — Add Deterministic Evaluation Service

## New file

```text
src/research_rag/services/review_evaluation.py
```

Purpose:

```text
Compute free/deterministic quality metrics from the final review, citations, evidence cards, section drafts, and verification JSON.
```

## 1. Citation extraction

```python
from __future__ import annotations

import re
import time
from datetime import datetime

from sqlalchemy.orm import Session

from ..models import (
    ReviewEvaluationRun,
    ReviewEvidence,
    ReviewMetric,
    ReviewRun,
    ReviewSectionDraft,
)
from ..settings import settings
from .review_utils import safe_json_dumps, safe_json_loads


def extract_paper_citations(text: str) -> list[dict]:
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
```

## 2. Citation metrics

```python
def compute_citation_metrics(review_run: ReviewRun, evidence_items: list[ReviewEvidence]) -> dict:
    review_text = review_run.final_review or ""
    citations = extract_paper_citations(review_text)

    evidence_paper_ids = {
        int(ev.paper_id)
        for ev in evidence_items
        if ev.paper_id is not None
    }

    cited_paper_ids = set()
    invalid_paper_ids = set()

    for citation in citations:
        for pid in citation["paper_ids"]:
            cited_paper_ids.add(pid)
            if pid not in evidence_paper_ids:
                invalid_paper_ids.add(pid)

    citation_count = len(citations)
    valid_citation_count = sum(
        1
        for citation in citations
        if all(pid in evidence_paper_ids for pid in citation["paper_ids"])
    )

    citation_validity = valid_citation_count / citation_count if citation_count else 0.0
    evidence_coverage = len(cited_paper_ids & evidence_paper_ids) / len(evidence_paper_ids) if evidence_paper_ids else 0.0

    return {
        "citation_count": citation_count,
        "valid_citation_count": valid_citation_count,
        "invalid_citation_count": citation_count - valid_citation_count,
        "citation_validity": citation_validity,
        "evidence_paper_count": len(evidence_paper_ids),
        "cited_paper_count": len(cited_paper_ids & evidence_paper_ids),
        "evidence_coverage": evidence_coverage,
        "invalid_paper_ids": sorted(invalid_paper_ids),
        "cited_paper_ids": sorted(cited_paper_ids),
    }
```

## 3. Verification metrics

```python
def compute_verification_metrics(section_drafts: list[ReviewSectionDraft]) -> dict:
    ratios = []
    unsupported_issue_count = 0
    weak_issue_count = 0
    supported_issue_count = 0
    needs_review_sections = 0

    for section in section_drafts:
        verification = safe_json_loads(section.verification_json, {})
        if section.status == "needs_review":
            needs_review_sections += 1

        ratio = verification.get("supported_paragraph_ratio")
        if ratio is not None:
            try:
                ratios.append(float(ratio))
            except Exception:
                pass

        for issue in verification.get("issues", []) or []:
            status = issue.get("status")
            if status == "UNSUPPORTED":
                unsupported_issue_count += 1
            elif status == "WEAKLY_SUPPORTED":
                weak_issue_count += 1
            elif status == "SUPPORTED":
                supported_issue_count += 1

    avg_supported_ratio = sum(ratios) / len(ratios) if ratios else 0.0
    total_issues = unsupported_issue_count + weak_issue_count + supported_issue_count

    return {
        "section_count": len(section_drafts),
        "verified_section_count": sum(1 for s in section_drafts if s.status == "verified"),
        "needs_review_section_count": needs_review_sections,
        "average_supported_paragraph_ratio": avg_supported_ratio,
        "unsupported_issue_count": unsupported_issue_count,
        "weakly_supported_issue_count": weak_issue_count,
        "supported_issue_count": supported_issue_count,
        "unsupported_issue_rate": unsupported_issue_count / max(1, total_issues),
    }
```

## 4. Structure metrics

```python
def compute_structure_metrics(review_run: ReviewRun, section_drafts: list[ReviewSectionDraft]) -> dict:
    review_text = review_run.final_review or ""
    words = re.findall(r"\b\w+\b", review_text)

    section_lengths = []
    for section in section_drafts:
        section_words = re.findall(r"\b\w+\b", section.section_text or "")
        section_lengths.append(
            {
                "section_id": section.id,
                "title": section.title,
                "word_count": len(section_words),
                "status": section.status,
            }
        )

    word_counts = [item["word_count"] for item in section_lengths]

    return {
        "review_word_count": len(words),
        "review_char_count": len(review_text),
        "section_count": len(section_drafts),
        "section_lengths": section_lengths,
        "min_section_words": min(word_counts) if word_counts else 0,
        "max_section_words": max(word_counts) if word_counts else 0,
        "avg_section_words": sum(word_counts) / len(word_counts) if word_counts else 0,
        "has_final_review": bool(review_text.strip()),
    }
```

## 5. Evidence-card quality metrics

```python
def compute_evidence_card_metrics(evidence_items: list[ReviewEvidence]) -> dict:
    confidences = [float(ev.confidence or 0.0) for ev in evidence_items]
    low_confidence = [ev.id for ev in evidence_items if float(ev.confidence or 0.0) < 0.5]

    warning_count = 0
    for ev in evidence_items:
        warning_count += len(safe_json_loads(ev.warnings_json, []))

    return {
        "evidence_count": len(evidence_items),
        "average_evidence_confidence": sum(confidences) / len(confidences) if confidences else 0.0,
        "low_confidence_evidence_count": len(low_confidence),
        "low_confidence_evidence_ids": low_confidence,
        "evidence_warning_count": warning_count,
    }
```

## 6. Quality summary

```python
def build_quality_summary(metrics: dict) -> dict:
    citation = metrics.get("citation", {})
    verification = metrics.get("verification", {})
    evidence = metrics.get("evidence", {})
    structure = metrics.get("structure", {})

    warnings = []

    if citation.get("citation_validity", 0.0) < 1.0:
        warnings.append("Some citations refer to papers that are not in the evidence set.")

    if citation.get("evidence_coverage", 0.0) < settings.review_min_evidence_coverage:
        warnings.append("Evidence coverage is low; many evidence papers are not cited.")

    if verification.get("unsupported_issue_rate", 0.0) > settings.review_max_unsupported_issue_rate:
        warnings.append("Unsupported issue rate is high.")

    if evidence.get("average_evidence_confidence", 0.0) < 0.5:
        warnings.append("Average evidence confidence is low.")

    if not structure.get("has_final_review"):
        warnings.append("Review text is empty.")

    score_components = [
        citation.get("citation_validity", 0.0),
        citation.get("evidence_coverage", 0.0),
        verification.get("average_supported_paragraph_ratio", 0.0),
        evidence.get("average_evidence_confidence", 0.0),
    ]

    overall_quality_score = sum(score_components) / len(score_components) if score_components else 0.0

    return {
        "overall_quality_score": overall_quality_score,
        "warnings": warnings,
        "recommendation": (
            "ready_for_user_review"
            if overall_quality_score >= 0.75 and not warnings
            else "needs_user_review"
        ),
    }
```

## 7. Main evaluation function

```python
def evaluate_review_run(
    db: Session,
    *,
    review_run: ReviewRun,
    include_llm_judge: bool = False,
    judge_result: dict | None = None,
) -> ReviewEvaluationRun:
    start = time.time()

    evidence_items = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .order_by(ReviewEvidence.id.asc())
        .all()
    )

    section_drafts = (
        db.query(ReviewSectionDraft)
        .filter(ReviewSectionDraft.review_run_id == review_run.id)
        .order_by(ReviewSectionDraft.section_order.asc())
        .all()
    )

    metrics = {
        "citation": compute_citation_metrics(review_run, evidence_items),
        "verification": compute_verification_metrics(section_drafts),
        "structure": compute_structure_metrics(review_run, section_drafts),
        "evidence": compute_evidence_card_metrics(evidence_items),
    }

    if judge_result:
        metrics["llm_judge"] = judge_result

    summary = build_quality_summary(metrics)
    warnings = summary.get("warnings", [])

    evaluation = ReviewEvaluationRun(
        review_run_id=review_run.id,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        evaluator_version="review_eval_v1",
        include_llm_judge=include_llm_judge,
        status="completed",
        summary_json=safe_json_dumps(summary),
        metrics_json=safe_json_dumps(metrics),
        judge_json=safe_json_dumps(judge_result or {}),
        warnings_json=safe_json_dumps(warnings),
        created_at=datetime.utcnow(),
        latency_ms=int((time.time() - start) * 1000),
    )
    db.add(evaluation)
    db.flush()

    save_metric_rows(db, evaluation, metrics, summary)

    db.commit()
    db.refresh(evaluation)
    return evaluation
```

## 8. Save metric rows

```python
def save_metric_rows(db: Session, evaluation: ReviewEvaluationRun, metrics: dict, summary: dict) -> None:
    flat_metrics = {
        "overall_quality_score": summary.get("overall_quality_score", 0.0),
        "citation_validity": metrics["citation"].get("citation_validity", 0.0),
        "evidence_coverage": metrics["citation"].get("evidence_coverage", 0.0),
        "average_supported_paragraph_ratio": metrics["verification"].get("average_supported_paragraph_ratio", 0.0),
        "unsupported_issue_rate": metrics["verification"].get("unsupported_issue_rate", 0.0),
        "average_evidence_confidence": metrics["evidence"].get("average_evidence_confidence", 0.0),
        "review_word_count": float(metrics["structure"].get("review_word_count", 0)),
    }

    for name, value in flat_metrics.items():
        row = ReviewMetric(
            evaluation_run_id=evaluation.id,
            review_run_id=evaluation.review_run_id,
            user_id=evaluation.user_id,
            topic_id=evaluation.topic_id,
            metric_name=name,
            metric_value=float(value or 0.0),
            metric_json=safe_json_dumps({"value": value}),
        )
        db.add(row)
```

---

# Task F — Add Optional GPT-4o-mini Judge

## New file

```text
src/research_rag/services/review_llm_judge.py
```

Purpose:

```text
Use GPT-4o-mini to provide a low-cost qualitative judge score.
This should be optional and disabled by default.
```

Implementation:

```python
from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ReviewEvidence, ReviewRun, ReviewSectionDraft
from ..settings import settings
from .review_utils import safe_json_dumps, safe_json_loads, truncate_text
from .search_tracing import log_llm_trace


def judge_review_quality(db: Session, *, review_run: ReviewRun) -> dict:
    evidence_items = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .order_by(ReviewEvidence.id.asc())
        .all()
    )

    section_drafts = (
        db.query(ReviewSectionDraft)
        .filter(ReviewSectionDraft.review_run_id == review_run.id)
        .order_by(ReviewSectionDraft.section_order.asc())
        .all()
    )

    evidence_summary = []
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        evidence_summary.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "method": data.get("method", ""),
                "main_findings": data.get("main_findings", []),
                "limitations": data.get("limitations", []),
            }
        )

    section_summary = []
    for section in section_drafts:
        section_summary.append(
            {
                "title": section.title,
                "status": section.status,
                "verification": safe_json_loads(section.verification_json, {}),
            }
        )

    system_prompt = (
        "You are evaluating an AI-generated academic literature review. "
        "Use the provided review text, evidence summary, and verification summary. "
        "Return one valid JSON object only. Be conservative."
    )

    user_text = (
        "Evaluate the generated literature review on a 1-5 scale for each criterion.\n\n"
        "Criteria:\n"
        "- structure\n"
        "- evidence_grounding\n"
        "- citation_quality\n"
        "- synthesis_depth\n"
        "- academic_style\n"
        "- usefulness_for_user\n\n"
        "Return JSON schema:\n"
        "{\n"
        '  "scores": {\n'
        '    "structure": 1,\n'
        '    "evidence_grounding": 1,\n'
        '    "citation_quality": 1,\n'
        '    "synthesis_depth": 1,\n'
        '    "academic_style": 1,\n'
        '    "usefulness_for_user": 1\n'
        "  },\n"
        '  "overall_score": 1,\n'
        '  "strengths": ["string"],\n'
        '  "weaknesses": ["string"],\n'
        '  "recommended_fixes": ["string"]\n'
        "}\n\n"
        f"Review text:\n{truncate_text(review_run.final_review, settings.review_evaluation_max_review_chars)}\n\n"
        f"Evidence summary:\n{safe_json_dumps(evidence_summary)}\n\n"
        f"Section verification summary:\n{safe_json_dumps(section_summary)}"
    )

    output, usage = chat_json(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.review_judge_model,
        temperature=settings.review_judge_temperature,
    )

    if not output:
        output = {
            "scores": {},
            "overall_score": 0,
            "strengths": [],
            "weaknesses": [],
            "recommended_fixes": ["LLM judge failed to return valid JSON."],
        }

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        review_run_id=review_run.id,
        stage="review_llm_judge",
        model=usage.get("model", settings.review_judge_model),
        input_data={
            "review_run_id": review_run.id,
            "evidence_count": len(evidence_items),
            "section_count": len(section_drafts),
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

# Task G — Add Human Feedback Service

## New file

```text
src/research_rag/services/review_feedback.py
```

Implementation:

```python
from __future__ import annotations

from ..models import ReviewHumanFeedback, ReviewRun
from .review_utils import safe_json_dumps, safe_json_loads


VALID_ISSUE_TAGS = {
    "unsupported_claim",
    "missing_citation",
    "weak_structure",
    "too_generic",
    "too_verbose",
    "missing_key_paper",
    "wrong_method_description",
    "poor_academic_style",
}


def _validate_rating(value: int | None) -> int | None:
    if value is None:
        return None
    value = int(value)
    if value < 1 or value > 5:
        raise ValueError("Ratings must be between 1 and 5.")
    return value


def save_review_feedback(
    db,
    *,
    review_run: ReviewRun,
    user_id: int,
    evaluation_run_id: int | None = None,
    rating_overall: int | None = None,
    rating_structure: int | None = None,
    rating_evidence: int | None = None,
    rating_writing: int | None = None,
    rating_citation_quality: int | None = None,
    accepted: bool | None = None,
    edited: bool = False,
    feedback_text: str = "",
    edited_review: str = "",
    issue_tags: list[str] | None = None,
) -> ReviewHumanFeedback:
    issue_tags = issue_tags or []
    clean_tags = [tag for tag in issue_tags if tag in VALID_ISSUE_TAGS]

    row = ReviewHumanFeedback(
        review_run_id=review_run.id,
        evaluation_run_id=evaluation_run_id,
        user_id=user_id,
        topic_id=review_run.topic_id,
        rating_overall=_validate_rating(rating_overall),
        rating_structure=_validate_rating(rating_structure),
        rating_evidence=_validate_rating(rating_evidence),
        rating_writing=_validate_rating(rating_writing),
        rating_citation_quality=_validate_rating(rating_citation_quality),
        accepted=accepted,
        edited=bool(edited),
        feedback_text=feedback_text or "",
        edited_review=edited_review or "",
        issue_tags_json=safe_json_dumps(clean_tags),
    )

    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def serialize_review_feedback(row: ReviewHumanFeedback) -> dict:
    return {
        "id": row.id,
        "review_run_id": row.review_run_id,
        "evaluation_run_id": row.evaluation_run_id,
        "rating_overall": row.rating_overall,
        "rating_structure": row.rating_structure,
        "rating_evidence": row.rating_evidence,
        "rating_writing": row.rating_writing,
        "rating_citation_quality": row.rating_citation_quality,
        "accepted": row.accepted,
        "edited": row.edited,
        "feedback_text": row.feedback_text,
        "edited_review": row.edited_review,
        "issue_tags": safe_json_loads(row.issue_tags_json, []),
        "created_at": row.created_at,
    }
```

---

# Task H — Add Evaluation APIs

## File

```text
src/research_rag/api.py
```

Import models:

```python
ReviewEvaluationRun,
ReviewHumanFeedback,
ReviewMetric,
```

Import schemas:

```python
ReviewEvaluationRequest,
ReviewEvaluationResponse,
ReviewMetricResponse,
ReviewHumanFeedbackRequest,
ReviewHumanFeedbackResponse,
```

Import services:

```python
from .services.review_evaluation import evaluate_review_run
from .services.review_feedback import save_review_feedback, serialize_review_feedback
from .services.review_llm_judge import judge_review_quality
```

## 1. Evaluate review run

```python
@app.post("/review-runs/{review_run_id}/evaluate", response_model=ReviewEvaluationResponse)
def evaluate_review_run_endpoint(
    review_run_id: int,
    payload: ReviewEvaluationRequest,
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

    if run.status != "completed" or not run.final_review:
        raise HTTPException(status_code=400, detail="Only completed review runs can be evaluated")

    if not payload.force:
        existing = (
            db.query(ReviewEvaluationRun)
            .filter(ReviewEvaluationRun.review_run_id == run.id)
            .order_by(ReviewEvaluationRun.created_at.desc())
            .first()
        )
        if existing:
            return _serialize_evaluation_response(db, existing)

    judge_result = None
    include_judge = bool(payload.include_llm_judge and settings.review_enable_llm_judge)
    if include_judge:
        judge_result = judge_review_quality(db, review_run=run)

    evaluation = evaluate_review_run(
        db,
        review_run=run,
        include_llm_judge=include_judge,
        judge_result=judge_result,
    )

    return _serialize_evaluation_response(db, evaluation)
```

## 2. Get latest evaluation

```python
@app.get("/review-runs/{review_run_id}/evaluation", response_model=ReviewEvaluationResponse)
def get_review_run_evaluation(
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

    evaluation = (
        db.query(ReviewEvaluationRun)
        .filter(ReviewEvaluationRun.review_run_id == run.id)
        .order_by(ReviewEvaluationRun.created_at.desc())
        .first()
    )
    if not evaluation:
        raise HTTPException(status_code=404, detail="Evaluation not found")

    return _serialize_evaluation_response(db, evaluation)
```

## 3. Save human feedback

```python
@app.post("/review-runs/{review_run_id}/feedback", response_model=ReviewHumanFeedbackResponse)
def save_review_feedback_endpoint(
    review_run_id: int,
    payload: ReviewHumanFeedbackRequest,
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

    if payload.evaluation_run_id:
        evaluation = (
            db.query(ReviewEvaluationRun)
            .filter(
                ReviewEvaluationRun.id == payload.evaluation_run_id,
                ReviewEvaluationRun.review_run_id == run.id,
                ReviewEvaluationRun.user_id == current_user.id,
            )
            .first()
        )
        if not evaluation:
            raise HTTPException(status_code=404, detail="Evaluation not found")

    try:
        feedback = save_review_feedback(
            db,
            review_run=run,
            user_id=current_user.id,
            evaluation_run_id=payload.evaluation_run_id,
            rating_overall=payload.rating_overall,
            rating_structure=payload.rating_structure,
            rating_evidence=payload.rating_evidence,
            rating_writing=payload.rating_writing,
            rating_citation_quality=payload.rating_citation_quality,
            accepted=payload.accepted,
            edited=payload.edited,
            feedback_text=payload.feedback_text,
            edited_review=payload.edited_review,
            issue_tags=payload.issue_tags,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return ReviewHumanFeedbackResponse(**serialize_review_feedback(feedback))
```

## 4. Serializer helper

```python
def _serialize_evaluation_response(db: Session, evaluation: ReviewEvaluationRun) -> ReviewEvaluationResponse:
    metric_rows = (
        db.query(ReviewMetric)
        .filter(ReviewMetric.evaluation_run_id == evaluation.id)
        .order_by(ReviewMetric.metric_name.asc())
        .all()
    )

    metric_items = [
        ReviewMetricResponse(
            metric_name=row.metric_name,
            metric_value=row.metric_value,
            metric=safe_json_loads(row.metric_json, {}),
        )
        for row in metric_rows
    ]

    return ReviewEvaluationResponse(
        id=evaluation.id,
        review_run_id=evaluation.review_run_id,
        status=evaluation.status,
        evaluator_version=evaluation.evaluator_version,
        include_llm_judge=evaluation.include_llm_judge,
        summary=safe_json_loads(evaluation.summary_json, {}),
        metrics=safe_json_loads(evaluation.metrics_json, {}),
        judge=safe_json_loads(evaluation.judge_json, {}),
        warnings=safe_json_loads(evaluation.warnings_json, []),
        metric_items=metric_items,
        created_at=evaluation.created_at,
        latency_ms=evaluation.latency_ms,
    )
```

---

# Task I — Frontend Quality Panel

## File

```text
web/src/App.jsx
```

Add state:

```javascript
const [selectedReviewEvaluation, setSelectedReviewEvaluation] = useState(null);
const [isEvaluatingReview, setIsEvaluatingReview] = useState(false);
const [reviewFeedback, setReviewFeedback] = useState({
  rating_overall: 4,
  rating_structure: 4,
  rating_evidence: 4,
  rating_writing: 4,
  rating_citation_quality: 4,
  accepted: null,
  edited: false,
  feedback_text: "",
  issue_tags: [],
});
```

Add evaluation function:

```javascript
async function evaluateSelectedReviewRun(includeLlmJudge = false) {
  if (!selectedReviewRun?.id) return;

  setIsEvaluatingReview(true);
  try {
    const data = await apiPost(`/review-runs/${selectedReviewRun.id}/evaluate`, {
      include_llm_judge: includeLlmJudge,
      force: false,
    });
    setSelectedReviewEvaluation(data);
  } finally {
    setIsEvaluatingReview(false);
  }
}
```

Add feedback function:

```javascript
async function submitReviewFeedback() {
  if (!selectedReviewRun?.id) return;

  await apiPost(`/review-runs/${selectedReviewRun.id}/feedback`, {
    ...reviewFeedback,
    evaluation_run_id: selectedReviewEvaluation?.id || null,
  });
}
```

Add UI:

```jsx
<section className="review-quality-panel">
  <h3>Review Quality</h3>

  <button onClick={() => evaluateSelectedReviewRun(false)} disabled={isEvaluatingReview}>
    Run Free Evaluation
  </button>

  <button onClick={() => evaluateSelectedReviewRun(true)} disabled={isEvaluatingReview}>
    Run Optional LLM Judge
  </button>

  {selectedReviewEvaluation && (
    <>
      <h4>Summary</h4>
      <pre>{JSON.stringify(selectedReviewEvaluation.summary, null, 2)}</pre>

      <h4>Metrics</h4>
      <pre>{JSON.stringify(selectedReviewEvaluation.metrics, null, 2)}</pre>

      <h4>Warnings</h4>
      <ul>
        {(selectedReviewEvaluation.warnings || []).map((w, i) => (
          <li key={i}>{w}</li>
        ))}
      </ul>
    </>
  )}

  <h4>Human Feedback</h4>
  <label>
    Overall rating
    <input
      type="number"
      min="1"
      max="5"
      value={reviewFeedback.rating_overall}
      onChange={(e) => setReviewFeedback({ ...reviewFeedback, rating_overall: Number(e.target.value) })}
    />
  </label>

  <textarea
    value={reviewFeedback.feedback_text}
    onChange={(e) => setReviewFeedback({ ...reviewFeedback, feedback_text: e.target.value })}
    placeholder="What should be improved?"
  />

  <button onClick={submitReviewFeedback}>Submit Feedback</button>
</section>
```

Keep UI simple. Do not build a full annotation tool yet.

---

# Task J — Optional Baseline Comparison

If easy, add a comparison utility.

In `review_evaluation.py`:

```python
def compare_review_runs(db: Session, *, run_a: ReviewRun, run_b: ReviewRun) -> dict:
    eval_a = (
        db.query(ReviewEvaluationRun)
        .filter(ReviewEvaluationRun.review_run_id == run_a.id)
        .order_by(ReviewEvaluationRun.created_at.desc())
        .first()
    )
    eval_b = (
        db.query(ReviewEvaluationRun)
        .filter(ReviewEvaluationRun.review_run_id == run_b.id)
        .order_by(ReviewEvaluationRun.created_at.desc())
        .first()
    )

    if not eval_a or not eval_b:
        return {"error": "Both review runs must be evaluated before comparison."}

    metrics_a = safe_json_loads(eval_a.metrics_json, {})
    metrics_b = safe_json_loads(eval_b.metrics_json, {})

    return {
        "run_a": run_a.id,
        "run_b": run_b.id,
        "overall_quality_score_delta": (
            safe_json_loads(eval_b.summary_json, {}).get("overall_quality_score", 0.0)
            - safe_json_loads(eval_a.summary_json, {}).get("overall_quality_score", 0.0)
        ),
        "evidence_coverage_delta": (
            metrics_b.get("citation", {}).get("evidence_coverage", 0.0)
            - metrics_a.get("citation", {}).get("evidence_coverage", 0.0)
        ),
        "supported_paragraph_ratio_delta": (
            metrics_b.get("verification", {}).get("average_supported_paragraph_ratio", 0.0)
            - metrics_a.get("verification", {}).get("average_supported_paragraph_ratio", 0.0)
        ),
    }
```

Endpoint can be added later:

```text
GET /review-runs/compare?run_a=1&run_b=2
```

This is optional for Phase 7.

---

# Task K — Tests

## New file

```text
tests/test_review_evaluation.py
```

Required tests:

```text
1. test_extract_paper_citations
2. test_evaluate_review_run_computes_citation_metrics
3. test_evaluate_review_run_computes_verification_metrics
4. test_evaluate_review_run_saves_metric_rows
5. test_review_evaluation_endpoint_requires_completed_run
6. test_other_user_cannot_evaluate_review_run
7. test_optional_llm_judge_is_mocked_and_saved
```

Example:

```python
def test_extract_paper_citations():
    text = "This claim is supported [1]. Another is supported [2; 3]."
    citations = extract_paper_citations(text)
    assert len(citations) == 2
    assert citations[0]["paper_ids"] == [1]
    assert citations[1]["paper_ids"] == [2, 3]
```

Example endpoint test:

```python
def test_evaluate_review_run_computes_citation_metrics(client, db_session):
    # Arrange completed ReviewRun with final_review containing [paper_id].
    # Arrange ReviewEvidence with matching paper_id.
    response = client.post(
        f"/review-runs/{run.id}/evaluate",
        json={"include_llm_judge": False},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["metrics"]["citation"]["citation_validity"] == 1.0
    assert data["metrics"]["citation"]["evidence_coverage"] > 0
```

## New file

```text
tests/test_review_feedback.py
```

Required tests:

```text
1. test_save_review_feedback
2. test_feedback_rating_must_be_between_1_and_5
3. test_feedback_issue_tags_are_sanitized
4. test_other_user_cannot_feedback_review_run
```

Example:

```python
def test_save_review_feedback(client, db_session):
    response = client.post(
        f"/review-runs/{run.id}/feedback",
        json={
            "rating_overall": 5,
            "rating_structure": 4,
            "rating_evidence": 4,
            "rating_writing": 5,
            "rating_citation_quality": 4,
            "accepted": True,
            "feedback_text": "Useful review.",
            "issue_tags": [],
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["rating_overall"] == 5
    assert data["accepted"] is True
```

---

# Task L — Metric Definitions

Use these metric names consistently:

```text
overall_quality_score
citation_validity
evidence_coverage
average_supported_paragraph_ratio
unsupported_issue_rate
average_evidence_confidence
review_word_count
section_count
needs_review_section_count
```

Definitions:

```text
citation_validity:
valid citation markers / all citation markers

evidence_coverage:
number of evidence papers cited / total evidence papers

average_supported_paragraph_ratio:
mean verifier-supported paragraph ratio across sections

unsupported_issue_rate:
unsupported issues / all verifier issues

average_evidence_confidence:
mean confidence of EvidenceCards

overall_quality_score:
mean of citation_validity, evidence_coverage,
average_supported_paragraph_ratio, and average_evidence_confidence
```

---

# Task M — Cost Controls

Phase 7 should be mostly free.

Controls:

```text
1. Deterministic metrics must not call GPT.
2. LLM judge is optional and disabled by default.
3. LLM judge uses GPT-4o-mini only.
4. LLM judge truncates long reviews.
5. Do not run LLM judge automatically after every generation unless enabled.
6. Evaluation endpoint reuses latest evaluation unless force=true.
```

---

# Task N — Acceptance Criteria

Phase 7 is complete when:

```text
[ ] ReviewEvaluationRun model/table exists.
[ ] ReviewMetric model/table exists.
[ ] ReviewHumanFeedback model/table exists.
[ ] POST /review-runs/{id}/evaluate works.
[ ] GET /review-runs/{id}/evaluation works.
[ ] POST /review-runs/{id}/feedback works.
[ ] Deterministic evaluation computes citation metrics.
[ ] Deterministic evaluation computes verification metrics.
[ ] Deterministic evaluation computes evidence confidence metrics.
[ ] Deterministic evaluation computes structure metrics.
[ ] Evaluation saves ReviewMetric rows.
[ ] Optional LLM judge is disabled by default.
[ ] Optional LLM judge can be mocked in tests.
[ ] Human feedback validates ratings.
[ ] Other users cannot evaluate or give feedback for another user's review run.
[ ] Frontend shows quality panel.
[ ] Frontend can submit human feedback.
[ ] Cleanup/delete removes evaluation and feedback rows.
[ ] Tests pass without real OpenAI calls.
```

Run:

```bash
pip install -r requirements.txt
pytest -q tests/test_review_evaluation.py \
          tests/test_review_feedback.py \
          tests/test_review_storm_lite_expansion.py \
          tests/test_review_plan_approval.py \
          tests/test_review_cost_optimization.py \
          tests/test_literature_review_v2_sections.py \
          tests/test_review_history_and_traces.py
```

---

# Suggested API Flow

## 1. Evaluate a completed review

```http
POST /review-runs/42/evaluate
```

Request:

```json
{
  "include_llm_judge": false,
  "force": false
}
```

Response:

```json
{
  "id": 7,
  "review_run_id": 42,
  "status": "completed",
  "evaluator_version": "review_eval_v1",
  "include_llm_judge": false,
  "summary": {
    "overall_quality_score": 0.84,
    "recommendation": "ready_for_user_review",
    "warnings": []
  },
  "metrics": {
    "citation": {
      "citation_validity": 1.0,
      "evidence_coverage": 0.75
    },
    "verification": {
      "average_supported_paragraph_ratio": 0.91,
      "unsupported_issue_count": 1
    },
    "evidence": {
      "average_evidence_confidence": 0.86
    },
    "structure": {
      "review_word_count": 1280,
      "section_count": 4
    }
  },
  "warnings": [],
  "metric_items": []
}
```

## 2. Submit human feedback

```http
POST /review-runs/42/feedback
```

Request:

```json
{
  "evaluation_run_id": 7,
  "rating_overall": 4,
  "rating_structure": 5,
  "rating_evidence": 4,
  "rating_writing": 4,
  "rating_citation_quality": 4,
  "accepted": true,
  "edited": false,
  "feedback_text": "The review is useful, but the limitations section could be deeper.",
  "issue_tags": ["weak_structure"]
}
```

---

# Phase 7 Summary

After Phase 7, the project should support:

```text
completed review
→ automatic deterministic evaluation
→ optional GPT-4o-mini judge
→ quality metrics
→ human feedback
→ review-quality history
→ baseline comparison foundation
```

This phase makes the literature-review feature measurable, auditable, and ready for systematic improvement.
