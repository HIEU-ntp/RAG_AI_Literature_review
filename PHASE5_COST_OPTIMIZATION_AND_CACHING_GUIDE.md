# Phase 5 Guide — Cost Optimization, Caching, Selective Extraction, and Budget Controls

This guide is for an AI coding agent/Cursor to upgrade the `research_rag` project after Phase 1–4.

Previous phases should already provide:

```text
Phase 1: saved papers → EvidenceCards → evidence-grounded review
Phase 2: EvidenceCards → section plan → section-wise writing → paragraph-level verification
Phase 3: review history → trace viewer → token/cost tracking
Phase 4: prepare plan → user edits/approves plan → generate from approved plan
```

Phase 5 focuses on making the literature-review pipeline **cheaper, faster, and more reusable**. The goal is not to improve the writing algorithm itself, but to reduce unnecessary GPT calls, repeated retrieval, repeated extraction, and uncontrolled token usage.

---

## 1. Phase 5 Goal

Current v2 pipeline may repeatedly do redundant work:

```text
Every review generation
→ retrieve chunks again
→ extract EvidenceCards again
→ plan again
→ synthesize sections again
→ verify sections again
```

Phase 5 should optimize this into:

```text
review request
→ normalize budget settings
→ rank saved papers
→ assign extraction tier
→ reuse cached EvidenceCards when possible
→ extract only missing/changed cards
→ generate/approve plan
→ synthesize and verify using existing evidence
→ aggregate cost and cache metrics
```

Core principle:

> Spend GPT-4o-mini tokens only on papers and sections that materially improve the review.

---

## 2. Phase 5 Scope

### Must implement

```text
1. Add configurable review budget settings.
2. Add extraction tiers:
   - full
   - short
   - metadata_only
   - skipped
3. Add selective extraction based on relevance_score and max_papers.
4. Add reusable EvidenceCard cache.
5. Add source_hash + prompt_version + extraction_tier cache keys.
6. Add pre-run cost estimation.
7. Add cost guardrails before generation.
8. Add cache/cost metrics to ReviewRun responses.
9. Add basic frontend budget controls.
10. Add tests for caching, selective extraction, and budget limits.
```

### Must not implement yet

```text
- OpenAI Batch API
- async background workers
- self-hosted model routing
- STORM-lite gap retrieval
- active learning / human feedback training
```

---

## 3. Target Pipeline

```mermaid
flowchart TD
    A[Prepare review request] --> B[Load saved papers]
    B --> C[Normalize budget config]
    C --> D[Rank papers by relevance_score]
    D --> E[Assign extraction tier]
    E --> F{Cached EvidenceCard exists?}
    F -->|Yes| G[Reuse cache]
    F -->|No| H[Extract using tier-specific prompt]
    H --> I[Save to cache + ReviewEvidence]
    G --> J[Create ReviewEvidence for current ReviewRun]
    I --> J
    J --> K[Build plan using selected evidence only]
    K --> L[Return plan + cache + cost estimate]
```

---

## 4. Files to Modify or Add

### Modify

```text
src/research_rag/models.py
src/research_rag/schemas.py
src/research_rag/settings.py
src/research_rag/api.py
src/research_rag/services/review_extraction.py
src/research_rag/services/literature_review_v2.py
src/research_rag/services/review_costing.py
src/research_rag/services/review_serialization.py
web/src/App.jsx
```

### Add

```text
src/research_rag/services/review_budgeting.py
src/research_rag/services/review_cache.py
tests/test_review_cost_optimization.py
```

---

# Task A — Add Review Budget Settings

## File

```text
src/research_rag/settings.py
```

Add:

```python
review_default_max_papers: int = 20
review_hard_max_papers: int = 50

review_default_max_sections: int = 5
review_hard_max_sections: int = 6

review_default_chunk_k_per_paper: int = 3
review_hard_chunk_k_per_paper: int = 5

review_full_extraction_threshold: float = 0.75
review_short_extraction_threshold: float = 0.45

review_enable_evidence_cache: bool = True
review_cache_prompt_version: str = "evidence_card_v2"

review_max_estimated_cost_usd: float = 0.10
review_warn_estimated_cost_usd: float = 0.03
```

Update `.env.example`:

```text
REVIEW_DEFAULT_MAX_PAPERS=20
REVIEW_HARD_MAX_PAPERS=50
REVIEW_DEFAULT_MAX_SECTIONS=5
REVIEW_HARD_MAX_SECTIONS=6
REVIEW_DEFAULT_CHUNK_K_PER_PAPER=3
REVIEW_HARD_CHUNK_K_PER_PAPER=5
REVIEW_FULL_EXTRACTION_THRESHOLD=0.75
REVIEW_SHORT_EXTRACTION_THRESHOLD=0.45
REVIEW_ENABLE_EVIDENCE_CACHE=true
REVIEW_CACHE_PROMPT_VERSION=evidence_card_v2
REVIEW_MAX_ESTIMATED_COST_USD=0.10
REVIEW_WARN_ESTIMATED_COST_USD=0.03
```

---

# Task B — Extend Request/Response Schemas with Budget Controls

## File

```text
src/research_rag/schemas.py
```

Add:

```python
class ReviewBudgetConfig(BaseModel):
    max_papers: int | None = None
    max_sections: int | None = None
    chunk_k_per_paper: int | None = None

    full_extraction_threshold: float | None = None
    short_extraction_threshold: float | None = None

    enable_cache: bool = True
    force_refresh_evidence: bool = False
    include_metadata_only: bool = True

    enforce_cost_limit: bool = True
    max_estimated_cost_usd: float | None = None
```

Update existing request schemas:

```python
class ReviewPlanPrepareRequest(BaseModel):
    topic_id: int
    mode: str = "evidence_first"
    max_papers: int | None = None
    max_sections: int = 5
    retrieval: ReviewRetrievalConfig = ReviewRetrievalConfig()
    budget: ReviewBudgetConfig = ReviewBudgetConfig()


class LiteratureReviewV2Request(BaseModel):
    topic_id: int
    mode: str = "evidence_first"
    max_papers: int | None = None
    max_sections: int = 5
    save_to_topic: bool = True
    retrieval: ReviewRetrievalConfig = ReviewRetrievalConfig()
    budget: ReviewBudgetConfig = ReviewBudgetConfig()
```

Update responses to include:

```python
budget: dict = {}
cache: dict = {}
cost: dict = {}
```

Example:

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

    budget: dict = {}
    cache: dict = {}
    cost: dict = {}
```

If the project uses strict Pydantic style, replace `{}` and `[]` defaults with `Field(default_factory=...)`.

---

# Task C — Add Reusable Evidence Cache Model

Phase 1 may have reused old `ReviewEvidence` rows as cache. Phase 5 should add a dedicated cache table because `ReviewEvidence` belongs to a specific `ReviewRun`.

## File

```text
src/research_rag/models.py
```

Add:

```python
class ReviewEvidenceCache(Base):
    __tablename__ = "review_evidence_cache"

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int | None] = mapped_column(
        ForeignKey("research_topics.id"), nullable=True, index=True
    )

    paper_id: Mapped[int | None] = mapped_column(ForeignKey("papers.id"), nullable=True, index=True)
    reading_list_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("reading_list_items.id"),
        nullable=True,
        index=True,
    )

    source_hash: Mapped[str] = mapped_column(String(64), index=True)
    prompt_version: Mapped[str] = mapped_column(String(64), index=True)
    extraction_tier: Mapped[str] = mapped_column(String(32), default="full", index=True)

    title: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[str] = mapped_column(String(32), default="")
    authors: Mapped[str] = mapped_column(Text, default="")
    venue: Mapped[str] = mapped_column(String(255), default="")

    evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    source_chunks_json: Mapped[str] = mapped_column(Text, default="[]")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")

    confidence: Mapped[float] = mapped_column(Float, default=0.0)

    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "paper_id",
            "source_hash",
            "prompt_version",
            "extraction_tier",
            name="uq_review_evidence_cache_user_paper_hash_version_tier",
        ),
    )
```

Notes:

```text
- user_id is part of the key because relevance summary and topic context may differ per user.
- extraction_tier is part of the key because full/short/metadata_only are different artifacts.
- source_hash must include content + prompt_version + extraction_tier.
```

---

# Task D — Update Cleanup Logic for Cache

## File

```text
src/research_rag/api.py
```

Import:

```python
ReviewEvidenceCache
```

In `admin_delete_user`, before deleting `User`, add:

```python
db.query(ReviewEvidenceCache).filter(
    ReviewEvidenceCache.user_id == user.id
).delete(synchronize_session=False)
```

In `/admin/cleanup`, before deleting users:

```python
db.execute(
    text("DELETE FROM review_evidence_cache WHERE user_id != :uid"),
    params,
)
```

In `delete_topic`, either delete topic-specific cache:

```python
db.query(ReviewEvidenceCache).filter(
    ReviewEvidenceCache.topic_id == topic_id
).delete(synchronize_session=False)
```

or keep cache for reuse. For privacy and simplicity, delete cache tied to the topic.

---

# Task E — Add Review Budgeting Service

## New file

```text
src/research_rag/services/review_budgeting.py
```

Purpose:

```text
Normalize budget input, rank papers, assign extraction tiers, and estimate cost before generation.
```

Content:

```python
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..models import ReadingListItem
from ..settings import settings


@dataclass
class NormalizedReviewBudget:
    max_papers: int
    max_sections: int
    chunk_k_per_paper: int
    full_extraction_threshold: float
    short_extraction_threshold: float
    enable_cache: bool
    force_refresh_evidence: bool
    include_metadata_only: bool
    enforce_cost_limit: bool
    max_estimated_cost_usd: float


def normalize_review_budget(
    *,
    request_budget: Any | None = None,
    max_papers: int | None = None,
    max_sections: int | None = None,
    chunk_k_per_paper: int | None = None,
) -> NormalizedReviewBudget:
    request_budget = request_budget or object()

    resolved_max_papers = (
        getattr(request_budget, "max_papers", None)
        or max_papers
        or settings.review_default_max_papers
    )
    resolved_max_papers = max(1, min(int(resolved_max_papers), settings.review_hard_max_papers))

    resolved_max_sections = (
        getattr(request_budget, "max_sections", None)
        or max_sections
        or settings.review_default_max_sections
    )
    resolved_max_sections = max(1, min(int(resolved_max_sections), settings.review_hard_max_sections))

    resolved_chunk_k = (
        getattr(request_budget, "chunk_k_per_paper", None)
        or chunk_k_per_paper
        or settings.review_default_chunk_k_per_paper
    )
    resolved_chunk_k = max(1, min(int(resolved_chunk_k), settings.review_hard_chunk_k_per_paper))

    return NormalizedReviewBudget(
        max_papers=resolved_max_papers,
        max_sections=resolved_max_sections,
        chunk_k_per_paper=resolved_chunk_k,
        full_extraction_threshold=(
            getattr(request_budget, "full_extraction_threshold", None)
            or settings.review_full_extraction_threshold
        ),
        short_extraction_threshold=(
            getattr(request_budget, "short_extraction_threshold", None)
            or settings.review_short_extraction_threshold
        ),
        enable_cache=bool(getattr(request_budget, "enable_cache", settings.review_enable_evidence_cache)),
        force_refresh_evidence=bool(getattr(request_budget, "force_refresh_evidence", False)),
        include_metadata_only=bool(getattr(request_budget, "include_metadata_only", True)),
        enforce_cost_limit=bool(getattr(request_budget, "enforce_cost_limit", True)),
        max_estimated_cost_usd=(
            getattr(request_budget, "max_estimated_cost_usd", None)
            or settings.review_max_estimated_cost_usd
        ),
    )


def rank_reading_list_items(items: list[ReadingListItem]) -> list[ReadingListItem]:
    def sort_key(item: ReadingListItem):
        relevance = float(item.relevance_score or 0.0)
        created = item.created_at or 0
        return (relevance, created)

    return sorted(items, key=sort_key, reverse=True)


def assign_extraction_tier(
    *,
    item: ReadingListItem,
    budget: NormalizedReviewBudget,
) -> str:
    relevance = float(item.relevance_score or 0.0)

    if relevance >= budget.full_extraction_threshold:
        return "full"

    if relevance >= budget.short_extraction_threshold:
        return "short"

    if budget.include_metadata_only:
        return "metadata_only"

    return "skipped"


def select_items_for_review(
    *,
    items: list[ReadingListItem],
    budget: NormalizedReviewBudget,
) -> list[tuple[ReadingListItem, str]]:
    ranked = rank_reading_list_items(items)[: budget.max_papers]

    selected: list[tuple[ReadingListItem, str]] = []
    for item in ranked:
        tier = assign_extraction_tier(item=item, budget=budget)
        if tier != "skipped":
            selected.append((item, tier))

    return selected


def estimate_review_cost_before_generation(
    *,
    selected_items: list[tuple[ReadingListItem, str]],
    max_sections: int,
) -> dict:
    # Rough GPT-4o-mini estimate. Actual cost is computed from LLMTrace after generation.
    tier_input_tokens = {
        "full": 2500,
        "short": 1200,
        "metadata_only": 300,
    }
    tier_output_tokens = {
        "full": 450,
        "short": 180,
        "metadata_only": 80,
    }

    prompt_tokens = 0
    completion_tokens = 0

    for _, tier in selected_items:
        prompt_tokens += tier_input_tokens.get(tier, 1000)
        completion_tokens += tier_output_tokens.get(tier, 200)

    # planning
    prompt_tokens += 2500
    completion_tokens += 800

    # section synthesis
    prompt_tokens += max_sections * 2500
    completion_tokens += max_sections * 700

    # paragraph-level verification
    prompt_tokens += max_sections * 1800
    completion_tokens += max_sections * 300

    estimated_cost_usd = (prompt_tokens / 1_000_000) * 0.15 + (completion_tokens / 1_000_000) * 0.60

    return {
        "estimated_prompt_tokens": prompt_tokens,
        "estimated_completion_tokens": completion_tokens,
        "estimated_total_tokens": prompt_tokens + completion_tokens,
        "estimated_cost_usd": round(estimated_cost_usd, 6),
        "pricing_note": "Rough pre-run estimate for GPT-4o-mini. Actual cost is computed from traces.",
    }
```

---

# Task F — Add Review Cache Service

## New file

```text
src/research_rag/services/review_cache.py
```

Purpose:

```text
Read/write reusable EvidenceCard cache and create per-run ReviewEvidence rows from cache.
```

Content:

```python
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..models import ReadingListItem, ReviewEvidence, ReviewEvidenceCache, ReviewRun


def find_cached_evidence(
    db: Session,
    *,
    user_id: int,
    paper_id: int | None,
    source_hash: str,
    prompt_version: str,
    extraction_tier: str,
) -> ReviewEvidenceCache | None:
    if not paper_id:
        return None

    return (
        db.query(ReviewEvidenceCache)
        .filter(
            ReviewEvidenceCache.user_id == user_id,
            ReviewEvidenceCache.paper_id == paper_id,
            ReviewEvidenceCache.source_hash == source_hash,
            ReviewEvidenceCache.prompt_version == prompt_version,
            ReviewEvidenceCache.extraction_tier == extraction_tier,
        )
        .order_by(ReviewEvidenceCache.created_at.desc())
        .first()
    )


def save_evidence_to_cache(
    db: Session,
    *,
    review_run: ReviewRun,
    item: ReadingListItem,
    source_hash: str,
    prompt_version: str,
    extraction_tier: str,
    evidence_json: str,
    source_chunks_json: str,
    warnings_json: str,
    confidence: float,
) -> ReviewEvidenceCache:
    cache = ReviewEvidenceCache(
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        paper_id=item.paper_id,
        reading_list_item_id=item.id,
        source_hash=source_hash,
        prompt_version=prompt_version,
        extraction_tier=extraction_tier,
        title=item.paper.title,
        year=item.paper.year,
        authors=item.paper.authors,
        venue=item.paper.venue,
        evidence_json=evidence_json,
        source_chunks_json=source_chunks_json,
        warnings_json=warnings_json,
        confidence=confidence,
        hit_count=0,
        created_at=datetime.utcnow(),
    )
    db.add(cache)
    db.flush()
    return cache


def create_review_evidence_from_cache(
    db: Session,
    *,
    review_run: ReviewRun,
    item: ReadingListItem,
    cache: ReviewEvidenceCache,
) -> ReviewEvidence:
    cache.hit_count = int(cache.hit_count or 0) + 1
    cache.last_used_at = datetime.utcnow()
    db.add(cache)

    evidence = ReviewEvidence(
        review_run_id=review_run.id,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        reading_list_item_id=item.id,
        paper_id=item.paper_id,
        prompt_version=cache.prompt_version,
        source_hash=cache.source_hash,
        title=cache.title,
        year=cache.year,
        authors=cache.authors,
        venue=cache.venue,
        evidence_json=cache.evidence_json,
        source_chunks_json=cache.source_chunks_json,
        warnings_json=cache.warnings_json,
        confidence=cache.confidence,
    )
    db.add(evidence)
    db.flush()
    return evidence
```

---

# Task G — Update Evidence Extraction for Tiers and Cache

## File

```text
src/research_rag/services/review_extraction.py
```

## Update signature

```python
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
```

## Import cache helpers

```python
from .review_cache import (
    create_review_evidence_from_cache,
    find_cached_evidence,
    save_evidence_to_cache,
)
```

## Use prompt version from settings

```python
prompt_version = settings.review_cache_prompt_version
```

## Include tier in source payload

Update `build_source_payload` to accept `extraction_tier` and include:

```python
"extraction_tier": extraction_tier,
"prompt_version": prompt_version,
```

## Tier behavior

```python
if extraction_tier == "metadata_only":
    chunks = []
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
```

## Cache lookup before LLM call

```python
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
```

## Metadata-only mode must not call GPT

```python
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
```

## Short extraction prompt

For `short`, use a compact prompt:

```python
if extraction_tier == "short":
    user_text = (
        "Extract a short evidence card for this paper. "
        "Focus only on research_problem, method, one or two main_findings, limitations, "
        "relevance_to_topic, key_terms, and confidence. "
        "Use only the provided abstract/chunks. Return JSON only.

"
        f"Input:
{safe_json_dumps(source_payload)}"
    )
else:
    # existing full extraction prompt
```

## Save successful LLM extraction to cache

After creating `ReviewEvidence`:

```python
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
```

## Update LLMTrace input data

Add:

```python
"extraction_tier": extraction_tier,
"cache_enabled": enable_cache,
"force_refresh_evidence": force_refresh_evidence,
```

---

# Task H — Update Plan Preparation to Use Budgeting

## File

```text
src/research_rag/services/literature_review_v2.py
```

Import:

```python
from .review_budgeting import (
    estimate_review_cost_before_generation,
    normalize_review_budget,
    select_items_for_review,
)
```

Update `prepare_evidence_first_review_plan` signature:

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
    budget_config=None,
) -> dict:
```

Normalize budget:

```python
budget = normalize_review_budget(
    request_budget=budget_config,
    max_papers=max_papers,
    max_sections=max_sections,
    chunk_k_per_paper=chunk_k_per_paper,
)
```

After loading saved papers:

```python
selected_items = select_items_for_review(items=items, budget=budget)
cost_estimate = estimate_review_cost_before_generation(
    selected_items=selected_items,
    max_sections=budget.max_sections,
)

if budget.enforce_cost_limit and cost_estimate["estimated_cost_usd"] > budget.max_estimated_cost_usd:
    raise ValueError(
        f"Estimated review cost ${cost_estimate['estimated_cost_usd']} exceeds limit "
        f"${budget.max_estimated_cost_usd}. Reduce max_papers/max_sections or disable enforce_cost_limit."
    )
```

Replace:

```python
for item in items:
```

with:

```python
tier_counts = {"full": 0, "short": 0, "metadata_only": 0}

for item, extraction_tier in selected_items:
    tier_counts[extraction_tier] = tier_counts.get(extraction_tier, 0) + 1

    evidence, cached = extract_evidence_card(
        db,
        review_run=review_run,
        topic=topic,
        item=item,
        chunk_k=budget.chunk_k_per_paper,
        use_fulltext=use_fulltext,
        use_abstract_fallback=use_abstract_fallback,
        extraction_tier=extraction_tier,
        enable_cache=budget.enable_cache,
        force_refresh_evidence=budget.force_refresh_evidence,
    )
```

Save budget to `request_json`:

```python
"budget": {
    "max_papers": budget.max_papers,
    "max_sections": budget.max_sections,
    "chunk_k_per_paper": budget.chunk_k_per_paper,
    "full_extraction_threshold": budget.full_extraction_threshold,
    "short_extraction_threshold": budget.short_extraction_threshold,
    "enable_cache": budget.enable_cache,
    "force_refresh_evidence": budget.force_refresh_evidence,
    "include_metadata_only": budget.include_metadata_only,
    "enforce_cost_limit": budget.enforce_cost_limit,
    "max_estimated_cost_usd": budget.max_estimated_cost_usd,
},
"cost_estimate": cost_estimate,
```

Return response additions:

```python
"budget": {...},
"cache": {
    "cached_evidence_count": cached_evidence_count,
    "new_evidence_count": len(evidence_items) - cached_evidence_count,
    "tier_counts": tier_counts,
},
"cost": {
    "pre_run_estimate": cost_estimate,
    "actual": safe_json_loads(review_run.cost_json, {}),
},
```

---

# Task I — Pass Budget Config from API

## File

```text
src/research_rag/api.py
```

In `/review-plan`, pass:

```python
budget_config=payload.budget,
```

to `prepare_evidence_first_review_plan(...)`.

In `/literature-review-v2`, pass:

```python
budget_config=payload.budget,
```

to `build_evidence_first_review(...)`.

Add validation:

```python
if payload.budget.max_papers and payload.budget.max_papers > settings.review_hard_max_papers:
    raise HTTPException(status_code=400, detail=f"max_papers cannot exceed {settings.review_hard_max_papers}")

if payload.budget.max_sections and payload.budget.max_sections > settings.review_hard_max_sections:
    raise HTTPException(status_code=400, detail=f"max_sections cannot exceed {settings.review_hard_max_sections}")
```

---

# Task J — Add Cache Summary Metrics

## File

```text
src/research_rag/services/review_costing.py
```

Add:

```python
def build_cache_summary(
    *,
    evidence_count: int,
    cached_evidence_count: int,
    metadata_only_count: int = 0,
    short_count: int = 0,
    full_count: int = 0,
) -> dict:
    return {
        "evidence_count": evidence_count,
        "cached_evidence_count": cached_evidence_count,
        "new_evidence_count": max(0, evidence_count - cached_evidence_count),
        "cache_hit_rate": cached_evidence_count / evidence_count if evidence_count else 0.0,
        "tier_counts": {
            "full": full_count,
            "short": short_count,
            "metadata_only": metadata_only_count,
        },
    }
```

In `literature_review_v2.py`, store this inside metrics:

```python
metrics["cache"] = build_cache_summary(
    evidence_count=len(evidence_items),
    cached_evidence_count=cached_evidence_count,
    metadata_only_count=tier_counts.get("metadata_only", 0),
    short_count=tier_counts.get("short", 0),
    full_count=tier_counts.get("full", 0),
)
```

---

# Task K — Update Serialization

## File

```text
src/research_rag/services/review_serialization.py
```

Update summary/detail serializers to include:

```python
request = safe_json_loads(run.request_json, {})
metrics = safe_json_loads(run.metrics_json, {})

"budget": request.get("budget", {}),
"cache": metrics.get("cache", {}),
"cost": safe_json_loads(run.cost_json, {}),
```

In detail only, include:

```python
"request": request,
```

---

# Task L — Frontend Budget Controls

## File

```text
web/src/App.jsx
```

Add state:

```javascript
const [reviewBudget, setReviewBudget] = useState({
  max_papers: 20,
  max_sections: 5,
  chunk_k_per_paper: 3,
  enable_cache: true,
  force_refresh_evidence: false,
  include_metadata_only: true,
  enforce_cost_limit: true,
  max_estimated_cost_usd: 0.10,
});
```

Add simple controls:

```jsx
<label>
  Max papers
  <input
    type="number"
    min="1"
    max="50"
    value={reviewBudget.max_papers}
    onChange={(e) => setReviewBudget({ ...reviewBudget, max_papers: Number(e.target.value) })}
  />
</label>

<label>
  Max sections
  <input
    type="number"
    min="1"
    max="6"
    value={reviewBudget.max_sections}
    onChange={(e) => setReviewBudget({ ...reviewBudget, max_sections: Number(e.target.value) })}
  />
</label>

<label>
  Chunks per paper
  <input
    type="number"
    min="1"
    max="5"
    value={reviewBudget.chunk_k_per_paper}
    onChange={(e) => setReviewBudget({ ...reviewBudget, chunk_k_per_paper: Number(e.target.value) })}
  />
</label>

<label>
  <input
    type="checkbox"
    checked={reviewBudget.enable_cache}
    onChange={(e) => setReviewBudget({ ...reviewBudget, enable_cache: e.target.checked })}
  />
  Use evidence cache
</label>

<label>
  <input
    type="checkbox"
    checked={reviewBudget.force_refresh_evidence}
    onChange={(e) => setReviewBudget({ ...reviewBudget, force_refresh_evidence: e.target.checked })}
  />
  Force refresh evidence
</label>
```

Send budget in `/review-plan` and `/literature-review-v2` requests:

```javascript
budget: reviewBudget,
max_papers: reviewBudget.max_papers,
max_sections: reviewBudget.max_sections,
retrieval: {
  chunk_k_per_paper: reviewBudget.chunk_k_per_paper,
  use_fulltext: true,
  use_abstract_fallback: true,
}
```

Display:

```jsx
<h4>Budget</h4>
<pre>{JSON.stringify(data.budget, null, 2)}</pre>

<h4>Cache</h4>
<pre>{JSON.stringify(data.cache, null, 2)}</pre>

<h4>Cost</h4>
<pre>{JSON.stringify(data.cost, null, 2)}</pre>
```

---

# Task M — Tests

## New file

```text
tests/test_review_cost_optimization.py
```

Use existing fixtures and monkeypatch style.

## Test 1 — evidence cache reused on second run

```python
def test_evidence_cache_reused_on_second_review_run(client, db_session, monkeypatch):
    first = client.post(
        "/review-plan",
        json={
            "topic_id": topic.id,
            "mode": "evidence_first",
            "budget": {"enable_cache": True, "force_refresh_evidence": False},
            "retrieval": {"chunk_k_per_paper": 1},
        },
    )
    assert first.status_code == 200
    assert first.json()["cached_evidence_count"] == 0

    second = client.post(
        "/review-plan",
        json={
            "topic_id": topic.id,
            "mode": "evidence_first",
            "budget": {"enable_cache": True, "force_refresh_evidence": False},
            "retrieval": {"chunk_k_per_paper": 1},
        },
    )
    assert second.status_code == 200
    assert second.json()["cached_evidence_count"] >= 1
```

## Test 2 — force refresh bypasses cache

```python
def test_force_refresh_evidence_bypasses_cache(client, db_session, monkeypatch):
    response = client.post(
        "/review-plan",
        json={
            "topic_id": topic.id,
            "mode": "evidence_first",
            "budget": {
                "enable_cache": True,
                "force_refresh_evidence": True,
            },
            "retrieval": {"chunk_k_per_paper": 1},
        },
    )

    assert response.status_code == 200
    assert response.json()["cached_evidence_count"] == 0
```

## Test 3 — max_papers limits evidence count

```python
def test_review_budget_max_papers_limits_evidence_count(client, db_session, monkeypatch):
    response = client.post(
        "/review-plan",
        json={
            "topic_id": topic.id,
            "mode": "evidence_first",
            "budget": {"max_papers": 2},
            "max_papers": 2,
            "retrieval": {"chunk_k_per_paper": 1},
        },
    )

    assert response.status_code == 200
    assert response.json()["evidence_count"] == 2
```

## Test 4 — metadata_only avoids LLM extraction

```python
def test_metadata_only_tier_avoids_llm_extraction(client, db_session, monkeypatch):
    response = client.post(
        "/review-plan",
        json={
            "topic_id": topic.id,
            "mode": "evidence_first",
            "budget": {
                "full_extraction_threshold": 0.75,
                "short_extraction_threshold": 0.45,
                "include_metadata_only": True,
            },
            "retrieval": {"chunk_k_per_paper": 1},
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["metrics"]["cache"]["tier_counts"]["metadata_only"] >= 1
```

## Test 5 — cost limit blocks expensive review

```python
def test_review_cost_limit_blocks_large_review(client, db_session, monkeypatch):
    response = client.post(
        "/review-plan",
        json={
            "topic_id": topic.id,
            "mode": "evidence_first",
            "budget": {
                "max_papers": 50,
                "max_estimated_cost_usd": 0.000001,
                "enforce_cost_limit": True,
            },
            "retrieval": {"chunk_k_per_paper": 5},
        },
    )

    assert response.status_code in {400, 500}
    assert "cost" in response.text.lower() or "exceeds" in response.text.lower()
```

Prefer returning `400` for budget validation errors.

---

# Task N — Extraction Tier Rules

## Full extraction

```text
Use for high-relevance papers.
Extract all EvidenceCard fields.
Use 1–3 chunks.
Include supported_claims.
```

## Short extraction

```text
Use for medium-relevance papers.
Extract only core fields.
Keep output compact.
No long supported_claims list.
```

## Metadata-only

```text
Use for low-relevance papers.
No GPT call.
Use title/abstract/relevance_summary only.
confidence = 0.3.
Add warning: "Metadata-only evidence card."
```

## Skipped

```text
Use only when include_metadata_only=false and paper relevance is low.
Do not create ReviewEvidence.
```

---

# Task O — Acceptance Criteria

Phase 5 is complete when:

```text
[ ] ReviewBudgetConfig schema exists.
[ ] Settings include review budget defaults and hard caps.
[ ] ReviewEvidenceCache model/table exists.
[ ] Evidence extraction supports full, short, metadata_only, skipped.
[ ] Metadata-only tier does not call GPT.
[ ] Evidence cache is reused across review runs.
[ ] force_refresh_evidence bypasses cache.
[ ] max_papers limits selected papers.
[ ] max_sections is capped.
[ ] chunk_k_per_paper is capped.
[ ] Pre-run cost estimate is returned.
[ ] Cost limit can block overly expensive review preparation.
[ ] ReviewRun.request_json stores budget config.
[ ] ReviewRun.metrics_json stores cache summary.
[ ] ReviewRun.cost_json stores trace-based actual cost.
[ ] Frontend exposes budget controls.
[ ] Tests pass without real OpenAI calls.
```

Run:

```bash
pip install -r requirements.txt
pytest -q tests/test_review_cost_optimization.py           tests/test_review_plan_approval.py           tests/test_literature_review_v2.py           tests/test_literature_review_v2_sections.py           tests/test_review_history_and_traces.py
```

---

# Suggested API Request

```json
{
  "topic_id": 7,
  "mode": "evidence_first",
  "max_sections": 5,
  "max_papers": 20,
  "retrieval": {
    "chunk_k_per_paper": 3,
    "use_fulltext": true,
    "use_abstract_fallback": true
  },
  "budget": {
    "max_papers": 20,
    "max_sections": 5,
    "chunk_k_per_paper": 3,
    "full_extraction_threshold": 0.75,
    "short_extraction_threshold": 0.45,
    "enable_cache": true,
    "force_refresh_evidence": false,
    "include_metadata_only": true,
    "enforce_cost_limit": true,
    "max_estimated_cost_usd": 0.10
  }
}
```

---

# Suggested API Response Additions

```json
{
  "budget": {
    "max_papers": 20,
    "max_sections": 5,
    "chunk_k_per_paper": 3,
    "enable_cache": true,
    "force_refresh_evidence": false,
    "max_estimated_cost_usd": 0.10
  },
  "cache": {
    "cached_evidence_count": 8,
    "new_evidence_count": 12,
    "cache_hit_rate": 0.4,
    "tier_counts": {
      "full": 10,
      "short": 6,
      "metadata_only": 4
    }
  },
  "cost": {
    "pre_run_estimate": {
      "estimated_total_tokens": 65000,
      "estimated_cost_usd": 0.015
    },
    "actual": {
      "total_tokens": 59000,
      "estimated_cost_usd": 0.013
    }
  }
}
```

---

# Phase 5 Summary

After Phase 5, the project should support:

```text
budget-aware review generation
→ selective evidence extraction
→ reusable EvidenceCard cache
→ cost estimates before generation
→ actual cost after generation
→ frontend budget controls
```

This makes the GPT-4o-mini literature-review pipeline cheap, predictable, and scalable while preserving the evidence-grounded workflow from previous phases.
