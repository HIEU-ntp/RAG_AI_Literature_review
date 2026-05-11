# Bugfix and Improvement Guide for LLM-Guided Search Modes

This document records the issues found in the new codebase and provides detailed implementation guidance for fixing them.  
The goal is to make the project correctly support the requested workflow:

> Use an LLM to analyze either (1) the user's text description or (2) an uploaded PDF/current paper, generate clarifying/contrastive questions, generate suitable search queries, retrieve papers with multi-query search, and rerank them with mode-specific scoring.

---

## 0. Current Overall Status

The new codebase has added the right architectural skeleton, including:

```text
src/research_rag/services/query_planning.py
src/research_rag/services/multi_query_retrieval.py
src/research_rag/services/paper_context.py
src/research_rag/services/search_scoring.py
```

It also added new search modes:

```python
SearchMode = Literal["simple_live", "llm_text", "paper_aware", "hybrid"]
```

However, several important parts are incomplete or disconnected:

```text
- Frontend still sends the old search_mode="live".
- Mode 2 only performs multi-query search but does not fully apply mode-specific scoring.
- Mode 3 extracts or stores PDF context incompletely and does not truly use paper profile in query planning.
- search_scoring.py exists but is not connected to the retrieval pipeline.
- Personalization, excluded keywords, and AI extracted keywords are not consistently applied in Mode 2/3.
- Hybrid mode is currently a placeholder.
- Query plan logging and frontend support are incomplete.
```

---

# 1. Frontend Search Mode Bug

## Problem

In `web/src/App.jsx`, the frontend still sends:

```javascript
search_mode: "live"
```

But the backend now expects only:

```text
simple_live
llm_text
paper_aware
hybrid
```

This can cause the `/search` endpoint to fail with a `422 Unprocessable Entity` error.

## Where to Fix

```text
web/src/App.jsx
```

Search for:

```javascript
search_mode: "live"
```

## What to Change

At minimum, replace:

```javascript
search_mode: "live"
```

with:

```javascript
search_mode: "simple_live"
```

## Recommended Better Fix

Add a state variable:

```javascript
const [searchMode, setSearchMode] = useState("simple_live");
```

Add a UI selector:

```jsx
<select value={searchMode} onChange={(e) => setSearchMode(e.target.value)}>
  <option value="simple_live">Simple Search</option>
  <option value="llm_text">LLM Text Search</option>
  <option value="paper_aware">Paper-Aware Search</option>
  <option value="hybrid">Hybrid Search</option>
</select>
```

Then send:

```javascript
search_mode: searchMode,
use_query_planning: searchMode === "llm_text" || searchMode === "paper_aware" || searchMode === "hybrid",
```

## Expected Result

The frontend should no longer send an invalid search mode. Users should be able to choose between the newly implemented search modes.

---

# 2. Missing Frontend UI for New Workflow

## Problem

The backend has new features, but the frontend does not expose them. Users cannot properly use:

```text
- LLM text-based query planning
- PDF upload
- paper-aware search
- query plan preview
- clarifying questions
- relation type selection
```

## Where to Fix

```text
web/src/App.jsx
```

Or create modular components:

```text
web/src/components/SearchModeSelector.jsx
web/src/components/QueryPlanPreview.jsx
web/src/components/PaperContextUpload.jsx
web/src/components/ClarifyingQuestions.jsx
web/src/components/RelationTypeSelector.jsx
```

## What to Add

### 2.1 Search Mode Selector

Add a selector for:

```text
simple_live
llm_text
paper_aware
hybrid
```

### 2.2 PDF Upload UI

Only show this when:

```javascript
searchMode === "paper_aware" || searchMode === "hybrid"
```

The UI should call:

```text
POST /paper-context/upload
```

and store the returned `paper_context_id`.

Example state:

```javascript
const [paperContextId, setPaperContextId] = useState(null);
const [uploadedPaperName, setUploadedPaperName] = useState("");
```

### 2.3 Query Plan Preview

Before search, optionally call:

```text
POST /query-plan
```

Display:

```text
- primary goal
- problem scope
- key terms
- query variants
- clarifying questions
- warnings
- confidence
```

### 2.4 Clarifying Questions

If the query plan returns questions, show them to the user and collect answers:

```javascript
const [clarifyingAnswers, setClarifyingAnswers] = useState({});
```

Then send to `/search`:

```javascript
clarifying_answers: clarifyingAnswers
```

### 2.5 Relation Types

For paper-aware mode, allow the user to choose what kind of related papers they want:

```text
same_problem
same_method
same_dataset
same_baseline
limitation_driven
survey
recent_extension
```

Send:

```javascript
relation_types: selectedRelationTypes
```

## Expected Result

The UI should let the user actually use the newly designed search modes instead of only calling the default search endpoint.

---

# 3. Query Planning Bug: Original Query Is Not Guaranteed to Be Preserved

## Problem

In `query_planning.py`, the code likely has logic similar to:

```python
seen_queries = {original_query.lower()}

...

if original_query.lower() not in seen_queries:
    query_variants.insert(0, original_variant)
```

Because `original_query.lower()` is already in `seen_queries`, this condition is always false.  
As a result, the original user query may not be included in the final query variants unless the LLM happens to generate it.

This is dangerous because it can cause query drift.

## Where to Fix

```text
src/research_rag/services/query_planning.py
```

Function:

```python
build_query_plan(...)
```

## What to Change

Change the query variant construction logic so that the original query is always inserted first.

## Suggested Fix

```python
original_query_clean = original_query.strip()
original_query_key = original_query_clean.lower()

original_variant = QueryVariant(
    query=original_query_clean,
    purpose="original_user_query",
    facet="original",
    weight=1.0,
    source="user",
    reason="The original user query is preserved to prevent query drift."
)

query_variants = [original_variant]
seen_queries = {original_query_key}

for raw_variant in plan_dict.get("query_variants", []):
    query_text = (raw_variant.get("query") or "").strip()
    query_key = query_text.lower()

    if not query_text:
        continue

    if query_key in seen_queries:
        continue

    seen_queries.add(query_key)

    query_variants.append(
        QueryVariant(
            query=query_text,
            purpose=raw_variant.get("purpose", "expanded_retrieval"),
            facet=raw_variant.get("facet", "general"),
            weight=float(raw_variant.get("weight", 0.7)),
            source="llm",
            reason=raw_variant.get("reason", "")
        )
    )
```

## Expected Result

Every LLM-generated plan must include the original user query as the first query variant.

---

# 4. Paper Upload Does Not Extract and Store Paper Profile

## Problem

The endpoint:

```text
POST /paper-context/upload
```

currently extracts text from the uploaded PDF and stores it, but it appears to store:

```python
paper_profile_json = "{}"
```

This means the PDF is not fully analyzed at upload time. Later, paper-aware search lacks a high-quality paper profile.

## Where to Fix

```text
src/research_rag/api.py
```

Endpoint:

```python
@app.post("/paper-context/upload")
```

Possibly also:

```text
src/research_rag/services/paper_context.py
```

## What to Change

After extracting PDF text, call the LLM-based paper profile extractor:

```python
paper_profile = extract_paper_profile(
    topic_title=topic.title,
    topic_description=topic.description,
    filename=file.filename,
    pdf_text=extracted_text,
)
```

Then store:

```python
paper_profile_json = paper_profile.model_dump_json()
```

## Suggested Fix

```python
extracted_text = extract_text_from_pdf_bytes(file_bytes)

if not extracted_text or len(extracted_text.strip()) < 500:
    raise HTTPException(
        status_code=400,
        detail="The uploaded PDF does not contain enough extractable text."
    )

paper_profile = extract_paper_profile(
    topic_title=topic.title,
    topic_description=topic.description,
    filename=file.filename,
    pdf_text=extracted_text,
)

paper_ctx = PaperContext(
    user_id=current_user.id,
    topic_id=payload.topic_id,
    filename=file.filename,
    extracted_text=extracted_text,
    paper_profile_json=paper_profile.model_dump_json(),
)

db.add(paper_ctx)
db.commit()
db.refresh(paper_ctx)
```

## Expected Result

Every uploaded PDF should produce a stored `paper_profile_json` that can be reused by paper-aware search without reprocessing the PDF every time.

---

# 5. Paper-Aware Mode Does Not Actually Use Paper Profile in Query Planning

## Problem

In paper-aware mode, the code may extract a `paper_profile`, but `build_query_plan()` does not receive it.

Current signature may be similar to:

```python
build_query_plan(
    topic_title=...,
    topic_description=...,
    original_query=...,
    clarifying_answers=...,
    relation_types=...,
    max_query_variants=...
)
```

This means the LLM generates queries only from the user query and topic, not from the uploaded paper.

## Where to Fix

```text
src/research_rag/services/query_planning.py
src/research_rag/api.py
```

## What to Change

Modify `build_query_plan()` to accept:

```python
paper_profile: PaperProfile | None = None
```

## Suggested Function Signature

```python
def build_query_plan(
    *,
    topic_title: str,
    topic_description: str,
    original_query: str,
    search_mode: str = "llm_text",
    paper_profile: Optional[PaperProfile] = None,
    clarifying_answers: Optional[dict] = None,
    relation_types: Optional[list[str]] = None,
    max_query_variants: int = 8,
) -> QueryPlan:
    ...
```

## Update the Prompt

When `paper_profile` is provided, include it in the prompt:

```text
CURRENT PAPER PROFILE:
Title: {paper_profile.title}
Problem: {paper_profile.problem}
Task: {paper_profile.task}
Domain: {paper_profile.domain}
Methods: {paper_profile.methods}
Datasets: {paper_profile.datasets}
Metrics: {paper_profile.metrics}
Baselines: {paper_profile.baselines}
Limitations: {paper_profile.limitations}
Future Work: {paper_profile.future_work}
Key Terms: {paper_profile.key_terms}
```

Add instruction:

```text
When a current paper profile is provided, generate query variants that are explicitly related to the paper. 
Prioritize the selected relation types:
- same_problem: papers solving the same problem
- same_method: papers using similar methods
- same_dataset: papers using the same datasets or benchmarks
- limitation_driven: papers addressing the paper's limitations
- survey: surveys or reviews of this research area
```

## Update API Call

In `api.py`, paper-aware branch should call:

```python
query_plan = build_query_plan(
    topic_title=topic.title,
    topic_description=topic.description,
    original_query=payload.query,
    search_mode=payload.search_mode,
    paper_profile=paper_profile,
    clarifying_answers=payload.clarifying_answers,
    relation_types=payload.relation_types,
    max_query_variants=payload.max_query_variants,
)
```

## Expected Result

Paper-aware query variants should be based on the actual PDF profile, not only on the user's text query.

---

# 6. Paper-Aware Branch Has Runtime Logic Bugs

## Problem

The paper-aware branch appears to use variables incorrectly:

```python
paper_context = None

if payload.paper_context_id:
    paper_context_row = ...
    if paper_context_row:
        ...
if not paper_context and not paper_profile:
    raise HTTPException(...)
```

Issues:

```text
- paper_context is never assigned from paper_context_row.
- paper_profile may be referenced before assignment.
- If paper_context_id is missing, error handling is unclear.
- If stored paper_profile_json exists, it should be reused instead of re-extracting every time.
```

## Where to Fix

```text
src/research_rag/api.py
```

Inside:

```python
@app.post("/search")
```

Paper-aware branch.

## Suggested Fix

```python
paper_profile = None
paper_context_row = None

if payload.search_mode == "paper_aware":
    if not payload.paper_context_id:
        raise HTTPException(
            status_code=400,
            detail="paper_context_id is required for paper_aware mode."
        )

    paper_context_row = (
        db.query(PaperContext)
        .filter(
            PaperContext.id == payload.paper_context_id,
            PaperContext.user_id == current_user.id,
            PaperContext.topic_id == payload.topic_id,
        )
        .first()
    )

    if not paper_context_row:
        raise HTTPException(
            status_code=404,
            detail="Paper context not found for this user and topic."
        )

    if paper_context_row.paper_profile_json and paper_context_row.paper_profile_json != "{}":
        paper_profile = PaperProfile(**json.loads(paper_context_row.paper_profile_json))
    else:
        paper_profile = extract_paper_profile(
            topic_title=topic.title,
            topic_description=topic.description,
            filename=paper_context_row.filename,
            pdf_text=paper_context_row.extracted_text,
        )
        paper_context_row.paper_profile_json = paper_profile.model_dump_json()
        db.commit()
```

## Expected Result

Paper-aware search should fail clearly if no paper context is provided, reuse stored profiles when available, and avoid unbound variable errors.

---

# 7. `search_scoring.py` Is Not Connected to the Retrieval Pipeline

## Problem

The file:

```text
src/research_rag/services/search_scoring.py
```

defines scoring functions such as:

```python
compute_mode1_score()
compute_mode2_score()
compute_mode3_score()
compute_recency_score()
```

But these functions are not called in the actual retrieval pipeline.

As a result, the formulas exist in code but do not affect search results.

## Where to Fix

```text
src/research_rag/services/multi_query_retrieval.py
src/research_rag/api.py
```

## What to Change

After candidate papers are retrieved and deduplicated, call the appropriate scoring function based on search mode.

## Required Mode 2 Formula

For `llm_text` mode:

```text
final_score =
0.25 × original_query_score
+ 0.30 × expanded_query_score
+ 0.15 × facet_coverage_score
+ 0.15 × topic_profile_score
+ 0.10 × keyword_score
+ 0.05 × recency_score
```

## Required Mode 3 Formula

For `paper_aware` mode:

```text
final_score =
0.20 × original_query_score
+ 0.25 × expanded_query_score
+ 0.25 × paper_profile_score
+ 0.15 × relation_score
+ 0.10 × topic_profile_score
+ 0.05 × recency_score
```

## Suggested Integration

In `planned_multi_query_search()`:

```python
from research_rag.services.search_scoring import (
    compute_mode2_score,
    compute_mode3_score,
)

...

for candidate in merged_candidates:
    if mode == "llm_text":
        candidate.final_score, candidate.score_breakdown = compute_mode2_score(
            paper=candidate.paper,
            original_query=original_query,
            query_plan=query_plan,
            topic_profile=topic_profile,
            ai_extracted_keywords=ai_extracted_keywords,
        )

    elif mode == "paper_aware":
        candidate.final_score, candidate.score_breakdown = compute_mode3_score(
            paper=candidate.paper,
            original_query=original_query,
            query_plan=query_plan,
            paper_profile=paper_profile,
            topic_profile=topic_profile,
        )
```

Sort by:

```python
results.sort(key=lambda x: x.final_score, reverse=True)
```

## Expected Result

The scores returned to the frontend should reflect the correct mode-specific formula.

---

# 8. Multi-Query Retrieval Does Not Use `paper_profile`

## Problem

`planned_multi_query_search()` accepts:

```python
paper_profile: Optional[PaperProfile] = None
```

but does not actually use it.

## Where to Fix

```text
src/research_rag/services/multi_query_retrieval.py
```

## What to Change

Use `paper_profile` in two places:

```text
1. In paper-aware scoring.
2. Optionally, in query generation or additional search expansion.
```

## Recommended Minimal Fix

Do not use `paper_profile` directly for retrieval inside `planned_multi_query_search()`. Instead:

```text
- Ensure `paper_profile` is already used inside `build_query_plan()`.
- Use `paper_profile` inside `compute_mode3_score()`.
```

Example:

```python
if mode == "paper_aware" and paper_profile:
    final_score, score_breakdown = compute_mode3_score(
        paper=paper,
        query_plan=query_plan,
        paper_profile=paper_profile,
        topic_profile=topic_profile,
        original_query=original_query,
    )
```

## Expected Result

Paper-aware mode should rank papers higher when they match the uploaded paper's problem, task, method, dataset, limitation, or selected relation types.

---

# 9. Personalization Is Not Applied in Mode 2/3

## Problem

Mode 1 still uses topic profile and personalization through `live_rag_search()`.  
However, Mode 2/3 use `planned_multi_query_search()` and appear to ignore:

```text
- topic_profile
- saved paper profile
- annotation keywords
- AI extracted keywords
- excluded keywords
- use_personalization
```

This makes Mode 2/3 less personalized than Mode 1.

## Where to Fix

```text
src/research_rag/api.py
src/research_rag/services/multi_query_retrieval.py
src/research_rag/services/search_scoring.py
```

## What to Change

### 9.1 Pass Topic Profile Into Multi-Query Retrieval

In `api.py`:

```python
topic_profile = build_topic_profile(db, current_user.id, topic.id)

results = planned_multi_query_search(
    ...,
    topic_profile=topic_profile,
    ai_extracted_keywords=payload.ai_extracted_keywords,
    excluded_keywords=payload.excluded_keywords,
    use_personalization=payload.use_personalization,
)
```

### 9.2 Apply Excluded Keywords

In `multi_query_retrieval.py`, filter out papers containing excluded terms in title/abstract:

```python
def contains_excluded_terms(paper: dict, excluded_keywords: list[str]) -> bool:
    text = f"{paper.get('title', '')} {paper.get('abstract', '')}".lower()
    return any(term.lower() in text for term in excluded_keywords or [])
```

Before scoring:

```python
if contains_excluded_terms(candidate.paper, excluded_keywords):
    continue
```

### 9.3 Use AI Extracted Keywords in Scoring

In Mode 2:

```python
keyword_score = compute_keyword_overlap(
    paper_text,
    query_plan.key_terms + ai_extracted_keywords + topic_profile.keywords
)
```

### 9.4 Respect `use_personalization`

If false:

```python
topic_profile_score = 0.0
```

or adjust weights by redistributing to original/expanded query scores.

## Expected Result

Mode 2/3 should preserve the personalization advantages of the original app while adding LLM-guided query expansion.

---

# 10. `max_candidates_per_query` Exists but Is Not Used

## Problem

The schema contains something like:

```python
max_candidates_per_query
```

but retrieval hardcodes values such as:

```python
source_limit = 20
```

## Where to Fix

```text
src/research_rag/schemas.py
src/research_rag/api.py
src/research_rag/services/multi_query_retrieval.py
```

## What to Change

Make `max_candidates_per_query` part of the request schema and pass it into retrieval.

## Suggested Schema

```python
max_query_variants: int = Field(default=8, ge=1, le=15)
max_candidates_per_query: int = Field(default=20, ge=5, le=50)
```

## Suggested API Call

```python
results = planned_multi_query_search(
    ...,
    max_candidates_per_query=payload.max_candidates_per_query,
)
```

## Suggested Retrieval Change

Replace hardcoded:

```python
source_limit=20
```

with:

```python
source_limit=max_candidates_per_query
```

## Expected Result

The API request should control how many papers are retrieved per generated query.

---

# 11. `max_query_variants` Is Hardcoded

## Problem

In `/search`, the code may hardcode:

```python
max_query_variants = 8
```

This ignores frontend/user configuration.

## Where to Fix

```text
src/research_rag/schemas.py
src/research_rag/api.py
```

## What to Change

Add this field to `SearchRequest`:

```python
max_query_variants: int = Field(default=8, ge=1, le=15)
```

Use:

```python
max_query_variants=payload.max_query_variants
```

instead of hardcoding.

## Expected Result

The number of LLM-generated queries should be configurable.

---

# 12. Query Minimum Length Is Too Strict

## Problem

The backend may define:

```python
query: str = Field(min_length=5)
```

This rejects valid short queries such as:

```text
RAG
LLM
BERT
CNN
VLM
```

## Where to Fix

```text
src/research_rag/schemas.py
```

## What to Change

Use:

```python
query: str = Field(min_length=1)
```

Optionally add trimming validation:

```python
@field_validator("query")
@classmethod
def query_must_not_be_blank(cls, v: str) -> str:
    if not v.strip():
        raise ValueError("Query cannot be blank.")
    return v.strip()
```

## Expected Result

Short but valid research queries should be accepted.

---

# 13. Clarifying Questions Schema Is Too Weak

## Problem

The current `ClarifyingQuestion` schema may only include:

```python
id
question
required
```

But the desired workflow needs:

```text
reason
options
expected_answer_type
```

Without these, the frontend cannot guide users properly.

## Where to Fix

```text
src/research_rag/schemas.py
src/research_rag/services/query_planning.py
web/src/App.jsx or components/ClarifyingQuestions.jsx
```

## What to Change

Update schema:

```python
class ClarifyingQuestion(BaseModel):
    id: str
    question: str
    reason: str = ""
    options: list[str] = Field(default_factory=list)
    required: bool = False
    expected_answer_type: Literal["single_choice", "multi_choice", "free_text"] = "free_text"
```

Update prompt to require this structure:

```text
Each clarifying question must include:
- id
- question
- reason
- options
- required
- expected_answer_type
```

## Expected Result

The UI can show meaningful clarification prompts and send structured answers back to the backend.

---

# 14. Query Plan Logging Is Incomplete

## Problem

`QueryPlanLog` appears to store only high-level fields, such as:

```text
plan_id
primary_goal
problem_scope
key_terms
confidence
```

This is insufficient for debugging and evaluating query planning.

## Where to Fix

```text
src/research_rag/models.py
src/research_rag/api.py
```

Possibly migration logic if using Alembic.

## What to Add

Store:

```text
user_id
topic_id
search_mode
paper_context_id
original_query
primary_goal
problem_scope
key_terms_json
query_variants_json
clarifying_questions_json
clarifying_answers_json
relation_types_json
warnings_json
confidence
created_at
```

## Suggested Model Fields

```python
class QueryPlanLog(Base):
    __tablename__ = "query_plan_logs"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    topic_id = Column(Integer, ForeignKey("research_topics.id"), nullable=False)
    paper_context_id = Column(Integer, ForeignKey("paper_contexts.id"), nullable=True)

    search_mode = Column(String, nullable=False)
    original_query = Column(Text, nullable=False)

    primary_goal = Column(Text, nullable=True)
    problem_scope = Column(Text, nullable=True)
    key_terms_json = Column(Text, nullable=True)
    query_variants_json = Column(Text, nullable=True)
    clarifying_questions_json = Column(Text, nullable=True)
    clarifying_answers_json = Column(Text, nullable=True)
    relation_types_json = Column(Text, nullable=True)
    warnings_json = Column(Text, nullable=True)

    confidence = Column(Float, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
```

## Expected Result

Developers can inspect which query plan generated which paper results and debug query drift or poor retrieval.

---

# 15. Mode 2 Scoring Formula Must Be Implemented Explicitly

## Problem

Mode 2 is intended to use LLM-generated query variants, but the current code mostly sorts by existing `relevance_score`.

## Where to Fix

```text
src/research_rag/services/search_scoring.py
src/research_rag/services/multi_query_retrieval.py
```

## Required Formula

```text
Mode 2 final_score =
0.25 × original_query_score
+ 0.30 × expanded_query_score
+ 0.15 × facet_coverage_score
+ 0.15 × topic_profile_score
+ 0.10 × keyword_score
+ 0.05 × recency_score
```

## Component Definitions

### original_query_score

Similarity between the original user query and paper title/abstract.

```python
original_query_score = max_cosine_similarity(
    embed(original_query),
    embed_chunks(paper.title + " " + paper.abstract)
)
```

### expanded_query_score

Weighted max or average score from LLM-generated query variants.

```python
expanded_query_score = max(
    variant.weight * similarity(variant.query, paper_text)
    for variant in query_plan.query_variants
    if variant.source == "llm"
)
```

### facet_coverage_score

How many distinct facets are matched by this paper.

Example facets:

```text
problem
method
dataset
metric
limitation
survey
```

Suggested formula:

```python
facet_coverage_score = matched_facets / total_facets
```

### topic_profile_score

Similarity or overlap between the paper and the topic/user profile.

```python
topic_profile_score = cosine(topic_profile.embedding, paper_embedding)
```

or fallback keyword overlap.

### keyword_score

Overlap between paper text and:

```text
query_plan.key_terms
AI extracted keywords
topic profile keywords
annotation keywords
```

### recency_score

Normalize publication year:

```python
recency_score = compute_recency_score(paper.year)
```

## Expected Result

Mode 2 should not merely return papers from many queries. It should rank them according to the intended LLM-guided scoring formula.

---

# 16. Mode 3 Scoring Formula Must Be Implemented Explicitly

## Problem

Paper-aware mode currently does not rank results based on actual similarity to the uploaded/current paper.

## Where to Fix

```text
src/research_rag/services/search_scoring.py
src/research_rag/services/multi_query_retrieval.py
```

## Required Formula

```text
Mode 3 final_score =
0.20 × original_query_score
+ 0.25 × expanded_query_score
+ 0.25 × paper_profile_score
+ 0.15 × relation_score
+ 0.10 × topic_profile_score
+ 0.05 × recency_score
```

## Component Definitions

### paper_profile_score

Measure match between candidate paper and the uploaded paper profile.

Use fields:

```text
problem
task
domain
methods
datasets
metrics
baselines
limitations
future_work
key_terms
```

Suggested implementation:

```python
profile_terms = []
profile_terms.extend(paper_profile.methods)
profile_terms.extend(paper_profile.datasets)
profile_terms.extend(paper_profile.metrics)
profile_terms.extend(paper_profile.baselines)
profile_terms.extend(paper_profile.limitations)
profile_terms.extend(paper_profile.key_terms)

paper_profile_score = compute_keyword_overlap(candidate_text, profile_terms)
```

Optionally combine with embedding:

```python
paper_profile_score =
0.6 × embedding_similarity(paper_profile_summary, candidate_text)
+ 0.4 × keyword_overlap(candidate_text, profile_terms)
```

### relation_score

Depends on selected relation types.

Examples:

```python
if "same_dataset" in relation_types:
    score += overlap(candidate_text, paper_profile.datasets)

if "same_method" in relation_types:
    score += overlap(candidate_text, paper_profile.methods)

if "limitation_driven" in relation_types:
    score += overlap(candidate_text, paper_profile.limitations + paper_profile.future_work)

if "survey" in relation_types:
    score += has_survey_terms(candidate_title)
```

Normalize to `[0, 1]`.

## Expected Result

Paper-aware mode should prioritize papers that are academically related to the uploaded PDF according to the selected relation type.

---

# 17. Hybrid Mode Is Only a Placeholder

## Problem

`hybrid_planned_search()` likely contains:

```python
# TODO: Add Qdrant indexed search when fully integrated
return planned_multi_query_search(...)
```

This means hybrid mode is not truly hybrid.

## Where to Fix

```text
src/research_rag/services/multi_query_retrieval.py
src/research_rag/services/retrieval.py
src/research_rag/api.py
```

## What Hybrid Mode Should Do

Hybrid mode should combine:

```text
1. Live search from Semantic Scholar/arXiv
2. Indexed search from Qdrant
3. Optional paper-aware/profile-based reranking
```

## Suggested Hybrid Pipeline

```text
query_plan
→ for each query variant:
    → live retrieval
    → indexed Qdrant retrieval
→ merge results
→ deduplicate by DOI/provider_id/title
→ compute mode-specific score
→ sort
→ return top_k
```

## Suggested Implementation

```python
live_results = planned_multi_query_search(
    query_plan=query_plan,
    retrieval_backend="live",
    ...
)

indexed_results = planned_multi_query_search(
    query_plan=query_plan,
    retrieval_backend="qdrant",
    ...
)

merged = merge_and_deduplicate([live_results, indexed_results])

reranked = score_candidates(
    merged,
    mode="hybrid",
    query_plan=query_plan,
    paper_profile=paper_profile,
    topic_profile=topic_profile,
)
```

## Expected Result

Hybrid mode should actually combine external live sources and local vector index results.

---

# 18. Deduplication Should Be More Robust

## Problem

Multi-query retrieval can retrieve the same paper multiple times across query variants and sources.

If deduplication only uses provider ID, duplicates may remain when the same paper appears in both Semantic Scholar and arXiv.

## Where to Fix

```text
src/research_rag/services/multi_query_retrieval.py
```

## What to Change

Deduplicate by priority:

```text
1. DOI
2. arXiv ID
3. Semantic Scholar paper ID
4. normalized title
```

## Suggested Helper

```python
def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()

def paper_dedupe_key(paper: dict) -> str:
    if paper.get("doi"):
        return f"doi:{paper['doi'].lower()}"
    if paper.get("arxiv_id"):
        return f"arxiv:{paper['arxiv_id'].lower()}"
    if paper.get("semantic_scholar_id"):
        return f"s2:{paper['semantic_scholar_id']}"
    return f"title:{normalize_title(paper.get('title', ''))}"
```

When duplicates are found, keep:

```text
- the highest score
- union of sources
- union of matched query variants
- richer metadata
```

## Expected Result

Search results should not contain repeated versions of the same paper.

---

# 19. Score Breakdown Should Be Returned to Frontend

## Problem

The frontend currently shows the old score breakdown:

```text
base_score
embedding_score
keyword_score
ai_keyword_score
```

But Mode 2 and Mode 3 use different components.

## Where to Fix

```text
src/research_rag/schemas.py
src/research_rag/services/multi_query_retrieval.py
web/src/App.jsx
```

## What to Change

Each search result should include:

```json
{
  "relevance_score": 0.82,
  "score_breakdown": {
    "mode": "paper_aware",
    "original_query_score": 0.72,
    "expanded_query_score": 0.81,
    "paper_profile_score": 0.88,
    "relation_score": 0.76,
    "topic_profile_score": 0.64,
    "recency_score": 0.90,
    "final_score": 0.82
  },
  "matched_query_variants": [
    {
      "query": "...",
      "facet": "limitation",
      "score": 0.81
    }
  ]
}
```

## Frontend Change

In the score modal, display different breakdowns depending on:

```javascript
result.score_breakdown.mode
```

## Expected Result

Users can understand why a paper was ranked highly in each mode.

---

# 20. Need Safety Rules Against Query Drift and Hallucinated Keywords

## Problem

LLM-generated queries can drift away from the user's actual intent or introduce non-existent terms.

## Where to Fix

```text
src/research_rag/services/query_planning.py
```

Prompt and post-processing.

## Rules to Add to the System Prompt

```text
You are a conservative academic search query planner.
Do not invent datasets, methods, authors, or benchmark names unless they are explicitly present in the user's description, topic, or provided paper profile.
Always preserve the original query as the first query variant.
Generate multiple focused query variants instead of one overly broad query.
Each generated query must be traceable to either:
- the user query,
- the topic description,
- the uploaded paper profile,
- or the selected relation types.
If uncertain, produce a clarifying question instead of inventing specificity.
Avoid vague generic queries such as "AI research" or "machine learning paper".
```

## Post-Processing Rules

Add code checks:

```python
def validate_query_variant(variant: QueryVariant, allowed_terms: set[str]) -> QueryVariant:
    # Optional: flag query if it contains many terms not seen in input/paper profile.
    ...
```

At minimum, add warnings:

```python
warnings.append("Some generated queries include terms not found in the original input or paper profile.")
```

## Expected Result

The system should reduce hallucinated or off-topic queries.

---

# 21. LLM Output Should Be Strict JSON

## Problem

If LLM output is not strict JSON, parsing may fail or silently produce bad query plans.

## Where to Fix

```text
src/research_rag/services/query_planning.py
src/research_rag/services/paper_context.py
```

## What to Change

Use strict JSON instructions:

```text
Return exactly one valid JSON object.
Do not include markdown fences.
Do not include explanations outside JSON.
```

Add robust parsing fallback:

```python
def parse_json_object(raw: str) -> dict:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            return json.loads(raw[start:end + 1])
        raise
```

## Expected Result

Query planning and paper profile extraction should be more reliable.

---

# 22. Paper Profile Schema Should Be Richer

## Problem

Paper-aware mode needs structured information from the PDF. A weak profile will lead to weak paper-aware queries.

## Where to Fix

```text
src/research_rag/schemas.py
src/research_rag/services/paper_context.py
```

## Suggested PaperProfile Schema

```python
class PaperProfile(BaseModel):
    title: str = ""
    abstract_summary: str = ""
    problem: str = ""
    task: str = ""
    domain: str = ""
    methods: list[str] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    baselines: list[str] = Field(default_factory=list)
    key_terms: list[str] = Field(default_factory=list)
    contributions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    future_work: list[str] = Field(default_factory=list)
    related_work_seeds: list[str] = Field(default_factory=list)
    search_intent_suggestions: list[str] = Field(default_factory=list)
    confidence: float = 0.0
```

## Expected Result

The paper profile should contain enough information to support relation-aware query generation.

---

# 23. PDF Text Extraction Should Be More Controlled

## Problem

Sending the full PDF text directly to the LLM can be expensive and noisy.

## Where to Fix

```text
src/research_rag/services/paper_context.py
```

## What to Change

Before calling the LLM, create a condensed paper context:

```text
- title/abstract if available
- introduction excerpts
- method section excerpts
- experiment/dataset snippets
- limitation/conclusion excerpts
- references/related work headings if useful
```

## Suggested Helper

```python
def build_llm_paper_context(full_text: str, max_chars: int = 30000) -> str:
    sections = extract_likely_sections(full_text)

    selected = []
    for name in ["abstract", "introduction", "method", "experiments", "limitations", "conclusion"]:
        if name in sections:
            selected.append(f"## {name}\n{sections[name][:5000]}")

    context = "\n\n".join(selected)

    if len(context) < 3000:
        context = full_text[:max_chars]

    return context[:max_chars]
```

## Expected Result

Paper profile extraction should be cheaper and more accurate.

---

# 24. Need Search Event Logging for Query Variants

## Problem

The app currently logs search events, but it likely does not log which generated query variants produced which results.

## Where to Fix

```text
src/research_rag/models.py
src/research_rag/api.py
src/research_rag/services/multi_query_retrieval.py
```

## What to Log

For each result:

```text
- search_id
- query_plan_id
- original query
- generated query variant
- source
- candidate paper id/title
- pre-rerank score
- final score
- matched facets
```

## Why This Matters

This lets the system learn later:

```text
- Which generated queries produce saved papers?
- Which query variants are noisy?
- Which relation types work best?
```

## Expected Result

Future personalization and evaluation can use real user feedback.

---

# 25. Literature Review Generation Should Use Search Mode Metadata

## Problem

If papers are retrieved using Mode 2/3, the literature review generator should know why papers were retrieved.

## Where to Fix

```text
src/research_rag/services/literature_review.py
src/research_rag/api.py
```

## What to Add

When generating a literature review, include paper metadata:

```text
- matched query variants
- relation type
- score breakdown
- paper profile match explanation
- user annotations
```

## Suggested Prompt Addition

```text
For each saved paper, use the provided retrieval metadata to explain how it relates to the user's topic or uploaded seed paper. 
Do not overstate relatedness. If a paper was retrieved mainly because it matches a dataset or method, say so clearly.
```

## Expected Result

The generated literature review should be more grounded and aligned with the search process.

---

# 26. Backend Response Schema Should Include Query Plan

## Problem

After search, the frontend needs to display the generated plan. If `/search` returns only results, the frontend must separately call `/query-plan`.

## Where to Fix

```text
src/research_rag/schemas.py
src/research_rag/api.py
```

## What to Change

Return:

```json
{
  "results": [...],
  "query_plan": {...},
  "search_mode": "llm_text",
  "warnings": [...]
}
```

or create a response schema:

```python
class SearchResponse(BaseModel):
    results: list[SearchResult]
    query_plan: Optional[QueryPlan] = None
    search_mode: SearchMode
    warnings: list[str] = Field(default_factory=list)
```

## Expected Result

The frontend can display query plan information after each LLM-guided search.

---

# 27. Need Error Handling for LLM Failure

## Problem

If LLM query planning fails, search should not crash completely.

## Where to Fix

```text
src/research_rag/api.py
src/research_rag/services/query_planning.py
src/research_rag/services/paper_context.py
```

## What to Change

For Mode 2:

```python
try:
    query_plan = build_query_plan(...)
except Exception as e:
    logger.exception("Query planning failed")
    query_plan = build_fallback_query_plan(original_query=payload.query)
```

For Mode 3:

```python
try:
    paper_profile = ...
except Exception:
    if payload.search_mode == "paper_aware":
        raise HTTPException(
            status_code=500,
            detail="Failed to extract paper profile for paper-aware search."
        )
```

## Fallback Query Plan

```python
def build_fallback_query_plan(original_query: str) -> QueryPlan:
    return QueryPlan(
        primary_goal="Fallback search using original query",
        problem_scope="Unknown",
        key_terms=[],
        query_variants=[
            QueryVariant(
                query=original_query,
                purpose="original_user_query",
                facet="original",
                weight=1.0,
                source="user",
                reason="Fallback because LLM query planning failed."
            )
        ],
        clarifying_questions=[],
        warnings=["LLM query planning failed; fallback to original query."],
        confidence=0.0,
    )
```

## Expected Result

Search remains usable even when LLM services fail.

---

# 28. Testing Checklist

## Backend Tests

Add tests under:

```text
tests/test_query_planning.py
tests/test_paper_context.py
tests/test_multi_query_retrieval.py
tests/test_search_modes.py
```

### Required Tests

```text
1. simple_live accepts search_mode="simple_live".
2. frontend legacy value "live" is rejected or mapped safely.
3. build_query_plan always includes original query first.
4. LLM text mode returns query_plan and results.
5. paper-aware mode rejects missing paper_context_id.
6. paper-aware mode loads stored paper_profile_json.
7. paper-aware mode calls extract_paper_profile when profile is missing.
8. mode2 scoring function is called during llm_text search.
9. mode3 scoring function is called during paper_aware search.
10. excluded keywords remove matching papers.
11. max_query_variants is respected.
12. max_candidates_per_query is respected.
13. duplicate papers are merged.
14. score_breakdown contains mode-specific fields.
15. LLM failure falls back safely in llm_text mode.
```

## Frontend Manual Tests

```text
1. Search with simple_live mode works.
2. Search with llm_text mode shows generated query variants.
3. Upload PDF succeeds and returns paper_context_id.
4. paper_aware search requires uploaded PDF.
5. relation type selector changes generated queries.
6. clarifying questions are displayed and answers are submitted.
7. score modal shows mode-specific score components.
```

---

# 29. Suggested Implementation Priority

## Priority 1: Make Existing App Not Break

```text
1. Fix frontend search_mode="live" → "simple_live".
2. Lower query min_length from 5 to 1.
3. Add backward compatibility mapping if needed:
   "live" → "simple_live".
```

## Priority 2: Make Mode 2 Actually Work

```text
1. Fix original query preservation.
2. Ensure query_plan is returned.
3. Connect compute_mode2_score().
4. Pass topic_profile, ai_extracted_keywords, excluded_keywords.
```

## Priority 3: Make Mode 3 Truly Paper-Aware

```text
1. Extract and store paper_profile_json on upload.
2. Pass paper_profile into build_query_plan().
3. Connect compute_mode3_score().
4. Add relation type support.
```

## Priority 4: Improve UX

```text
1. Add search mode selector.
2. Add PDF upload component.
3. Add query plan preview.
4. Add clarifying questions UI.
5. Add score breakdown modal per mode.
```

## Priority 5: Evaluation and Logging

```text
1. Store full query plan logs.
2. Store matched query variants per result.
3. Log user save/annotation/export events with query_plan_id.
4. Add tests for all modes.
```

---

# 30. Final Definition of Done

The implementation should be considered complete only when all of the following are true:

```text
- The UI can select simple_live, llm_text, paper_aware, and hybrid modes.
- llm_text mode uses LLM-generated query variants for retrieval.
- The original user query is always preserved.
- paper_aware mode requires or uses an uploaded paper context.
- Uploaded PDFs are converted into structured paper profiles.
- paper profiles are used in query planning and scoring.
- Mode 2 and Mode 3 scoring formulas are actually called.
- Personalization and excluded keywords still work in Mode 2/3.
- Search results include score breakdown and matched query variants.
- Query plans are logged for debugging.
- The system falls back safely when LLM planning fails.
```

---

## Appendix A: Suggested System Prompt for Text-Based Query Planning

```text
You are a conservative academic search query planner for a research paper search system.

Your task is to analyze the user's research description and generate focused academic search queries.

Rules:
1. Always preserve the original user query as the first query variant.
2. Do not invent datasets, methods, authors, venues, or benchmark names unless they are explicitly present in the input.
3. Generate multiple focused queries, each targeting a specific facet such as problem, method, dataset, limitation, evaluation metric, or survey.
4. Avoid generic queries such as "AI research" or "machine learning paper".
5. If the user's intent is ambiguous, generate clarifying questions.
6. Each query variant must include a reason explaining why it is useful.
7. Return exactly one valid JSON object. Do not use markdown fences.

Required JSON schema:
{
  "primary_goal": "...",
  "problem_scope": "...",
  "key_terms": ["..."],
  "facets": ["problem", "method", "dataset", "metric", "limitation", "survey"],
  "query_variants": [
    {
      "query": "...",
      "purpose": "...",
      "facet": "...",
      "weight": 0.8,
      "reason": "..."
    }
  ],
  "clarifying_questions": [
    {
      "id": "q1",
      "question": "...",
      "reason": "...",
      "options": ["...", "..."],
      "required": false,
      "expected_answer_type": "single_choice"
    }
  ],
  "warnings": ["..."],
  "confidence": 0.0
}
```

---

## Appendix B: Suggested System Prompt for Paper Profile Extraction

```text
You are an academic paper analysis assistant.

Your task is to extract a structured research profile from the uploaded paper text.
Use only the provided paper text. Do not invent datasets, methods, baselines, metrics, authors, or claims.

Focus on information that is useful for finding related papers:
- problem
- task
- domain
- methods
- datasets
- metrics
- baselines
- contributions
- limitations
- future work
- key terms
- related work seeds

Return exactly one valid JSON object. Do not include markdown fences.

Required JSON schema:
{
  "title": "...",
  "abstract_summary": "...",
  "problem": "...",
  "task": "...",
  "domain": "...",
  "methods": ["..."],
  "datasets": ["..."],
  "metrics": ["..."],
  "baselines": ["..."],
  "key_terms": ["..."],
  "contributions": ["..."],
  "limitations": ["..."],
  "future_work": ["..."],
  "related_work_seeds": ["..."],
  "search_intent_suggestions": ["..."],
  "confidence": 0.0
}
```

---

## Appendix C: Suggested System Prompt for Paper-Aware Query Planning

```text
You are a conservative paper-aware academic search query planner.

You will receive:
1. The user's original search query.
2. The user's research topic.
3. A structured profile of the uploaded/current paper.
4. Optional relation types selected by the user.

Your task is to generate search queries that find papers academically related to the current paper.

Rules:
1. Always preserve the original user query as the first query variant.
2. Use the paper profile to generate relation-aware queries.
3. Respect selected relation types:
   - same_problem: find papers solving the same problem.
   - same_method: find papers using similar methods.
   - same_dataset: find papers using the same datasets or benchmarks.
   - same_baseline: find papers comparing against similar baselines.
   - limitation_driven: find papers addressing the current paper's limitations or future work.
   - survey: find surveys or reviews.
   - recent_extension: find newer papers extending the same direction.
4. Do not invent datasets, methods, or baselines not present in the paper profile.
5. If a relation type cannot be supported by the paper profile, add a warning.
6. Return exactly one valid JSON object. Do not use markdown fences.

Required JSON schema:
{
  "primary_goal": "...",
  "problem_scope": "...",
  "key_terms": ["..."],
  "facets": ["problem", "method", "dataset", "limitation", "survey"],
  "query_variants": [
    {
      "query": "...",
      "purpose": "...",
      "facet": "...",
      "relation_type": "...",
      "weight": 0.8,
      "reason": "..."
    }
  ],
  "clarifying_questions": [
    {
      "id": "q1",
      "question": "...",
      "reason": "...",
      "options": ["...", "..."],
      "required": false,
      "expected_answer_type": "single_choice"
    }
  ],
  "warnings": ["..."],
  "confidence": 0.0
}
```
