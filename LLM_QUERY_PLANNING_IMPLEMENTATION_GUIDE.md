# Implementation Guide: LLM-Guided Query Planning for Research RAG

## 0. Purpose

This document specifies the new search requirement for the current `A20-App-121` Research RAG project.

The current app mostly searches by using the raw user query plus topic description, then uses AI-extracted keywords mainly for reranking. The new requirement is to add **LLM-guided query planning** so that the system can:

1. Understand the user's research intent from free-text descriptions.
2. Optionally analyze an uploaded PDF/current paper to create a paper-aware search profile.
3. Ask or generate clarifying/contrastive questions.
4. Generate multiple high-quality search query variants.
5. Retrieve candidates using original + expanded queries.
6. Merge, deduplicate, and rerank results with mode-specific scoring.
7. Reduce query drift, hallucinated keywords, and irrelevant over-expansion.

The target outcome is not just keyword extraction. The LLM should act as a **research query planner**.

---

## 1. Current behavior to preserve

Current search flow in `src/research_rag/api.py`:

```text
POST /search
→ validate topic
→ log search event
→ rebuild user profile
→ get topic profile
→ add ai_extracted_keywords into topic_profile
→ live_rag_search(query=payload.query, topic_description=topic.description, ...)
```

Current live retrieval in `src/research_rag/services/live_retrieval.py`:

```text
candidate_query = raw_user_query + topic_description
→ search Semantic Scholar and arXiv
→ chunk title + abstract
→ embed raw_user_query
→ cosine similarity against chunks
→ personalize_ranked_results()
```

Current score in `src/research_rag/services/personalization.py` should be treated as the **legacy/simple score**:

```text
legacy_final_score =
  0.40 × base_score
+ 0.15 × embedding_score
+ 0.10 × keyword_score
+ 0.35 × ai_keyword_score
```

Do not remove this behavior. Keep it as Mode 1 for backward compatibility.

---

## 2. New search modes

Add these explicit search modes:

```python
SearchMode = Literal[
    "simple_live",        # Mode 1: current behavior
    "llm_text",           # Mode 2: user text → LLM query planning
    "paper_aware",        # Mode 3: uploaded/current paper → LLM query planning
    "hybrid"              # Optional: combine indexed Qdrant + live search
]
```

Recommended behavior:

| Mode | Input | Best for | Main change |
|---|---|---|---|
| `simple_live` | Short user query | Fast search | Keep current pipeline |
| `llm_text` | User's research description | Searching from an idea/topic | LLM creates research intent + query variants |
| `paper_aware` | Uploaded PDF or selected saved paper | Finding related work around a current paper | LLM extracts paper profile + query variants by relation type |
| `hybrid` | Any mode context | Production-quality recall | Combine live search and Qdrant indexed search |

Important: `llm_text` and `paper_aware` are the same high-level framework. They differ only in **context extraction**:

```text
llm_text:
  user description → intent profile → query plan

paper_aware:
  uploaded PDF/current saved paper → paper profile → intent profile → query plan
```

---

## 3. Architecture overview

Add a new service layer:

```text
src/research_rag/services/query_planning.py
```

Main responsibilities:

```text
1. Build planning context from user text or paper profile.
2. Call LLM to produce structured JSON query plan.
3. Validate and sanitize the plan.
4. Execute multi-query retrieval.
5. Merge and deduplicate candidates.
6. Compute mode-specific score breakdown.
7. Return results with transparent scoring metadata.
```

Recommended internal modules:

```text
src/research_rag/services/query_planning.py
src/research_rag/services/paper_context.py
src/research_rag/services/multi_query_retrieval.py
src/research_rag/services/search_scoring.py
```

Keep the current `live_retrieval.py` as the low-level live search implementation, but add new functions that can search candidate papers from a **given query variant** without applying final personalization too early.

---

## 4. Backend schema changes

Edit `src/research_rag/schemas.py`.

### 4.1 SearchRequest

Replace or extend the current `SearchRequest` with:

```python
from typing import Literal
from pydantic import BaseModel, Field

SearchMode = Literal["simple_live", "llm_text", "paper_aware", "hybrid"]
RelationType = Literal[
    "same_problem",
    "same_method",
    "same_dataset",
    "improve_limitation",
    "compare_baseline",
    "survey_background",
    "recent_extensions",
    "opposite_or_contrastive"
]

class ClarifyingAnswer(BaseModel):
    question_id: str
    answer: str

class SearchRequest(BaseModel):
    topic_id: int
    query: str = Field(min_length=1)
    top_k: int = Field(default=10, ge=1, le=50)
    search_mode: SearchMode = "simple_live"
    use_personalization: bool = True

    # Existing UI keyword controls
    excluded_keywords: list[str] = Field(default_factory=list)
    ai_extracted_keywords: list[str] = Field(default_factory=list)

    # New query planning controls
    use_query_planning: bool = False
    relation_types: list[RelationType] = Field(default_factory=list)
    clarifying_answers: list[ClarifyingAnswer] = Field(default_factory=list)
    paper_context_id: int | None = None
    query_plan_id: str | None = None

    # Safety controls
    max_query_variants: int = Field(default=8, ge=1, le=15)
    max_candidates_per_query: int = Field(default=20, ge=5, le=50)
```

Notes:

- `simple_live` should continue to work even if `use_query_planning=False`.
- `llm_text` should automatically set `use_query_planning=True`.
- `paper_aware` requires either `paper_context_id` or a selected saved paper ID/current paper context.

### 4.2 Query planning response schemas

Add:

```python
class QueryFacet(BaseModel):
    name: str
    description: str
    importance: float = Field(ge=0, le=1)
    keywords: list[str] = Field(default_factory=list)

class ClarifyingQuestion(BaseModel):
    id: str
    question: str
    reason: str
    options: list[str] = Field(default_factory=list)
    required: bool = False

class QueryVariant(BaseModel):
    query: str
    type: str
    relation_type: str | None = None
    reason: str = ""
    priority: float = Field(default=0.5, ge=0, le=1)
    must_include: list[str] = Field(default_factory=list)
    should_include: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)

class QueryPlan(BaseModel):
    plan_id: str
    mode: SearchMode
    original_query: str
    research_intent: dict
    facets: list[QueryFacet]
    clarifying_questions: list[ClarifyingQuestion]
    query_variants: list[QueryVariant]
    excluded_terms: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0, le=1)
    warnings: list[str] = Field(default_factory=list)

class QueryPlanRequest(BaseModel):
    topic_id: int
    query: str = Field(min_length=1)
    search_mode: SearchMode = "llm_text"
    paper_context_id: int | None = None
    relation_types: list[RelationType] = Field(default_factory=list)
    clarifying_answers: list[ClarifyingAnswer] = Field(default_factory=list)
    max_query_variants: int = Field(default=8, ge=1, le=15)

class QueryPlanResponse(BaseModel):
    plan: QueryPlan
```

### 4.3 Paper context upload schemas

Add:

```python
class PaperContextResponse(BaseModel):
    id: int
    topic_id: int
    filename: str
    title: str = ""
    abstract: str = ""
    authors: str = ""
    year: str = ""
    profile: dict
    created_at: datetime
```

---

## 5. Database model changes

Edit `src/research_rag/models.py`.

Add a new table for uploaded paper context:

```python
class PaperContext(Base):
    __tablename__ = "paper_contexts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255), default="")
    title: Mapped[str] = mapped_column(Text, default="")
    abstract: Mapped[str] = mapped_column(Text, default="")
    authors: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[str] = mapped_column(String(32), default="")
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    profile_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
```

Optional but useful:

```python
class QueryPlanLog(Base):
    __tablename__ = "query_plan_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)
    mode: Mapped[str] = mapped_column(String(64), index=True)
    original_query: Mapped[str] = mapped_column(Text, default="")
    plan_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
```

Because the app currently uses `Base.metadata.create_all()` on startup, new tables will be created automatically for SQLite/local dev. If production uses Postgres, add proper migrations later.

---

## 6. New endpoints

Edit `src/research_rag/api.py`.

### 6.1 Create query plan preview

```text
POST /query-plan
```

Purpose: Let the UI preview LLM-generated questions and query variants before search.

Input: `QueryPlanRequest`

Output: `QueryPlanResponse`

Behavior:

```text
1. Validate topic ownership.
2. If mode is paper_aware, load paper_context_id.
3. Call build_query_plan().
4. Save QueryPlanLog.
5. Return plan.
```

### 6.2 Upload paper context

```text
POST /paper-context/upload
```

Input: multipart form data:

```text
topic_id: int
file: PDF
```

Behavior:

```text
1. Validate topic ownership.
2. Accept PDF only.
3. Extract text using pypdf.
4. Limit text size for LLM profile extraction.
5. Call extract_paper_profile().
6. Save PaperContext.
7. Return PaperContextResponse.
```

Important safety limits:

```python
MAX_UPLOAD_MB = 20
MAX_EXTRACTED_CHARS_FOR_PROFILE = 60_000
MAX_STORED_CHARS = 300_000
```

### 6.3 Search endpoint update

Keep `POST /search`, but route by mode:

```python
if payload.search_mode == "simple_live" and not payload.use_query_planning:
    results = live_rag_search(...current behavior...)

elif payload.search_mode == "llm_text":
    plan = load_or_build_query_plan(...)
    results = planned_multi_query_search(...)

elif payload.search_mode == "paper_aware":
    paper_context = load_paper_context(...)
    plan = load_or_build_query_plan(...paper_context...)
    results = planned_multi_query_search(...)

elif payload.search_mode == "hybrid":
    plan = load_or_build_query_plan(...)
    results = hybrid_planned_search(...)
```

---

## 7. Query planner service

Create `src/research_rag/services/query_planning.py`.

### 7.1 Public functions

```python
def build_query_plan(
    *,
    mode: str,
    original_query: str,
    topic_title: str,
    topic_description: str,
    paper_profile: dict | None = None,
    relation_types: list[str] | None = None,
    clarifying_answers: list[dict] | None = None,
    max_query_variants: int = 8,
) -> dict:
    """Return validated JSON query plan."""
```

```python
def sanitize_query_plan(plan: dict, max_query_variants: int = 8) -> dict:
    """Remove unsafe/empty/duplicate queries and enforce schema defaults."""
```

```python
def flatten_query_variants(plan: dict) -> list[dict]:
    """Return prioritized query variants for retrieval."""
```

### 7.2 Query plan execution

Create `src/research_rag/services/multi_query_retrieval.py`.

```python
def planned_multi_query_search(
    *,
    original_query: str,
    topic_description: str,
    query_plan: dict,
    topic_profile: dict | None,
    paper_profile: dict | None,
    mode: str,
    top_k: int,
    max_candidates_per_query: int,
    user_id: int,
    topic_id: int,
) -> list[dict]:
    """Search multiple query variants, merge candidates, compute planned scoring."""
```

Algorithm:

```text
1. Build query list:
   - Always include original_query first.
   - Include top query variants sorted by priority.
   - Optionally include topic_description only if not already represented.

2. For each query variant:
   - Search Semantic Scholar and arXiv with candidate_query.
   - candidate_query should be the variant query plus a short topic anchor.
   - Do not summarize papers here.
   - Store source query and variant type in metadata.

3. Merge:
   - Deduplicate by (provider, provider_id).
   - If same paper appears from multiple queries, keep all matched query metadata.
   - Keep max raw candidates around top_k * 8 or a configured cap.

4. Score:
   - Embed original query.
   - Embed expanded query profile.
   - Embed paper title + abstract chunks.
   - Compute mode-specific score components.

5. Return:
   - Sort by final_score.
   - Return top_k.
```

---

## 8. Low-level retrieval changes

Edit `src/research_rag/services/live_retrieval.py`.

Add a low-level function that returns ranked candidates for any query without final personalization:

```python
def live_candidate_search(
    query: str,
    topic_description: str = "",
    source_limit: int = 20,
) -> list[dict]:
    """Fetch candidates from Semantic Scholar/arXiv using a supplied query string."""
    return _collect_candidates(query, topic_description, source_limit)
```

Add a function to score candidates by arbitrary query text:

```python
def score_candidates_by_query(
    *,
    candidates: list[dict],
    query_text: str,
) -> list[dict]:
    """Chunk title+abstract and score candidates by max cosine similarity."""
```

Do not duplicate too much code; reuse `_chunk_text`, `_cosine_similarity`, `embed_text`, and `embed_texts`.

Keep `live_rag_search()` as legacy simple mode.

---

## 9. Paper context service

Create `src/research_rag/services/paper_context.py`.

### 9.1 PDF extraction

Reuse logic from `jobs/pdf_ingest.py`, but make it request-safe:

```python
def extract_pdf_text_from_upload(file_bytes: bytes) -> str:
    """Extract text from uploaded PDF bytes using pypdf."""
```

Rules:

```text
- Reject non-PDF files.
- Limit file size.
- Extract page text with pypdf.
- Normalize whitespace.
- Store extracted_text truncated to MAX_STORED_CHARS.
- Use only selected sections / first N chars for LLM paper profile.
```

### 9.2 Paper profile extraction

```python
def extract_paper_profile(
    *,
    extracted_text: str,
    filename: str,
    topic_title: str,
    topic_description: str,
) -> dict:
    """Call LLM to extract title, abstract, methods, datasets, limitations, etc."""
```

Expected JSON:

```json
{
  "title": "",
  "authors": [],
  "year": "",
  "abstract": "",
  "problem": "",
  "task": "",
  "domain": "",
  "methods": [],
  "datasets": [],
  "baselines": [],
  "metrics": [],
  "main_contributions": [],
  "limitations": [],
  "future_work": [],
  "key_terms": [],
  "related_work_seeds": [],
  "search_intent_suggestions": []
}
```

---

## 10. System prompts and LLM rules

Add prompt templates to `src/research_rag/clients/openai_client.py` or a new `src/research_rag/prompts.py`.

### 10.1 System prompt: text-based query planner

```text
You are a research query planning assistant for academic literature search.

Your job is to transform the user's research description into a structured search plan. You must not write a literature review. You must not invent paper titles, author names, dataset names, or method names unless they are explicitly present in the provided context or are widely known generic terms.

You must preserve the original user intent and avoid query drift. Always keep the user's original query as one search path. Generate diverse query variants that cover different facets of the intent.

Return only valid JSON. Do not use markdown fences. Do not include explanations outside JSON.
```

### 10.2 User prompt: text-based query planner

```text
Topic title:
{topic_title}

Topic description:
{topic_description}

User research description / search query:
{original_query}

User clarifying answers, if any:
{clarifying_answers_json}

Requested relation types:
{relation_types_json}

Produce a JSON object with this exact schema:
{
  "research_intent": {
    "problem": "",
    "task": "",
    "domain": "",
    "methods": [],
    "modalities": [],
    "datasets": [],
    "metrics": [],
    "target_relation": "",
    "what_to_find": ""
  },
  "facets": [
    {
      "name": "",
      "description": "",
      "importance": 0.0,
      "keywords": []
    }
  ],
  "clarifying_questions": [
    {
      "id": "q1",
      "question": "",
      "reason": "",
      "options": [],
      "required": false
    }
  ],
  "query_variants": [
    {
      "query": "",
      "type": "broad_problem|method_specific|dataset_specific|limitation_driven|survey|recent_extension|contrastive",
      "relation_type": "same_problem|same_method|same_dataset|improve_limitation|compare_baseline|survey_background|recent_extensions|opposite_or_contrastive|null",
      "reason": "",
      "priority": 0.0,
      "must_include": [],
      "should_include": [],
      "avoid": []
    }
  ],
  "excluded_terms": [],
  "confidence": 0.0,
  "warnings": []
}

Rules:
- Generate at most {max_query_variants} query variants.
- Each query must be concise, search-engine friendly, and less than 18 words.
- Avoid very long natural language questions as queries.
- Use quoted phrases only for important exact terms.
- Do not invent datasets or method names not present in the context unless they are generic task names.
- Include at least one broad query and one method/problem-specific query.
- If intent is ambiguous, include 1-3 clarifying questions.
- If user answers are sufficient, do not include required clarifying questions.
```

### 10.3 System prompt: paper profile extractor

```text
You are an academic paper analysis assistant.

Your job is to extract a factual paper profile from the provided PDF text. You must only use evidence from the provided text. If a field is unknown, return an empty string or empty list. Do not invent missing metadata. Do not summarize beyond what is supported by the text.

Return only valid JSON. Do not use markdown fences.
```

### 10.4 User prompt: paper profile extractor

```text
Topic title:
{topic_title}

Topic description:
{topic_description}

Filename:
{filename}

Extracted PDF text:
{truncated_pdf_text}

Return JSON with this exact schema:
{
  "title": "",
  "authors": [],
  "year": "",
  "abstract": "",
  "problem": "",
  "task": "",
  "domain": "",
  "methods": [],
  "datasets": [],
  "baselines": [],
  "metrics": [],
  "main_contributions": [],
  "limitations": [],
  "future_work": [],
  "key_terms": [],
  "related_work_seeds": [],
  "search_intent_suggestions": []
}

Rules:
- Extract limitations and future work only if explicitly stated or strongly implied by the paper text.
- Keep each list item short and search-friendly.
- Prefer canonical method/dataset/metric names when visible in the text.
- Do not add citations or paper titles that are not visible in the text.
```

### 10.5 System prompt: paper-aware query planner

```text
You are a paper-aware research query planner.

You are given a user's topic, their search intent, and a structured profile of a current paper. Your job is to generate search queries for finding related academic papers. The queries should reflect the requested relation type: same problem, same method, same dataset, improving limitations, comparing baselines, surveys, recent extensions, or contrastive/opposite approaches.

Avoid query drift. Do not generate queries that are only loosely related to the current paper. Preserve the original user query as one search path. Return only valid JSON.
```

### 10.6 User prompt: paper-aware query planner

```text
Topic title:
{topic_title}

Topic description:
{topic_description}

Original user query:
{original_query}

Current paper profile:
{paper_profile_json}

Requested relation types:
{relation_types_json}

Clarifying answers:
{clarifying_answers_json}

Produce the same JSON schema as the text-based query planner.

Additional rules:
- Generate queries that explicitly use the current paper's task, methods, datasets, limitations, or baselines when available.
- Include at least one query for papers addressing the same problem.
- If limitations are available, include at least one limitation-driven query.
- If datasets are available, include at least one dataset-specific query.
- Do not search by exact current paper title unless the user asks for citing/extension/citation search.
```

---

## 11. Query plan validation rules

Implement strict post-processing in `sanitize_query_plan()`:

```text
1. Ensure JSON object parses.
2. Remove duplicate query variants after lowercasing and normalizing whitespace.
3. Drop queries with fewer than 2 meaningful tokens.
4. Drop queries longer than 18 words.
5. Drop queries containing fabricated-looking citation strings like "Smith 2024" unless present in input.
6. Ensure priority is between 0 and 1.
7. Ensure confidence is between 0 and 1.
8. If no valid query variant remains, fallback to original query + topic description.
9. Always insert original query as a protected query variant with priority 1.0.
10. Cap total query variants by max_query_variants.
```

Recommended fallback plan:

```json
{
  "research_intent": {
    "problem": "",
    "task": "",
    "domain": "",
    "methods": [],
    "modalities": [],
    "datasets": [],
    "metrics": [],
    "target_relation": "general_related_work",
    "what_to_find": "papers related to the original query"
  },
  "facets": [],
  "clarifying_questions": [],
  "query_variants": [
    {
      "query": "<original query>",
      "type": "original",
      "relation_type": null,
      "reason": "Fallback original query.",
      "priority": 1.0,
      "must_include": [],
      "should_include": [],
      "avoid": []
    }
  ],
  "excluded_terms": [],
  "confidence": 0.3,
  "warnings": ["LLM query planning failed; used original query fallback."]
}
```

---

## 12. Scoring formulas

Add a new score component structure. Extend `ScoreBreakdown` in `schemas.py`:

```python
class ScoreBreakdown(BaseModel):
    base_score: float = 0.0
    original_query_score: float = 0.0
    expanded_query_score: float = 0.0
    paper_profile_score: float = 0.0
    relation_score: float = 0.0
    topic_profile_score: float = 0.0
    keyword_score: float = 0.0
    ai_keyword_score: float = 0.0
    facet_coverage_score: float = 0.0
    recency_score: float = 0.0
    final_score: float = 0.0
    weights: dict[str, float] = {}
    matched_queries: list[str] = []
    matched_facets: list[str] = []
```

### 12.1 Mode 1: `simple_live`

Use current scoring exactly, but expose it under `final_score`:

```text
final_score =
  0.40 × base_score
+ 0.15 × topic_profile_score
+ 0.10 × keyword_score
+ 0.35 × ai_keyword_score
```

Mapping:

```text
base_score          = current chunk similarity score
embedding_score     = rename/display as topic_profile_score
keyword_score       = current keyword overlap score
ai_keyword_score    = current AI keyword overlap score
```

### 12.2 Mode 2: `llm_text`

Recommended scoring:

```text
final_score =
  0.25 × original_query_score
+ 0.30 × expanded_query_score
+ 0.15 × facet_coverage_score
+ 0.15 × topic_profile_score
+ 0.10 × keyword_score
+ 0.05 × recency_score
```

Definitions:

```text
original_query_score:
  Max cosine similarity between raw user query embedding and paper title+abstract chunks.

expanded_query_score:
  Max weighted similarity between each query variant embedding and paper chunks.
  Weight each variant by its LLM priority.

facet_coverage_score:
  Fraction of important LLM facets represented in the paper title/abstract.
  Use keyword overlap with facet keywords, weighted by facet importance.

topic_profile_score:
  Similarity between topic/profile embedding and paper chunks or paper metadata.

keyword_score:
  Overlap with extracted terms from query plan, topic keywords, and selected keywords.

recency_score:
  Optional soft boost for newer papers. Use only a small weight to avoid bias.
```

Implementation for `expanded_query_score`:

```python
expanded_query_score = max(
    variant.priority * cosine(embedding(variant.query), embedding(paper_chunk))
    for variant in query_variants
    for paper_chunk in paper_chunks
)
```

Alternative normalized version:

```python
expanded_query_score = weighted_max_or_topk_average(...)
```

Use max initially for simplicity.

### 12.3 Mode 3: `paper_aware`

Recommended scoring:

```text
final_score =
  0.20 × original_query_score
+ 0.20 × expanded_query_score
+ 0.25 × paper_profile_score
+ 0.15 × relation_score
+ 0.10 × topic_profile_score
+ 0.05 × keyword_score
+ 0.05 × recency_score
```

Definitions:

```text
paper_profile_score:
  Similarity between current paper profile and candidate paper metadata.
  Build paper profile text from: problem, task, methods, datasets, limitations, key_terms.

relation_score:
  Measures whether candidate matches selected relation types.
  Example:
    same_dataset: overlap with paper_profile.datasets
    same_method: overlap with paper_profile.methods
    improve_limitation: overlap with paper_profile.limitations + generated limitation queries
    compare_baseline: overlap with paper_profile.baselines
    survey_background: title/abstract contains survey/review/overview terms

topic_profile_score:
  Same as Mode 2.

keyword_score:
  Overlap with paper key terms + query plan keywords.
```

Relation score heuristic:

```python
def compute_relation_score(candidate, paper_profile, relation_types):
    scores = []
    text = normalize(candidate.title + " " + candidate.abstract)

    if "same_dataset" in relation_types:
        scores.append(overlap_score(text, paper_profile["datasets"]))

    if "same_method" in relation_types:
        scores.append(overlap_score(text, paper_profile["methods"]))

    if "compare_baseline" in relation_types:
        scores.append(overlap_score(text, paper_profile["baselines"]))

    if "improve_limitation" in relation_types:
        limitation_terms = paper_profile["limitations"] + paper_profile["future_work"]
        scores.append(overlap_score(text, limitation_terms))

    if "survey_background" in relation_types:
        scores.append(1.0 if any(t in text for t in ["survey", "review", "overview", "systematic review"]) else 0.0)

    return max(scores) if scores else 0.0
```

### 12.4 Mode 4: `hybrid`

Optional formula if combining live + indexed Qdrant:

```text
final_score =
  0.25 × live_score
+ 0.25 × indexed_score
+ 0.20 × expanded_query_score
+ 0.15 × topic_profile_score
+ 0.10 × relation_or_facet_score
+ 0.05 × recency_score
```

If Qdrant index is unavailable, fallback to live planned search.

---

## 13. Search execution details

### 13.1 Candidate retrieval

For each query variant:

```text
candidate_query = variant.query
```

Optionally append a short topic anchor only if the variant is too broad:

```python
if len(candidate_query.split()) < 5 and topic_description:
    candidate_query = f"{candidate_query} {short_topic_anchor}"
```

Do not append the full topic description to every variant, because it may make the query noisy.

### 13.2 Deduplication

Primary key:

```python
(provider, provider_id)
```

Fallback if provider_id missing:

```python
normalized_title + year
```

Keep metadata:

```python
candidate["matched_query_variants"] = [
    {
      "query": variant.query,
      "type": variant.type,
      "priority": variant.priority,
      "relation_type": variant.relation_type
    }
]
```

### 13.3 Cache key fix

Current cache key is too narrow. For planned search, include:

```text
user_id
topic_id
search_mode
original_query
query_plan hash
relation_types
excluded_keywords
top_k
max_candidates_per_query
use_personalization
```

Add helper:

```python
def make_search_cache_key(payload_dict: dict) -> str:
    return json.dumps(payload_dict, sort_keys=True)
```

---

## 14. Frontend changes

Edit `web/src/App.jsx`.

### 14.1 UI controls

Add search mode selector:

```text
Search mode:
[Simple] [LLM Text Planning] [Paper-aware Planning]
```

Add relation type checkboxes for `paper_aware`:

```text
Same problem
Same method
Same dataset
Improve limitation
Compare baseline
Survey/background
Recent extensions
Contrastive approaches
```

Add upload PDF control:

```text
Upload current paper PDF
```

Add query plan preview panel:

```text
Research intent
Facets
Clarifying questions
Generated query variants
Warnings/confidence
```

### 14.2 Suggested frontend state

```javascript
const [searchMode, setSearchMode] = useState("simple_live");
const [paperContext, setPaperContext] = useState(null);
const [queryPlan, setQueryPlan] = useState(null);
const [relationTypes, setRelationTypes] = useState([]);
const [clarifyingAnswers, setClarifyingAnswers] = useState({});
const [showQueryPlan, setShowQueryPlan] = useState(false);
```

### 14.3 Preview plan flow

```javascript
async function previewQueryPlan() {
  const data = await api("/query-plan", "POST", token, {
    topic_id: selectedTopicId,
    query,
    search_mode: searchMode,
    paper_context_id: paperContext?.id || null,
    relation_types: relationTypes,
    clarifying_answers: Object.entries(clarifyingAnswers).map(([id, answer]) => ({
      question_id: id,
      answer,
    })),
    max_query_variants: 8,
  });
  setQueryPlan(data.plan);
}
```

### 14.4 Search flow

Update `runSearch()`:

```javascript
const payload = {
  topic_id: selectedTopicId,
  query,
  top_k: Number(topK),
  search_mode: searchMode,
  use_personalization: usePersonalization,
  excluded_keywords: excludedKeywords,
  ai_extracted_keywords: extractedKeywords,
  use_query_planning: searchMode !== "simple_live",
  relation_types: relationTypes,
  clarifying_answers: Object.entries(clarifyingAnswers).map(([id, answer]) => ({
    question_id: id,
    answer,
  })),
  paper_context_id: paperContext?.id || null,
  query_plan_id: queryPlan?.plan_id || null,
};
```

For `simple_live`, preserve existing keyword extraction behavior.

For `llm_text` and `paper_aware`, the `/search` endpoint can build the plan internally if `query_plan_id` is missing. However, UI should ideally preview it first.

---

## 15. Response transparency in UI

For each result, show:

```text
Final score
Original query match
Expanded query match
Topic profile match
Paper profile match, if paper-aware
Relation score, if paper-aware
Matched query variants
Matched facets
```

This is important because LLM-expanded search can be hard to trust unless the UI shows why a paper appears.

---

## 16. Implementation checklist

### Backend

- [ ] Add `PaperContext` and optional `QueryPlanLog` models.
- [ ] Add schemas for query planning and paper context.
- [ ] Add `paper_context.py` service.
- [ ] Add `query_planning.py` service.
- [ ] Add `multi_query_retrieval.py` service.
- [ ] Add `search_scoring.py` service.
- [ ] Add `POST /paper-context/upload` endpoint.
- [ ] Add `POST /query-plan` endpoint.
- [ ] Update `POST /search` to route by `search_mode`.
- [ ] Keep current `simple_live` path unchanged.
- [ ] Add validation and fallback for malformed LLM JSON.
- [ ] Fix planned search cache key.
- [ ] Add Qdrant API key header to REST search if using Qdrant cloud.

### Frontend

- [ ] Add search mode selector.
- [ ] Add PDF upload for paper-aware mode.
- [ ] Add relation type selector.
- [ ] Add query plan preview button/panel.
- [ ] Show clarifying questions and answer controls.
- [ ] Include `search_mode`, `paper_context_id`, `relation_types`, and `clarifying_answers` in `/search` payload.
- [ ] Show detailed score breakdown.

### Testing

- [ ] Test `simple_live` gives same behavior as before.
- [ ] Test `llm_text` with a short vague query.
- [ ] Test `llm_text` with a long research description.
- [ ] Test `paper_aware` with a PDF upload.
- [ ] Test malformed LLM JSON fallback.
- [ ] Test no OpenAI key fallback.
- [ ] Test deduplication across query variants.
- [ ] Test cache key does not reuse wrong result across different modes.

---

## 17. Example: Mode 2 input/output

User query:

```text
LLM agents for emotion recognition, especially when Disgust performs poorly
```

Expected query variants:

```json
[
  {
    "query": "\"LLM agents\" \"emotion recognition\"",
    "type": "method_specific",
    "relation_type": "same_method",
    "priority": 0.9
  },
  {
    "query": "\"vision language model\" \"dynamic facial expression recognition\"",
    "type": "method_specific",
    "relation_type": "same_problem",
    "priority": 0.85
  },
  {
    "query": "\"multimodal emotion recognition\" \"class imbalance\" disgust",
    "type": "limitation_driven",
    "relation_type": "improve_limitation",
    "priority": 0.8
  },
  {
    "query": "\"facial expression recognition\" minority emotion classes",
    "type": "broad_problem",
    "relation_type": "same_problem",
    "priority": 0.75
  }
]
```

---

## 18. Example: Mode 3 relation-specific queries

Given a PDF profile:

```json
{
  "task": "dynamic facial expression recognition",
  "methods": ["multimodal large language model", "reinforcement learning with verifiable rewards"],
  "datasets": ["DFEW", "MAFW", "RAVDESS"],
  "limitations": ["inaccurate subtitle recognition", "hallucinated reasoning", "weak grounding in video evidence"]
}
```

Expected query variants:

```json
[
  {
    "query": "\"dynamic facial expression recognition\" \"DFEW\" \"MAFW\"",
    "type": "dataset_specific",
    "relation_type": "same_dataset",
    "priority": 0.9
  },
  {
    "query": "\"multimodal emotion recognition\" \"hallucination\" reasoning video",
    "type": "limitation_driven",
    "relation_type": "improve_limitation",
    "priority": 0.85
  },
  {
    "query": "\"subtitle recognition\" \"emotion recognition\" video",
    "type": "limitation_driven",
    "relation_type": "improve_limitation",
    "priority": 0.8
  },
  {
    "query": "\"vision language model\" \"emotion recognition\" video",
    "type": "recent_extension",
    "relation_type": "recent_extensions",
    "priority": 0.75
  }
]
```

---

## 19. Recommended coding order

Implement in this order to reduce risk:

1. Add backend schemas and models.
2. Add paper PDF upload and profile extraction.
3. Add query planner LLM call with JSON validation.
4. Add `/query-plan` endpoint.
5. Add multi-query live retrieval.
6. Add planned scoring formulas.
7. Route `/search` by mode.
8. Add frontend mode selector and query plan preview.
9. Add paper-aware PDF upload UI.
10. Add detailed score breakdown UI.
11. Add tests and fallback paths.

Do not refactor the entire app at once. Keep legacy `simple_live` working after each step.

---

## 20. Key design principle

The LLM should **not** replace retrieval. It should only plan better retrieval.

Correct design:

```text
LLM understands intent → generates controlled query variants → retrieval fetches papers → scoring/reranking decides final results
```

Incorrect design:

```text
LLM directly decides which papers are relevant without retrieval evidence
```

The final system should always preserve:

```text
original query path + expanded query paths + transparent score breakdown
```

This prevents query drift and makes the system easier to debug, evaluate, and explain.
