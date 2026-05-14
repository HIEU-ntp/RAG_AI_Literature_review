# Phase 1 Guide — Evidence-first Literature Review Backend

This guide is for an AI coding agent/Cursor to upgrade the current `research_rag` project.

The goal of **Phase 1** is to improve the literature-review generation feature while keeping the implementation simple and low-cost.

Current flow:

```text
saved papers
→ one large prompt
→ literature review draft
```

Phase 1 target flow:

```text
saved papers
→ extract structured EvidenceCards with GPT-4o-mini
→ generate literature review from EvidenceCards
→ save ReviewRun + ReviewEvidence + LLM traces
```

Important: **Do not implement section-by-section writing, claim verification, UI approval, STORM-lite, or multi-round retrieval in Phase 1.** Those belong to later phases.

---

## 1. Phase 1 Scope

### Must implement

```text
1. Keep existing POST /literature-review unchanged.
2. Add POST /literature-review-v2.
3. Add GET /review-runs/{review_run_id}.
4. Add ReviewRun model.
5. Add ReviewEvidence model.
6. Use GPT-4o-mini to extract structured evidence cards from saved papers.
7. Use GPT-4o-mini to generate a literature review from evidence cards.
8. Save ReviewRun, ReviewEvidence, final review, metrics, warnings, and LLM traces.
9. Add tests with mocked LLM calls.
```

### Must not implement yet

```text
- ReviewSectionDraft
- section-wise synthesis
- paragraph/sentence verifier
- UI approval loop
- STORM-lite gap detection
- multi-round retrieval
- premium GPT-4o mode
- complex frontend redesign
```

---

## 2. Expected New Pipeline

```mermaid
flowchart TD
    A[User saved papers] --> B[POST /literature-review-v2]
    B --> C[Load topic and reading list papers]
    C --> D[Create ReviewRun]
    D --> E[Retrieve snippets/chunks for each paper]
    E --> F[GPT-4o-mini extracts EvidenceCard JSON per paper]
    F --> G[Save ReviewEvidence rows]
    G --> H[GPT-4o-mini writes literature review from EvidenceCards]
    H --> I[Save final review in ReviewRun and optionally ResearchTopic.review]
    I --> J[Return final review + review_run_id + evidence summary]
```

---

## 3. Files to Modify or Add

### Modify

```text
src/research_rag/models.py
src/research_rag/schemas.py
src/research_rag/settings.py
src/research_rag/clients/openai_client.py
src/research_rag/api.py
```

### Add

```text
src/research_rag/services/review_utils.py
src/research_rag/services/review_retrieval.py
src/research_rag/services/review_extraction.py
src/research_rag/services/literature_review_v2.py
tests/test_literature_review_v2.py
```

Optional frontend update:

```text
web/src/App.jsx
```

---

# Task A — Add Review Models

## File

```text
src/research_rag/models.py
```

## Add relationships

In `User`, add:

```python
review_runs: Mapped[list["ReviewRun"]] = relationship(back_populates="user")
```

In `ResearchTopic`, add:

```python
review_runs: Mapped[list["ReviewRun"]] = relationship(back_populates="topic")
```

## Add `ReviewRun`

Add near the current trace/log models.

```python
class ReviewRun(Base):
    __tablename__ = "review_runs"

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    mode: Mapped[str] = mapped_column(String(64), default="evidence_first", index=True)
    model: Mapped[str] = mapped_column(String(128), default="gpt-4o-mini")

    status: Mapped[str] = mapped_column(String(32), default="running", index=True)
    error: Mapped[str] = mapped_column(Text, default="")

    paper_count: Mapped[int] = mapped_column(Integer, default=0)
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)

    request_json: Mapped[str] = mapped_column(Text, default="{}")
    evidence_summary_json: Mapped[str] = mapped_column(Text, default="[]")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    cost_json: Mapped[str] = mapped_column(Text, default="{}")

    final_review: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)

    user: Mapped["User"] = relationship(back_populates="review_runs")
    topic: Mapped["ResearchTopic"] = relationship(back_populates="review_runs")

    evidence_items: Mapped[list["ReviewEvidence"]] = relationship(
        back_populates="review_run",
        cascade="all, delete-orphan",
    )
```

## Add `ReviewEvidence`

```python
class ReviewEvidence(Base):
    __tablename__ = "review_evidence"

    id: Mapped[int] = mapped_column(primary_key=True)

    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    reading_list_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("reading_list_items.id"), nullable=True, index=True
    )
    paper_id: Mapped[int | None] = mapped_column(ForeignKey("papers.id"), nullable=True, index=True)

    prompt_version: Mapped[str] = mapped_column(String(64), default="evidence_card_v1")
    source_hash: Mapped[str] = mapped_column(String(64), default="", index=True)

    title: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[str] = mapped_column(String(32), default="")
    authors: Mapped[str] = mapped_column(Text, default="")
    venue: Mapped[str] = mapped_column(String(255), default="")

    evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    source_chunks_json: Mapped[str] = mapped_column(Text, default="[]")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")

    confidence: Mapped[float] = mapped_column(Float, default=0.0)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    review_run: Mapped["ReviewRun"] = relationship(back_populates="evidence_items")
    reading_list_item: Mapped["ReadingListItem | None"] = relationship()
    paper: Mapped["Paper | None"] = relationship()
```

## Notes

Use `Text` columns for JSON strings to keep the code compatible with SQLite and PostgreSQL.

`Base.metadata.create_all(bind=get_engine())` should create these new tables automatically on startup.

---

# Task B — Add Schemas

## File

```text
src/research_rag/schemas.py
```

Add after the current literature review schemas.

## Request schemas

```python
class ReviewRetrievalConfig(BaseModel):
    chunk_k_per_paper: int = 3
    use_fulltext: bool = True
    use_abstract_fallback: bool = True


class LiteratureReviewV2Request(BaseModel):
    topic_id: int
    mode: str = "evidence_first"
    max_papers: int | None = None
    save_to_topic: bool = True
    retrieval: ReviewRetrievalConfig = ReviewRetrievalConfig()
```

## Response schemas

```python
class ReviewEvidenceResponse(BaseModel):
    id: int
    paper_id: int | None = None
    reading_list_item_id: int | None = None
    title: str
    year: str = ""
    confidence: float = 0.0
    evidence: dict = {}
    warnings: list[str] = []


class LiteratureReviewV2Response(BaseModel):
    review_run_id: int
    topic_id: int
    topic_title: str
    paper_count: int
    evidence_count: int
    mode: str
    status: str
    review: str
    metrics: dict = {}
    warnings: list[str] = []
    cached_evidence_count: int = 0


class ReviewRunDetailResponse(BaseModel):
    id: int
    topic_id: int
    topic_title: str
    mode: str
    model: str
    status: str
    paper_count: int
    evidence_count: int
    final_review: str
    metrics: dict = {}
    warnings: list[str] = []
    evidence: list[ReviewEvidenceResponse] = []
```

If the project does not support `dict = {}` or `list = []` defaults due to Pydantic version/style, replace them with `Field(default_factory=dict)` and `Field(default_factory=list)`.

---

# Task C — Add Review Settings

## File

```text
src/research_rag/settings.py
```

Add:

```python
openai_review_model: str = "gpt-4o-mini"
openai_review_temperature: float = 0.2
```

Update `.env.example`:

```text
OPENAI_REVIEW_MODEL=gpt-4o-mini
OPENAI_REVIEW_TEMPERATURE=0.2
```

Do not hardcode model names inside service logic. Use:

```python
settings.openai_review_model
```

---

# Task D — Add GPT JSON/Text Helpers

## File

```text
src/research_rag/clients/openai_client.py
```

Add helper functions for review stages.

## Add imports if missing

```python
import time
from typing import Any
```

## Add `chat_json`

```python
def chat_json(
    *,
    system_prompt: str,
    user_text: str,
    model: str | None = None,
    temperature: float | None = None,
) -> tuple[dict, dict]:
    """Call OpenAI chat model and parse a JSON object.

    Returns:
        (parsed_json, usage_dict)
    """
    selected_model = model or settings.openai_review_model

    if not settings.openai_api_key:
        return {}, {
            "model": selected_model,
            "error": "OPENAI_API_KEY missing",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0,
        }

    client = get_openai_client()
    start = time.time()

    resp = client.chat.completions.create(
        model=selected_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
        temperature=settings.openai_review_temperature if temperature is None else temperature,
        response_format={"type": "json_object"},
    )

    latency_ms = int((time.time() - start) * 1000)
    content = (resp.choices[0].message.content or "").strip()
    parsed = parse_json_object(content)

    usage = {
        "model": selected_model,
        "latency_ms": latency_ms,
        "prompt_tokens": getattr(resp.usage, "prompt_tokens", 0) if resp.usage else 0,
        "completion_tokens": getattr(resp.usage, "completion_tokens", 0) if resp.usage else 0,
        "total_tokens": getattr(resp.usage, "total_tokens", 0) if resp.usage else 0,
        "raw_content": content[:4000],
    }
    return parsed, usage
```

## Add `chat_text`

```python
def chat_text(
    *,
    system_prompt: str,
    user_text: str,
    model: str | None = None,
    temperature: float | None = None,
) -> tuple[str, dict]:
    """Call OpenAI chat model and return plain text plus usage metadata."""
    selected_model = model or settings.openai_review_model

    if not settings.openai_api_key:
        return "", {
            "model": selected_model,
            "error": "OPENAI_API_KEY missing",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0,
        }

    client = get_openai_client()
    start = time.time()

    resp = client.chat.completions.create(
        model=selected_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
        temperature=settings.openai_review_temperature if temperature is None else temperature,
    )

    latency_ms = int((time.time() - start) * 1000)
    content = (resp.choices[0].message.content or "").strip()

    usage = {
        "model": selected_model,
        "latency_ms": latency_ms,
        "prompt_tokens": getattr(resp.usage, "prompt_tokens", 0) if resp.usage else 0,
        "completion_tokens": getattr(resp.usage, "completion_tokens", 0) if resp.usage else 0,
        "total_tokens": getattr(resp.usage, "total_tokens", 0) if resp.usage else 0,
    }
    return content, usage
```

---

# Task E — Add Review Utility File

## New file

```text
src/research_rag/services/review_utils.py
```

Content:

```python
from __future__ import annotations

import hashlib
import json
from typing import Any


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


def stable_hash(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def truncate_text(text: str | None, max_chars: int) -> str:
    text = text or ""
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "\n...[truncated]"
```

---

# Task F — Add Review Retrieval Service

## New file

```text
src/research_rag/services/review_retrieval.py
```

Goal:

```text
For each saved paper, collect 1–3 useful evidence chunks.
Use Qdrant full-text chunks if available.
Fallback to abstract if Qdrant is unavailable or has no result.
```

Content:

```python
from __future__ import annotations

from ..clients.openai_client import embed_text
from ..clients.qdrant_client import search_similar
from ..models import ReadingListItem, ResearchTopic
from ..settings import settings
from .review_utils import truncate_text


def retrieve_paper_chunks_for_review(
    *,
    topic: ResearchTopic,
    item: ReadingListItem,
    chunk_k: int = 3,
    use_fulltext: bool = True,
    use_abstract_fallback: bool = True,
) -> list[dict]:
    paper = item.paper
    chunks: list[dict] = []

    if use_fulltext:
        query_text = f"{topic.title}\n{topic.description}\n{paper.title}\n{(paper.abstract or '')[:1000]}"

        try:
            query_embedding = embed_text(query_text)
            qdrant_filter = {
                "must": [
                    {"key": "paper_id", "match": {"value": str(item.paper_id)}}
                ]
            }
            hits = search_similar(
                query_embedding,
                limit=chunk_k,
                collection=settings.qdrant_fulltext_collection,
                filter=qdrant_filter,
            )

            for idx, hit in enumerate(hits):
                payload = hit.get("payload") or {}
                text = payload.get("text", "") or ""
                if not text.strip():
                    continue

                chunks.append(
                    {
                        "chunk_id": payload.get("point_id")
                        or payload.get("chunk_id")
                        or f"paper-{item.paper_id}-chunk-{idx}",
                        "paper_id": item.paper_id,
                        "score": hit.get("score", 0.0),
                        "text": truncate_text(text, 1800),
                        "source": "qdrant_fulltext",
                    }
                )
        except Exception:
            chunks = []

    if not chunks and use_abstract_fallback and paper.abstract:
        chunks.append(
            {
                "chunk_id": f"paper-{item.paper_id}-abstract",
                "paper_id": item.paper_id,
                "score": 1.0,
                "text": truncate_text(paper.abstract, 2200),
                "source": "abstract_fallback",
            }
        )

    return chunks
```

Notes:

```text
- Do not fail the review if Qdrant fails.
- Always fallback to abstract when possible.
- Keep this simple in Phase 1.
```

---

# Task G — Add Evidence Extraction Service

## New file

```text
src/research_rag/services/review_extraction.py
```

Goal:

```text
Create one structured EvidenceCard per saved paper.
Cache/reuse evidence cards using source_hash.
Save each card as ReviewEvidence.
Log each extraction to LLMTrace.
```

Content:

```python
from __future__ import annotations

from sqlalchemy.orm import Session

from ..clients.openai_client import chat_json
from ..models import ReadingListItem, ResearchTopic, ReviewEvidence, ReviewRun
from ..settings import settings
from .review_retrieval import retrieve_paper_chunks_for_review
from .review_utils import safe_json_dumps, safe_json_loads, stable_hash, truncate_text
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
    """Return (ReviewEvidence, cached)."""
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
```

---

# Task H — Add Literature Review V2 Orchestrator

## New file

```text
src/research_rag/services/literature_review_v2.py
```

Goal:

```text
Load saved papers.
Extract evidence cards.
Generate one literature review from evidence cards.
Save everything.
```

Content:

```python
from __future__ import annotations

from datetime import datetime
from sqlalchemy.orm import Session

from ..clients.openai_client import chat_text
from ..models import ReadingListItem, ResearchTopic, ReviewEvidence, ReviewRun
from ..settings import settings
from .review_extraction import extract_evidence_card
from .review_utils import safe_json_dumps, safe_json_loads
from .search_tracing import log_llm_trace


def build_evidence_first_review(
    db: Session,
    *,
    topic_id: int,
    user_id: int,
    mode: str = "evidence_first",
    max_papers: int | None = None,
    chunk_k_per_paper: int = 3,
    use_fulltext: bool = True,
    use_abstract_fallback: bool = True,
    save_to_topic: bool = True,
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
        .filter(
            ReadingListItem.user_id == user_id,
            ReadingListItem.topic_id == topic_id,
        )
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
            "paper_count": 0,
            "evidence_count": 0,
            "mode": mode,
            "status": "empty",
            "review": "No saved papers yet. Save papers to the reading list before generating a literature review.",
            "metrics": {},
            "warnings": ["No saved papers for this topic."],
            "cached_evidence_count": 0,
        }

    review_run = ReviewRun(
        user_id=user_id,
        topic_id=topic_id,
        mode=mode,
        model=settings.openai_review_model,
        status="running",
        paper_count=len(items),
        request_json=safe_json_dumps(
            {
                "topic_id": topic_id,
                "mode": mode,
                "max_papers": max_papers,
                "chunk_k_per_paper": chunk_k_per_paper,
                "use_fulltext": use_fulltext,
                "use_abstract_fallback": use_abstract_fallback,
                "save_to_topic": save_to_topic,
            }
        ),
        created_at=datetime.utcnow(),
    )
    db.add(review_run)
    db.flush()

    cached_evidence_count = 0
    warnings: list[str] = []

    try:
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

            evidence_warnings = safe_json_loads(evidence.warnings_json, [])
            warnings.extend(evidence_warnings)
            evidence_items.append(evidence)

        final_review, generation_usage = generate_review_from_evidence(
            db,
            review_run=review_run,
            topic=topic,
            evidence_items=evidence_items,
        )

        evidence_summary = build_evidence_summary(evidence_items)
        metrics = build_review_metrics(
            evidence_items=evidence_items,
            cached_evidence_count=cached_evidence_count,
            final_review=final_review,
        )

        review_run.final_review = final_review
        review_run.status = "completed"
        review_run.evidence_count = len(evidence_items)
        review_run.evidence_summary_json = safe_json_dumps(evidence_summary)
        review_run.metrics_json = safe_json_dumps(metrics)
        review_run.warnings_json = safe_json_dumps(warnings)
        review_run.cost_json = safe_json_dumps(
            {
                "generation_usage": generation_usage,
                "note": "Extraction token usage is stored in LLMTrace rows.",
            }
        )
        review_run.finished_at = datetime.utcnow()
        review_run.latency_ms = int(
            (review_run.finished_at - review_run.created_at).total_seconds() * 1000
        )

        if save_to_topic:
            topic.review = final_review
            db.add(topic)

        db.add(review_run)
        db.commit()

        return {
            "review_run_id": review_run.id,
            "topic_id": topic.id,
            "topic_title": topic.title,
            "paper_count": len(items),
            "evidence_count": len(evidence_items),
            "mode": mode,
            "status": review_run.status,
            "review": final_review,
            "metrics": metrics,
            "warnings": warnings,
            "cached_evidence_count": cached_evidence_count,
        }

    except Exception as exc:
        review_run.status = "failed"
        review_run.error = str(exc)[:4000]
        review_run.finished_at = datetime.utcnow()
        review_run.latency_ms = int(
            (review_run.finished_at - review_run.created_at).total_seconds() * 1000
        )
        db.add(review_run)
        db.commit()
        raise


def generate_review_from_evidence(
    db: Session,
    *,
    review_run: ReviewRun,
    topic: ResearchTopic,
    evidence_items: list[ReviewEvidence],
) -> tuple[str, dict]:
    evidence_cards = []
    for ev in evidence_items:
        evidence_cards.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "year": ev.year,
                "authors": ev.authors,
                "venue": ev.venue,
                "confidence": ev.confidence,
                "evidence": safe_json_loads(ev.evidence_json, {}),
            }
        )

    system_prompt = (
        "You write an academic literature review from structured evidence cards. "
        "Use only the provided evidence. "
        "Do not invent papers, methods, datasets, findings, or citations. "
        "Use citation markers like [PAPER_ID] or [PAPER_ID; PAPER_ID] after substantive claims. "
        "Prefer conservative wording when evidence is limited."
    )

    user_text = (
        f"Topic title: {topic.title}\n"
        f"Topic description: {topic.description}\n\n"
        "Write a concise literature review with these sections:\n"
        "1. Background and motivation\n"
        "2. Main methods and technical approaches\n"
        "3. Key findings and comparisons\n"
        "4. Limitations and research gaps\n"
        "5. Summary of future directions\n\n"
        "Rules:\n"
        "- Use only the evidence cards below.\n"
        "- Cite papers using [PAPER_ID].\n"
        "- Do not claim a method is best unless directly supported.\n"
        "- If evidence is limited, state that the evidence is limited.\n"
        "- Write in clear academic English.\n\n"
        f"Evidence cards:\n{safe_json_dumps(evidence_cards)}"
    )

    review, usage = chat_text(
        system_prompt=system_prompt,
        user_text=user_text,
        model=settings.openai_review_model,
        temperature=0.2,
    )

    if not review.strip():
        review = fallback_review(topic, evidence_items)

    log_llm_trace(
        db,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        stage="review_generate",
        model=usage.get("model", settings.openai_review_model),
        input_data={
            "review_run_id": review_run.id,
            "evidence_count": len(evidence_items),
        },
        output_data={
            "review_preview": review[:1200],
        },
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        latency_ms=usage.get("latency_ms", 0),
        error=usage.get("error", ""),
    )

    return review, usage


def fallback_review(topic: ResearchTopic, evidence_items: list[ReviewEvidence]) -> str:
    lines = [f"# Literature Review: {topic.title}", ""]
    lines.append(
        "The saved papers collectively address the topic, but the model could not generate a full review. "
        "Below is a structured evidence summary that can be used as a draft basis."
    )
    lines.append("")
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        lines.append(f"## {ev.title} [{ev.paper_id}]")
        lines.append(f"- Problem: {data.get('research_problem', '')}")
        lines.append(f"- Method: {data.get('method', '')}")
        lines.append(f"- Findings: {', '.join(data.get('main_findings', []) or [])}")
        lines.append(f"- Limitations: {', '.join(data.get('limitations', []) or [])}")
        lines.append("")
    return "\n".join(lines).strip()


def build_evidence_summary(evidence_items: list[ReviewEvidence]) -> list[dict]:
    summary = []
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        summary.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "year": ev.year,
                "confidence": ev.confidence,
                "key_terms": data.get("key_terms", []),
                "main_findings_count": len(data.get("main_findings", []) or []),
                "limitations_count": len(data.get("limitations", []) or []),
            }
        )
    return summary


def build_review_metrics(
    *,
    evidence_items: list[ReviewEvidence],
    cached_evidence_count: int,
    final_review: str,
) -> dict:
    papers_used = 0
    for ev in evidence_items:
        if ev.paper_id and f"[{ev.paper_id}" in final_review:
            papers_used += 1

    avg_confidence = (
        sum(float(ev.confidence or 0.0) for ev in evidence_items) / len(evidence_items)
        if evidence_items
        else 0.0
    )

    return {
        "evidence_count": len(evidence_items),
        "cached_evidence_count": cached_evidence_count,
        "average_evidence_confidence": avg_confidence,
        "papers_cited_in_review_estimate": papers_used,
        "review_char_count": len(final_review or ""),
    }
```

---

# Task I — Add API Endpoints

## File

```text
src/research_rag/api.py
```

## Add schema imports

Where schemas are imported, add:

```python
LiteratureReviewV2Request,
LiteratureReviewV2Response,
ReviewRunDetailResponse,
ReviewEvidenceResponse,
```

## Add model imports

Where models are imported, add:

```python
ReviewRun,
ReviewEvidence,
```

## Add service imports

```python
from .services.literature_review_v2 import build_evidence_first_review
from .services.review_utils import safe_json_loads
```

---

## Add `POST /literature-review-v2`

Place near existing `/literature-review`.

```python
@app.post("/literature-review-v2", response_model=LiteratureReviewV2Response)
def literature_review_v2(
    payload: LiteratureReviewV2Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> LiteratureReviewV2Response:
    topic = (
        db.query(ResearchTopic)
        .filter(
            ResearchTopic.id == payload.topic_id,
            ResearchTopic.user_id == current_user.id,
        )
        .first()
    )
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    if payload.mode != "evidence_first":
        raise HTTPException(
            status_code=400,
            detail="Phase 1 only supports mode='evidence_first'",
        )

    try:
        result = build_evidence_first_review(
            db,
            topic_id=payload.topic_id,
            user_id=current_user.id,
            mode=payload.mode,
            max_papers=payload.max_papers,
            chunk_k_per_paper=payload.retrieval.chunk_k_per_paper,
            use_fulltext=payload.retrieval.use_fulltext,
            use_abstract_fallback=payload.retrieval.use_abstract_fallback,
            save_to_topic=payload.save_to_topic,
        )
    except ValueError:
        raise HTTPException(status_code=404, detail="Topic not found")
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Literature review v2 failed: {str(exc)[:500]}",
        )

    return LiteratureReviewV2Response(**result)
```

---

## Add `GET /review-runs/{review_run_id}`

```python
@app.get("/review-runs/{review_run_id}", response_model=ReviewRunDetailResponse)
def get_review_run(
    review_run_id: int,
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

    topic = run.topic

    evidence_responses = []
    for ev in sorted(run.evidence_items, key=lambda item: item.id):
        evidence_responses.append(
            ReviewEvidenceResponse(
                id=ev.id,
                paper_id=ev.paper_id,
                reading_list_item_id=ev.reading_list_item_id,
                title=ev.title,
                year=ev.year,
                confidence=ev.confidence,
                evidence=safe_json_loads(ev.evidence_json, {}),
                warnings=safe_json_loads(ev.warnings_json, []),
            )
        )

    return ReviewRunDetailResponse(
        id=run.id,
        topic_id=run.topic_id,
        topic_title=topic.title if topic else "",
        mode=run.mode,
        model=run.model,
        status=run.status,
        paper_count=run.paper_count,
        evidence_count=run.evidence_count,
        final_review=run.final_review,
        metrics=safe_json_loads(run.metrics_json, {}),
        warnings=safe_json_loads(run.warnings_json, []),
        evidence=evidence_responses,
    )
```

---

# Task J — Update Cleanup Logic

Because Phase 1 adds tables linked to `users`, `research_topics`, `reading_list_items`, and `papers`, cleanup/delete operations must remove review rows before deleting parent rows.

## File

```text
src/research_rag/api.py
```

## Add helper

Near `_delete_search_run_children`, add:

```python
def _delete_review_run_children(db: Session, review_run_ids: list[int]) -> None:
    if not review_run_ids:
        return
    db.query(ReviewEvidence).filter(
        ReviewEvidence.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)
```

## Update `delete_topic`

Before deleting `ReadingListItem` or `ResearchTopic`, add:

```python
review_run_ids = [
    row[0]
    for row in db.query(ReviewRun.id).filter(ReviewRun.topic_id == topic_id).all()
]
_delete_review_run_children(db, review_run_ids)
if review_run_ids:
    db.query(ReviewRun).filter(
        ReviewRun.id.in_(review_run_ids)
    ).delete(synchronize_session=False)
```

## Update `admin_delete_user`

Before deleting topics/users, add:

```python
review_run_ids = [
    row[0]
    for row in db.query(ReviewRun.id).filter(ReviewRun.user_id == user.id).all()
]
_delete_review_run_children(db, review_run_ids)
if review_run_ids:
    db.query(ReviewRun).filter(
        ReviewRun.id.in_(review_run_ids)
    ).delete(synchronize_session=False)
```

## Update `/admin/cleanup`

Before deleting `reading_list_items`, `research_topics`, and `users`, add:

```python
db.execute(
    text(
        """
        DELETE FROM review_evidence
        WHERE review_run_id IN (
            SELECT id FROM review_runs WHERE user_id != :uid
        )
        """
    ),
    params,
)

db.execute(
    text(
        """
        DELETE FROM review_runs
        WHERE user_id != :uid
           OR topic_id IN (
                SELECT id FROM research_topics WHERE user_id != :uid
           )
        """
    ),
    params,
)
```

---

# Task K — Minimal Frontend Update

This task is optional for Phase 1 but recommended.

## File

```text
web/src/App.jsx
```

In the Review tab, keep the existing button for current endpoint:

```text
Generate Fast Draft
```

Add a second button:

```text
Generate Evidence-first Review
```

Call:

```text
POST /literature-review-v2
```

Request body:

```json
{
  "topic_id": selectedTopicId,
  "mode": "evidence_first",
  "max_papers": null,
  "save_to_topic": true,
  "retrieval": {
    "chunk_k_per_paper": 3,
    "use_fulltext": true,
    "use_abstract_fallback": true
  }
}
```

Display response fields:

```text
review
review_run_id
paper_count
evidence_count
metrics.average_evidence_confidence
metrics.papers_cited_in_review_estimate
warnings
cached_evidence_count
```

Optional: add a small “View Evidence” button that calls:

```text
GET /review-runs/{review_run_id}
```

and shows evidence cards.

Do not build complex section editing or approval UI in Phase 1.

---

# Task L — Tests

## New test file

```text
tests/test_literature_review_v2.py
```

Use monkeypatch to avoid real OpenAI calls and avoid Qdrant dependency.

---

## Test setup notes

Follow the existing test style in the project for:

```text
- creating users
- overriding auth
- creating topics
- creating papers
- creating reading list items
```

Search existing tests for:

```text
dependency_overrides
get_current_user
client
db_session
```

Use the same pattern.

---

## Monkeypatch targets

Patch these functions:

```python
research_rag.services.review_extraction.chat_json
research_rag.services.literature_review_v2.chat_text
research_rag.services.review_retrieval.retrieve_paper_chunks_for_review
```

Fake retrieval:

```python
def fake_retrieve_chunks(*args, **kwargs):
    item = kwargs["item"]
    return [
        {
            "chunk_id": f"paper-{item.paper_id}-abstract",
            "paper_id": item.paper_id,
            "score": 1.0,
            "text": item.paper.abstract or "Test abstract.",
            "source": "abstract_fallback",
        }
    ]
```

Fake evidence extraction LLM:

```python
def fake_chat_json(*args, **kwargs):
    return {
        "paper_id": 1,
        "title": "Test Paper",
        "research_problem": "Test problem",
        "method": "Test method",
        "data_or_benchmark": "Test benchmark",
        "main_findings": ["Finding A"],
        "limitations": ["Limitation A"],
        "relevance_to_topic": "Relevant to the topic.",
        "key_terms": ["rag", "literature review"],
        "supported_claims": [
            {
                "claim": "Finding A",
                "supporting_chunk_ids": ["paper-1-abstract"],
            }
        ],
        "confidence": 0.9,
        "warnings": [],
    }, {
        "model": "gpt-4o-mini",
        "prompt_tokens": 10,
        "completion_tokens": 10,
        "total_tokens": 20,
        "latency_ms": 1,
    }
```

Fake final generation:

```python
def fake_chat_text(*args, **kwargs):
    return (
        "The literature indicates that retrieval-augmented approaches are increasingly used "
        "to support evidence-grounded writing [1]. However, current systems still face "
        "limitations in citation grounding and review structure [1]."
    ), {
        "model": "gpt-4o-mini",
        "prompt_tokens": 20,
        "completion_tokens": 20,
        "total_tokens": 40,
        "latency_ms": 1,
    }
```

---

## Test 1 — endpoint returns review_run_id

```python
def test_literature_review_v2_returns_review_run_id(client, db_session, monkeypatch):
    # Arrange user, topic, paper, reading list item.
    # Override auth as existing tests do.
    # Monkeypatch LLM and retrieval.

    response = client.post(
        "/literature-review-v2",
        json={
            "topic_id": topic.id,
            "mode": "evidence_first",
            "save_to_topic": True,
            "retrieval": {"chunk_k_per_paper": 1},
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["review_run_id"] > 0
    assert data["status"] == "completed"
    assert data["paper_count"] == 1
    assert data["evidence_count"] == 1
    assert "review" in data
```

---

## Test 2 — evidence is persisted

```python
def test_literature_review_v2_persists_review_run_and_evidence(client, db_session, monkeypatch):
    # Generate one review.

    assert db_session.query(ReviewRun).count() == 1
    assert db_session.query(ReviewEvidence).count() == 1

    run = db_session.query(ReviewRun).first()
    assert run.status == "completed"
    assert run.final_review
```

---

## Test 3 — detail endpoint returns evidence

```python
def test_get_review_run_detail_returns_evidence(client, db_session, monkeypatch):
    # Generate one review first.
    review_run_id = response.json()["review_run_id"]

    detail = client.get(f"/review-runs/{review_run_id}")

    assert detail.status_code == 200
    data = detail.json()
    assert data["id"] == review_run_id
    assert len(data["evidence"]) == 1
    assert data["final_review"]
```

---

## Test 4 — no saved papers

```python
def test_literature_review_v2_handles_no_saved_papers(client, db_session):
    # Arrange user and topic, but no reading list item.

    response = client.post(
        "/literature-review-v2",
        json={
            "topic_id": topic.id,
            "mode": "evidence_first",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "empty"
    assert data["paper_count"] == 0
```

---

## Test 5 — delete topic cleans review tables

```python
def test_delete_topic_removes_review_runs_and_evidence(client, db_session, monkeypatch):
    # Generate review.
    assert db_session.query(ReviewRun).count() == 1
    assert db_session.query(ReviewEvidence).count() == 1

    # Delete topic using existing DELETE /topics/{topic_id}.
    response = client.delete(f"/topics/{topic.id}")
    assert response.status_code == 200

    assert db_session.query(ReviewEvidence).count() == 0
    assert db_session.query(ReviewRun).count() == 0
```

---

# Task M — Prompt Rules

All review prompts must follow these rules:

```text
- Use only provided evidence.
- Do not invent citations.
- Use citation markers [PAPER_ID].
- If evidence is limited, say evidence is limited.
- Prefer conservative academic wording.
- Evidence extraction must return JSON.
- Temperature:
  - evidence extraction: 0.1
  - final review generation: 0.2
```

Do not ask the model to reveal chain-of-thought. Use structured JSON fields instead.

---

# Task N — Cost Controls

Implement these controls in Phase 1:

```text
1. Use GPT-4o-mini only.
2. Default chunk_k_per_paper = 3.
3. Support max_papers.
4. Cache EvidenceCards by source_hash.
5. Reuse cached evidence for unchanged papers.
6. Fallback to abstract if full-text chunks are unavailable.
7. Do not send full PDFs to the model.
8. Do not re-embed content if Qdrant already has chunks.
```

Recommended default request:

```json
{
  "topic_id": 1,
  "mode": "evidence_first",
  "max_papers": 20,
  "save_to_topic": true,
  "retrieval": {
    "chunk_k_per_paper": 3,
    "use_fulltext": true,
    "use_abstract_fallback": true
  }
}
```

---

# Task O — Acceptance Criteria

The implementation is complete when:

```text
[ ] Existing POST /literature-review still works.
[ ] New POST /literature-review-v2 works.
[ ] New GET /review-runs/{review_run_id} works.
[ ] ReviewRun is created for every v2 generation.
[ ] ReviewEvidence is created for every saved paper used.
[ ] Final review is generated from EvidenceCards.
[ ] Final review is saved to ResearchTopic.review when save_to_topic=true.
[ ] LLMTrace has stage review_extract.
[ ] LLMTrace has stage review_generate.
[ ] EvidenceCard caching by source_hash works.
[ ] No real OpenAI calls happen in tests.
[ ] delete_topic removes ReviewRun and ReviewEvidence.
[ ] admin_delete_user removes ReviewRun and ReviewEvidence.
[ ] /admin/cleanup removes ReviewRun and ReviewEvidence for removed users.
```

Run:

```bash
pip install -r requirements.txt
pytest -q tests/test_literature_review_v2.py tests/test_search_history.py tests/test_schema_fixers.py
```

---

# Suggested Response Example

`POST /literature-review-v2` should return:

```json
{
  "review_run_id": 42,
  "topic_id": 7,
  "topic_title": "Agentic Literature Search",
  "paper_count": 12,
  "evidence_count": 12,
  "mode": "evidence_first",
  "status": "completed",
  "review": "The literature on agentic literature search increasingly focuses on...",
  "metrics": {
    "evidence_count": 12,
    "cached_evidence_count": 4,
    "average_evidence_confidence": 0.84,
    "papers_cited_in_review_estimate": 10,
    "review_char_count": 8400
  },
  "warnings": [],
  "cached_evidence_count": 4
}
```

---

# Phase 1 Summary

After this phase, the project should support:

```text
saved papers
→ evidence cards
→ evidence-grounded literature review
→ review run history
→ evidence inspection
→ LLM traces
```

This is still not the full target system. It is the first stable upgrade from the current single-prompt baseline.
