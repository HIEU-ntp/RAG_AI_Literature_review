# A20-App-121(5) — Detailed Fix Specification for LLM-Guided / Paper-Aware Search

## Purpose

This document is a **code-fix specification** for an AI coding assistant. It describes the remaining bugs, incomplete logic, and required improvements in the current `A20-App-121(5)` codebase.

The target feature is:

> Use an LLM to analyze either (1) the user's text description or (2) an uploaded PDF paper, generate clarifying/contrastive questions, generate better search query variants, retrieve papers using those variants, merge/deduplicate candidates, and rerank them with mode-specific scoring.

The current implementation has improved significantly compared with the earlier version, but several important issues remain.

---

## Current Search Modes

The project currently defines these modes in `src/research_rag/schemas.py`:

```python
SearchMode = Literal["simple_live", "llm_text", "paper_aware", "hybrid"]
```

Expected meanings:

| Mode | Expected behavior |
|---|---|
| `simple_live` | Existing search: user query + topic description, live Semantic Scholar/arXiv search, existing personalization scoring. |
| `llm_text` | User text → LLM query plan → multi-query retrieval → semantic reranking. |
| `paper_aware` | Uploaded PDF → paper profile → LLM paper-aware query plan → relation-aware retrieval/reranking. |
| `hybrid` | Must be clearly defined: either text-only live + indexed retrieval, or paper-aware live + indexed retrieval. Current frontend/backend behavior is inconsistent. |

---

# Priority 0 — Critical build/deploy fixes

## 0.1 Add missing `python-multipart` dependency

### Problem

The backend has an upload endpoint:

```python
@app.post("/paper-context/upload", response_model=PaperContextResponse)
def upload_paper_context(
    topic_id: int = Query(...),
    file: UploadFile = File(...),
    ...
)
```

FastAPI requires `python-multipart` for `UploadFile` / `File(...)` form-data handling. The current `requirements.txt` does not include it.

### File to edit

```text
requirements.txt
```

### Required change

Add:

```text
python-multipart>=0.0.9
```

### Test

After installing requirements, verify:

```bash
python -m py_compile src/research_rag/api.py
uvicorn src.research_rag.api:app --reload
```

Then upload a small PDF via the UI or with `curl`.

---

## 0.2 Fix Docker Compose Alembic startup

### Problem

`docker-compose.yml` still runs:

```bash
python -m alembic upgrade head && python -m uvicorn ...
```

But the repo does not appear to have a complete Alembic setup (`alembic.ini`, migrations, and `alembic` in requirements). The backend already uses:

```python
Base.metadata.create_all(bind=get_engine())
```

If Alembic is not actually configured, container startup will fail.

### File to edit

```text
docker-compose.yml
```

### Option A — Recommended short-term fix

Remove Alembic from startup:

```yaml
command: >
  sh -c "python -m uvicorn src.research_rag.api:app --host 0.0.0.0 --port 8080 --reload"
```

### Option B — If migration support is desired

Add all of the following:

```text
alembic.ini
migrations/
requirements.txt -> alembic>=1.13.0
migration files for current tables, including paper_contexts and query_plan_logs
```

Do not keep the current half-configured Alembic call.

### Test

```bash
docker compose up --build
```

The API should start without `No module named alembic` or missing migration errors.

---

## 0.3 Add Qdrant REST API key header

### Problem

`get_qdrant()` correctly passes `settings.qdrant_api_key` to the Python Qdrant client, but `search_similar()` uses raw `requests.post()` without headers:

```python
response = requests.post(search_url, json=body)
```

If Qdrant requires an API key, Qdrant search will fail.

### File to edit

```text
src/research_rag/clients/qdrant_client.py
```

### Required change

Replace:

```python
response = requests.post(search_url, json=body)
```

with:

```python
headers = {}
if settings.qdrant_api_key:
    headers["api-key"] = settings.qdrant_api_key

response = requests.post(search_url, json=body, headers=headers, timeout=30)
```

Optionally add more robust error context:

```python
try:
    response.raise_for_status()
except requests.HTTPError as exc:
    raise RuntimeError(
        f"Qdrant search failed for collection={coll}: "
        f"{response.status_code} {response.text[:500]}"
    ) from exc
```

### Test

Run a small `rag_search()` against a Qdrant instance with `QDRANT_API_KEY` enabled.

---

# Priority 1 — Core retrieval/scoring correctness

## 1.1 Mode 2/3 scoring must use semantic scores from matched query variants

### Problem

`planned_multi_query_search()` retrieves candidates using query variants. Each match entry stores the retrieval score:

```python
match_entry = {
    "query": variant.query,
    "type": variant.type,
    "facet": variant.type,
    "priority": variant.priority,
    "score": float(candidate.get("relevance_score", 0.0)),
}
```

However, `score_variant_components()` in `src/research_rag/services/search_scoring.py` currently computes `original_query_score` and `expanded_query_score` mostly from keyword overlap:

```python
original_score = keyword_overlap_score(paper_text, [oq]) if oq else 0.0

expanded_score = 0.0
for m in matched_variants:
    mq = str(m.get("query", ""))
    if mq.lower() == oq.lower():
        continue
    w = float(m.get("priority", 0.7) or 0.7)
    s = keyword_overlap_score(paper_text, mq.split()) if mq else 0.0
    expanded_score = max(expanded_score, min(1.0, w * s + s * 0.3))
```

This is not correct for LLM-guided semantic search. The semantic score has already been computed during retrieval. The scoring should use the matched variant scores first, and keyword overlap only as an auxiliary fallback.

### Files to edit

```text
src/research_rag/services/search_scoring.py
src/research_rag/services/multi_query_retrieval.py
```

### Required design

Use `matched_variants[*].score` as the main source of:

```text
original_query_score
expanded_query_score
```

Normalize scores to `0–1` because some paths store scores as `0–1`, others as `0–100`.

### Suggested implementation

Add this helper to `search_scoring.py`:

```python
def normalize_score(value: float | int | None) -> float:
    """Normalize a relevance score to [0, 1]. Supports both 0-1 and 0-100 inputs."""
    try:
        v = float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if v > 1.0:
        v = v / 100.0
    return min(1.0, max(0.0, v))
```

Then update `score_variant_components()`:

```python
paper_text = f"{paper.get('title', '')} {paper.get('abstract', '')}"
oq = (original_query or "").strip().lower()

original_score = 0.0
expanded_score = 0.0

for m in matched_variants:
    query_text = str(m.get("query", "")).strip().lower()
    variant_type = str(m.get("type", "")).strip().lower()
    priority = float(m.get("priority", 0.7) or 0.7)
    semantic_score = normalize_score(m.get("score"))

    if variant_type == "original" or (oq and query_text == oq):
        original_score = max(original_score, semantic_score)
    else:
        expanded_score = max(expanded_score, min(1.0, semantic_score * priority))

# Fallback only if retrieval scores were not available.
if original_score <= 0 and oq:
    original_score = keyword_overlap_score(paper_text, [oq])

if expanded_score <= 0:
    for m in matched_variants:
        mq = str(m.get("query", ""))
        if mq and mq.lower().strip() != oq:
            expanded_score = max(expanded_score, keyword_overlap_score(paper_text, mq.split()))
```

### Important note

Do **not** remove keyword overlap entirely. Keep it for:

```text
keyword_score
paper_profile_score
relation_score
fallback when semantic scores are unavailable
```

But it must not replace semantic scoring for query variants.

### Test

Add a unit test or manual test:

```python
matched_variants = [
    {"query": "LLM agents emotion recognition", "type": "original", "score": 87.0, "priority": 1.0},
    {"query": "vision language model affective computing", "type": "method", "score": 91.0, "priority": 0.8},
]
```

Expected:

```text
original_query_score ≈ 0.87
expanded_query_score ≈ 0.728
```

not near zero because of missing exact keyword overlap.

---

## 1.2 Fix `hybrid` scoring so it can be paper-aware when PDF is provided

### Problem

The frontend currently requires PDF upload for both `paper_aware` and `hybrid`:

```javascript
if ((searchMode === "paper_aware" || searchMode === "hybrid") && !paperContextId) {
  setError("Upload a PDF first for paper-aware or hybrid search.");
  return;
}
```

But backend hybrid ignores the uploaded PDF:

```python
query_plan_out = build_query_plan(
    search_mode="hybrid",
    paper_profile=None,
    relation_types=[],
)

results = hybrid_planned_search(
    paper_profile=None,
    relation_types=[],
)
```

This makes frontend/backend behavior inconsistent.

### Files to edit

```text
web/src/App.jsx
src/research_rag/api.py
src/research_rag/services/multi_query_retrieval.py
```

### Choose one definition and implement consistently

#### Option A — Hybrid does NOT require PDF

Meaning:

```text
hybrid = LLM text query planning + live retrieval + indexed Qdrant retrieval
```

Frontend changes:

```javascript
if (searchMode === "paper_aware" && !paperContextId) {
  setError("Upload a PDF first for paper-aware search.");
  return;
}
```

Payload:

```javascript
paper_context_id: searchMode === "paper_aware" ? paperContextId : null,
relation_types: searchMode === "paper_aware" ? relationTypes : [],
```

Backend can keep hybrid as text-only.

#### Option B — Recommended for this project: Hybrid CAN use PDF if provided

Meaning:

```text
hybrid = LLM/paper-aware query planning + live retrieval + indexed Qdrant retrieval
```

Frontend changes:

- Do not force PDF for hybrid.
- Allow PDF context to be optional in hybrid.
- If PDF exists, pass it.

```javascript
if (searchMode === "paper_aware" && !paperContextId) {
  setError("Upload a PDF first for paper-aware search.");
  return;
}

paper_context_id:
  searchMode === "paper_aware" || (searchMode === "hybrid" && paperContextId)
    ? paperContextId
    : null,
relation_types:
  searchMode === "paper_aware" || (searchMode === "hybrid" && paperContextId)
    ? relationTypes
    : [],
```

Backend hybrid branch should load paper profile if `payload.paper_context_id` is provided:

```python
paper_profile = None
paper_context_log_id = None

if payload.paper_context_id:
    paper_context_row = (
        db.query(PaperContext)
        .filter(
            PaperContext.id == payload.paper_context_id,
            PaperContext.user_id == current_user.id,
            PaperContext.topic_id == topic.id,
        )
        .first()
    )
    if not paper_context_row:
        raise HTTPException(status_code=404, detail="Paper context not found for this user and topic.")
    paper_context_log_id = paper_context_row.id
    paper_profile = load_or_extract_paper_profile(db, topic, paper_context_row)

query_plan_out = build_query_plan(
    topic_title=topic.title,
    topic_description=topic.description,
    original_query=payload.query,
    search_mode="hybrid",
    paper_profile=paper_profile,
    clarifying_answers=payload.clarifying_answers or {},
    relation_types=[str(x) for x in (payload.relation_types or [])],
    max_query_variants=payload.max_query_variants,
)

results = hybrid_planned_search(
    query_plan=query_plan_out,
    topic_description=topic.description,
    original_query=payload.query,
    top_k=payload.top_k,
    topic_id=topic.id,
    user_id=current_user.id,
    use_personalization=payload.use_personalization,
    paper_profile=paper_profile,
    max_candidates_per_query=payload.max_candidates_per_query,
    excluded_keywords=payload.excluded_keywords,
    ai_extracted_keywords=payload.ai_extracted_keywords,
    topic_profile=topic_profile,
    relation_types=[str(x) for x in (payload.relation_types or [])],
)
```

Also log the actual paper context id:

```python
plan_json=_query_plan_log_payload(query_plan_out, "hybrid", paper_context_log_id)
```

### Also update `hybrid_planned_search()`

Currently it passes:

```python
search_mode="hybrid",
paper_profile=None,
```

into `score_variant_components()`. That prevents paper-aware scoring even when `paper_profile` exists.

Change:

```python
scoring_mode = "paper_aware" if paper_profile is not None else "llm_text"

final, breakdown = score_variant_components(
    ...,
    search_mode=scoring_mode,
    paper_profile=paper_profile,
    relation_types=relation_types,
)

bd = _scale_breakdown_to_display(breakdown)
bd["mode"] = "hybrid_paper_aware" if paper_profile is not None else "hybrid"
```

### Test

Run hybrid twice:

1. No PDF uploaded: should work as text-only hybrid.
2. PDF uploaded: should include `paper_profile_score` and `relation_score` in score breakdown.

---

## 1.3 Avoid returning unscored raw fallback candidates in multi-query retrieval

### Problem

In `planned_multi_query_search()`:

```python
if not pool:
    candidates = live_candidate_search(...)
    return (candidates or [])[:top_k]
```

This bypasses:

```text
- excluded keyword filtering
- matched query variants
- mode-specific scoring
- score_breakdown
- personalization inputs
```

### File to edit

```text
src/research_rag/services/multi_query_retrieval.py
```

### Required change

Do not return raw candidates. Add fallback candidates into the same `pool`, then let the normal scoring logic run.

Replace:

```python
if not pool:
    candidates = live_candidate_search(
        query=query_plan.query_variants[0].query,
        topic_description=topic_description,
        source_limit=max_candidates_per_query,
    )
    return (candidates or [])[:top_k]
```

with:

```python
if not pool and query_plan.query_variants:
    fallback_variant = query_plan.query_variants[0]
    candidates = live_candidate_search(
        query=fallback_variant.query,
        topic_description=topic_description,
        source_limit=max_candidates_per_query,
    )
    for candidate in candidates or []:
        if contains_excluded_terms(candidate, excluded_keywords):
            continue
        key = paper_dedupe_key(candidate)
        score = float(candidate.get("relevance_score", 0.0) or 0.0)
        c = dict(candidate)
        c["matched_query_variants"] = [
            {
                "query": fallback_variant.query,
                "type": fallback_variant.type,
                "facet": fallback_variant.type,
                "priority": fallback_variant.priority,
                "score": score,
            }
        ]
        pool[key] = c

if not pool:
    return []
```

### Test

Force LLM-generated variants to fail and verify output still has:

```text
score_breakdown
matched_query_variants
relevance_score from mode-specific scoring
```

---

# Priority 2 — Clarifying question workflow

## 2.1 Add query-plan preview UI before search

### Problem

The backend generates `clarifying_questions`, but the frontend does not show them before search. Current flow is:

```text
user query → backend generates query plan → search immediately
```

Expected flow:

```text
user query/PDF → preview query plan → show clarifying questions → user answers → search with clarifying_answers
```

### File to edit

```text
web/src/App.jsx
```

### Required UI behavior

Add a button near the search controls:

```text
Preview Query Plan
```

When clicked:

1. Call `POST /query-plan`.
2. Store returned plan in state.
3. Render:
   - research intent
   - key terms
   - facets
   - query variants
   - clarifying questions
   - warnings
4. Allow user to answer clarifying questions.
5. Save answers in `clarifyingAnswers`.
6. Search button should send `clarifying_answers` to `/search`.

### Suggested state

```javascript
const [queryPlanPreview, setQueryPlanPreview] = useState(null);
const [isPlanning, setIsPlanning] = useState(false);
const [clarifyingAnswers, setClarifyingAnswers] = useState({});
```

### Suggested function

```javascript
async function previewQueryPlan() {
  if (!query.trim() || !token || !selectedTopicId) return;

  if (searchMode === "paper_aware" && !paperContextId) {
    setError("Upload a PDF first for paper-aware query planning.");
    return;
  }

  setIsPlanning(true);
  setError("");
  try {
    const data = await api("/query-plan", "POST", token, {
      topic_id: selectedTopicId,
      original_query: query,
      search_mode: searchMode,
      paper_context_id:
        searchMode === "paper_aware" || (searchMode === "hybrid" && paperContextId)
          ? paperContextId
          : null,
      relation_types:
        searchMode === "paper_aware" || (searchMode === "hybrid" && paperContextId)
          ? relationTypes
          : [],
      clarifying_answers: clarifyingAnswers,
      max_query_variants: 8,
    });
    setQueryPlanPreview(data.plan);
  } catch (e) {
    setError(e.message || "Failed to create query plan");
  } finally {
    setIsPlanning(false);
  }
}
```

### Suggested rendering block

Render `queryPlanPreview` under the search controls:

```jsx
{queryPlanPreview && (
  <div className="card" style={{ marginTop: "1rem" }}>
    <h3>Query Plan Preview</h3>
    <p><b>Goal:</b> {queryPlanPreview.research_intent?.primary_goal}</p>
    <p><b>Scope:</b> {queryPlanPreview.research_intent?.problem_scope}</p>

    {queryPlanPreview.research_intent?.key_terms?.length > 0 && (
      <div>
        <b>Key terms:</b>{" "}
        {queryPlanPreview.research_intent.key_terms.join(", ")}
      </div>
    )}

    {queryPlanPreview.clarifying_questions?.length > 0 && (
      <div style={{ marginTop: "1rem" }}>
        <h4>Clarifying questions</h4>
        {queryPlanPreview.clarifying_questions.map((q) => (
          <div key={q.id} style={{ marginBottom: "0.75rem" }}>
            <label><b>{q.question}</b></label>
            {q.reason && <p style={{ fontSize: "12px" }}>{q.reason}</p>}
            {q.options?.length > 0 ? (
              <select
                value={clarifyingAnswers[q.id] || ""}
                onChange={(e) =>
                  setClarifyingAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                }
              >
                <option value="">Select...</option>
                {q.options.map((opt) => (
                  <option key={opt} value={opt}>{opt}</option>
                ))}
              </select>
            ) : (
              <input
                className="field"
                value={clarifyingAnswers[q.id] || ""}
                onChange={(e) =>
                  setClarifyingAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                }
              />
            )}
          </div>
        ))}
      </div>
    )}

    <h4>Query variants</h4>
    <ul>
      {queryPlanPreview.query_variants?.map((v, i) => (
        <li key={i}>
          <b>{v.type}</b>: {v.query} <span>priority={v.priority}</span>
        </li>
      ))}
    </ul>
  </div>
)}
```

### Test

1. Select `llm_text`.
2. Enter a broad query.
3. Click `Preview Query Plan`.
4. Verify questions and query variants appear.
5. Answer questions.
6. Click Search.
7. Confirm backend receives non-empty `clarifying_answers`.

---

## 2.2 Extend `/query-plan` endpoint to support `paper_aware` and `hybrid`

### Problem

Current `/query-plan` endpoint always calls:

```python
plan = build_query_plan(
    search_mode="llm_text",
    paper_profile=None,
    ...
)
```

Therefore query-plan preview cannot use uploaded PDF context.

### Files to edit

```text
src/research_rag/schemas.py
src/research_rag/api.py
```

### Update schema

Find `QueryPlanRequest` in `schemas.py` and make sure it includes:

```python
class QueryPlanRequest(BaseModel):
    topic_id: int
    original_query: str = Field(min_length=1)
    search_mode: SearchMode = Field(default="llm_text")
    paper_context_id: int | None = None
    relation_types: list[RelationType] = Field(default_factory=list)
    clarifying_answers: dict[str, str] = Field(default_factory=dict)
    max_query_variants: int = Field(default=8, ge=1, le=15)
```

If `search_mode` and `paper_context_id` are already present, verify the endpoint actually uses them.

### Add helper to avoid duplicated PDF profile loading

In `api.py`, add a helper near the search endpoint:

```python
def _load_or_extract_paper_profile(
    *,
    db: Session,
    topic: ResearchTopic,
    paper_context_row: PaperContext,
) -> PaperProfile:
    raw_prof = (paper_context_row.paper_profile_json or "").strip()
    if raw_prof and raw_prof != "{}":
        try:
            return PaperProfile.model_validate(json.loads(raw_prof))
        except Exception:
            pass

    paper_profile = extract_paper_profile(
        topic_title=topic.title,
        topic_description=topic.description,
        filename=paper_context_row.filename,
        pdf_text=paper_context_row.extracted_text,
    )
    paper_context_row.paper_profile_json = paper_profile.model_dump_json()
    db.commit()
    return paper_profile
```

Then use this helper in both `/search` and `/query-plan`.

### Update `/query-plan`

Replace the hardcoded plan creation with:

```python
paper_profile = None
paper_context_id_for_log = None

if payload.search_mode in ("paper_aware", "hybrid") and payload.paper_context_id:
    paper_context_row = (
        db.query(PaperContext)
        .filter(
            PaperContext.id == payload.paper_context_id,
            PaperContext.user_id == current_user.id,
            PaperContext.topic_id == topic.id,
        )
        .first()
    )
    if not paper_context_row:
        raise HTTPException(status_code=404, detail="Paper context not found for this user and topic.")
    paper_profile = _load_or_extract_paper_profile(db=db, topic=topic, paper_context_row=paper_context_row)
    paper_context_id_for_log = paper_context_row.id

if payload.search_mode == "paper_aware" and paper_profile is None:
    raise HTTPException(status_code=400, detail="paper_context_id is required for paper_aware query planning.")

plan = build_query_plan(
    topic_title=topic.title,
    topic_description=topic.description,
    original_query=payload.original_query,
    search_mode=payload.search_mode,
    paper_profile=paper_profile,
    clarifying_answers=payload.clarifying_answers or {},
    relation_types=[str(x) for x in (payload.relation_types or [])],
    max_query_variants=payload.max_query_variants,
)
```

Log the actual mode:

```python
QueryPlanLog(
    user_id=current_user.id,
    topic_id=topic.id,
    plan_json=_query_plan_log_payload(plan, payload.search_mode, paper_context_id_for_log),
    original_query=payload.original_query,
    search_mode=payload.search_mode,
)
```

### Test

1. Upload PDF.
2. Call `/query-plan` with `search_mode="paper_aware"` and `paper_context_id`.
3. Confirm returned query variants mention paper-specific items such as methods, datasets, limitations, baselines, or relation types.

---

# Priority 3 — Paper-aware scoring improvements

## 3.1 Improve `paper_profile_score` with optional semantic similarity

### Problem

`paper_profile_match_score()` is currently keyword-overlap based:

```python
return keyword_overlap_score(paper_text, terms[:80])
```

This is acceptable as a lightweight signal, but paper-aware search would be stronger if it also used semantic similarity between:

```text
paper profile text ↔ candidate title/abstract
```

### Files to edit

```text
src/research_rag/services/search_scoring.py
src/research_rag/services/multi_query_retrieval.py
```

### Minimal fix

Keep the existing keyword score but rename it clearly as keyword-based:

```python
paper_profile_keyword_score = paper_profile_match_score(paper_text, paper_profile)
```

Do not overweight it if it is only keyword overlap.

### Better fix

At query planning or retrieval time, create a `paper_profile_search_text`:

```python
def paper_profile_to_search_text(paper_profile: PaperProfile) -> str:
    parts = [
        paper_profile.title,
        paper_profile.problem,
        paper_profile.task,
        paper_profile.domain,
        " ".join(paper_profile.methods or []),
        " ".join(paper_profile.datasets or []),
        " ".join(paper_profile.metrics or []),
        " ".join(paper_profile.baselines or []),
        " ".join(paper_profile.limitations or []),
        " ".join(paper_profile.future_work or []),
        " ".join(paper_profile.key_terms or []),
    ]
    return " ".join(p for p in parts if p).strip()
```

Then either:

1. Add this as an extra query variant of type `paper_profile`, or
2. Embed it and compare against candidate text.

Option 1 is simpler:

```python
if paper_profile is not None:
    profile_query = paper_profile_to_search_text(paper_profile)
    if profile_query:
        query_plan.query_variants.append(
            QueryVariant(
                query=profile_query[:500],
                type="paper_profile",
                priority=0.85,
                rationale="Semantic search text extracted from uploaded paper profile.",
                avoid=[],
            )
        )
```

Be careful not to exceed external API query length limits. For Semantic Scholar/arXiv, use a compressed query, e.g. methods + task + dataset + key terms, not the entire profile.

### Test

For a PDF paper, paper-aware results should include papers matching:

```text
same dataset
same method
same limitation
same benchmark/baseline
```

not just papers that match the user's short query.

---

## 3.2 Relation type scoring should be more explicit

### Problem

`compute_relation_match_score()` currently gives heuristic scores based on string overlap. It is okay as an initial version, but the relation types should map to clearer evidence fields.

### File to edit

```text
src/research_rag/services/search_scoring.py
```

### Required mapping

Use this mapping:

```python
RELATION_TERM_FIELDS = {
    "same_problem": ["problem", "task", "domain", "key_terms"],
    "same_method": ["methods", "key_terms"],
    "same_dataset": ["datasets"],
    "improve_limitation": ["limitations", "future_work", "key_terms"],
    "compare_baseline": ["baselines", "metrics", "datasets"],
    "survey_background": ["task", "domain", "key_terms"],
    "recent_extensions": ["methods", "future_work", "key_terms"],
    "opposite_or_contrastive": ["limitations", "baselines", "key_terms"],
}
```

For `survey_background`, add bonus if title/abstract contains:

```text
survey, review, overview, taxonomy, systematic review, literature review
```

For `recent_extensions`, combine relation score with recency score.

### Test

Select one relation at a time in UI and verify ranking shifts plausibly:

- `same_dataset` should rank dataset-matching papers higher.
- `survey_background` should rank surveys/reviews higher.
- `compare_baseline` should rank papers mentioning baselines/metrics higher.

---

# Priority 4 — Frontend UX and score display

## 4.1 Fix simple-live score formula display

### Problem

`web/src/App.jsx` still displays:

```jsx
final_score = 0.65 × base_score + 0.20 × embedding_score + 0.15 × keyword_score
```

But the backend uses:

```text
final_score = 0.40 × base_score + 0.15 × embedding_score + 0.10 × keyword_score + 0.35 × ai_keyword_score
```

### File to edit

```text
web/src/App.jsx
```

### Required change

Replace the formula display with:

```jsx
final_score = 0.40 × base_score + 0.15 × embedding_score + 0.10 × keyword_score + 0.35 × ai_keyword_score
```

### Better solution

If `score_breakdown.weights` exists, render the formula dynamically instead of hardcoding.

Example:

```javascript
function formatFormula(weights) {
  if (!weights || Object.keys(weights).length === 0) return null;
  return Object.entries(weights)
    .map(([name, w]) => `${Number(w * 100).toFixed(0)}% × ${name}`)
    .join(" + ");
}
```

Then in modal:

```jsx
{selectedScoreItem.score_breakdown?.weights && (
  <code>{formatFormula(selectedScoreItem.score_breakdown.weights)}</code>
)}
```

### Test

Open the score modal for:

```text
simple_live
llm_text
paper_aware
hybrid
```

The displayed formula should match the active mode.

---

## 4.2 Display last query plan after search

### Problem

`runSearch()` stores:

```javascript
setLastSearchMeta({
  search_mode: data.search_mode,
  warnings: data.warnings || [],
  query_plan: data.query_plan || null,
});
```

But the UI does not clearly render the returned query plan. Users cannot see which LLM-generated queries were used.

### File to edit

```text
web/src/App.jsx
```

### Required change

Render `lastSearchMeta.query_plan` above or below search results:

```jsx
{lastSearchMeta?.query_plan && (
  <div className="card" style={{ marginTop: "1rem" }}>
    <h3>Search Query Plan Used</h3>
    <p><b>Mode:</b> {lastSearchMeta.search_mode}</p>
    <p><b>Goal:</b> {lastSearchMeta.query_plan.research_intent?.primary_goal}</p>
    <h4>Query variants</h4>
    <ul>
      {lastSearchMeta.query_plan.query_variants?.map((v, i) => (
        <li key={i}><b>{v.type}</b>: {v.query}</li>
      ))}
    </ul>
  </div>
)}
```

### Test

Run `llm_text` or `paper_aware`; verify query variants are visible after search.

---

## 4.3 Reset paper context only when appropriate

### Problem

Current mode switch logic clears PDF context when mode is not `paper_aware` or `hybrid`:

```javascript
if (e.target.value !== "paper_aware" && e.target.value !== "hybrid") {
  setPaperContextId(null);
  setUploadedPaperName("");
}
```

This is okay, but if you implement hybrid as optional-PDF, consider whether clearing the PDF on mode changes is desired. Users may switch modes temporarily and lose PDF context.

### File to edit

```text
web/src/App.jsx
```

### Recommended behavior

Do not automatically clear uploaded PDF context when switching modes. Instead, show a small button:

```text
Clear uploaded PDF
```

Suggested change:

```javascript
onChange={(e) => setSearchMode(e.target.value)}
```

Add:

```jsx
{paperContextId && (
  <button onClick={() => { setPaperContextId(null); setUploadedPaperName(""); }}>
    Clear uploaded PDF
  </button>
)}
```

---

# Priority 5 — Backend refactoring / reliability

## 5.1 Deduplicate paper profile loading logic

### Problem

The paper-aware `/search` branch manually loads/validates/extracts `paper_profile`. `/query-plan` will also need the same logic. Hybrid may need it too.

### File to edit

```text
src/research_rag/api.py
```

### Required change

Create one helper:

```python
def _get_paper_context_for_user(
    *,
    db: Session,
    current_user: User,
    topic: ResearchTopic,
    paper_context_id: int,
) -> PaperContext:
    row = (
        db.query(PaperContext)
        .filter(
            PaperContext.id == paper_context_id,
            PaperContext.user_id == current_user.id,
            PaperContext.topic_id == topic.id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Paper context not found for this user and topic.")
    return row
```

and:

```python
def _load_or_extract_paper_profile(...):
    ...
```

Use these helpers in:

```text
/search paper_aware branch
/search hybrid branch, if PDF is supported
/query-plan endpoint
```

### Benefit

Avoids inconsistent paper-aware logic across endpoints.

---

## 5.2 Make query-plan logs more useful

### Problem

`QueryPlanLog` now stores more than before, but make sure it includes enough debug information to explain ranking and query drift.

### Files to inspect/edit

```text
src/research_rag/api.py
src/research_rag/models.py
```

### Required payload fields

The logged JSON should include:

```json
{
  "mode": "paper_aware",
  "paper_context_id": 123,
  "research_intent": {},
  "clarifying_questions": [],
  "clarifying_answers": {},
  "query_variants": [],
  "relation_types": [],
  "confidence": 0.83,
  "warnings": []
}
```

Current helper `_query_plan_log_payload(...)` should be updated to accept:

```python
clarifying_answers: dict | None = None
relation_types: list[str] | None = None
```

Example signature:

```python
def _query_plan_log_payload(
    plan: QueryPlan,
    mode: str,
    paper_context_id: int | None,
    *,
    clarifying_answers: dict | None = None,
    relation_types: list[str] | None = None,
) -> str:
    data = plan.model_dump()
    data["mode"] = mode
    data["paper_context_id"] = paper_context_id
    data["clarifying_answers"] = clarifying_answers or {}
    data["relation_types"] = relation_types or []
    return json.dumps(data, ensure_ascii=False)
```

---

# Priority 6 — Security / packaging cleanup

## 6.1 Remove sensitive and generated files from zip/repo

### Problem

The zip still contains:

```text
.env
web/.env.local
web/.env.production
.git
research_rag.db
__pycache__/
```

This is risky if the project is shared.

### Files to edit

```text
.gitignore
.dockerignore
```

### Required `.gitignore`

Add or verify:

```gitignore
.env
.env.*
web/.env.local
web/.env.production
*.db
*.sqlite
*.sqlite3
__pycache__/
*.pyc
.git/
.ai-log/
```

### Required `.dockerignore`

Add or verify:

```dockerignore
.env
.env.*
web/.env.local
web/.env.production
.git
*.db
__pycache__
*.pyc
```

### Safe zip command

When packaging:

```bash
zip -r A20-App-clean.zip A20-App-121 \
  -x "*/.git/*" \
  -x "*/__pycache__/*" \
  -x "*.pyc" \
  -x "*.env" \
  -x "*.env.*" \
  -x "*/research_rag.db"
```

If any real API keys were included in `.env` files, rotate those keys.

---

# Required final behavior after fixes

## Simple live mode

Expected flow:

```text
user query
→ live Semantic Scholar/arXiv search
→ current personalization scoring
→ results
```

Must show correct formula:

```text
0.40 base + 0.15 embedding + 0.10 keyword + 0.35 AI keyword
```

## LLM text mode

Expected flow:

```text
user query
→ /query-plan preview optional
→ LLM research intent + questions + query variants
→ user optionally answers questions
→ multi-query live search
→ deduplicate candidates
→ rerank using semantic matched query scores + topic/keyword/recency
→ results with query plan and matched variants
```

Mode 2 formula:

```text
final_score =
0.25 × original_query_score
+ 0.30 × expanded_query_score
+ 0.15 × facet_coverage_score
+ 0.15 × topic_profile_score
+ 0.10 × keyword_score
+ 0.05 × recency_score
```

## Paper-aware mode

Expected flow:

```text
upload PDF
→ extract PDF text
→ LLM extracts PaperProfile
→ /query-plan preview uses PaperProfile
→ relation types guide query variants
→ multi-query search
→ deduplicate
→ rerank using semantic matched query scores + paper profile + relation score
→ results
```

Mode 3 formula:

```text
final_score =
0.20 × original_query_score
+ 0.25 × expanded_query_score
+ 0.25 × paper_profile_score
+ 0.15 × relation_score
+ 0.10 × topic_profile_score
+ 0.05 × recency_score
```

## Hybrid mode

Choose one final definition:

### Preferred

```text
hybrid = LLM/paper-aware query planning + live retrieval + indexed Qdrant retrieval
```

- If PDF exists, hybrid uses paper-aware planning/scoring.
- If PDF does not exist, hybrid uses text planning/scoring.
- It should not force PDF unless the product intentionally defines hybrid as paper-aware-only.

---

# Manual QA checklist

## Backend

Run:

```bash
python -m py_compile \
  src/research_rag/api.py \
  src/research_rag/schemas.py \
  src/research_rag/services/query_planning.py \
  src/research_rag/services/multi_query_retrieval.py \
  src/research_rag/services/search_scoring.py \
  src/research_rag/clients/qdrant_client.py
```

Start API:

```bash
uvicorn src.research_rag.api:app --reload
```

Test endpoints:

```text
POST /query-plan with llm_text
POST /paper-context/upload with PDF
POST /query-plan with paper_aware + paper_context_id
POST /search with simple_live
POST /search with llm_text
POST /search with paper_aware
POST /search with hybrid, no PDF
POST /search with hybrid, with PDF
```

## Frontend

Test UI:

```text
Create/select topic
Run simple_live search
Run llm_text query plan preview
Answer clarifying questions
Run llm_text search
Upload PDF
Run paper-aware query plan preview
Select relation types
Run paper-aware search
Run hybrid without PDF
Run hybrid with PDF, if supported
Open score modal for each mode
```

## Expected UI evidence

For LLM modes, user should see:

```text
query plan used
query variants
clarifying questions
matched query variants per result
score breakdown for active mode
warnings if query planning falls back
```

---

# Implementation order for AI coder

1. Add `python-multipart` and fix Docker/Alembic startup.
2. Fix Qdrant REST API key header.
3. Fix `score_variant_components()` to use matched semantic scores.
4. Fix multi-query fallback so fallback candidates still go through scoring.
5. Decide and fix hybrid mode consistently across frontend/backend.
6. Extend `/query-plan` to support `paper_aware` and optional hybrid PDF.
7. Add query-plan preview UI with clarifying-question answers.
8. Fix dynamic score formula display.
9. Refactor duplicate paper profile loading into helper functions.
10. Improve query-plan logging.
11. Clean `.env`, `.git`, `.db`, and generated files from packaging.

---

# Definition of done

The implementation is complete when:

- `llm_text` and `paper_aware` return different query plans for the same user query when a PDF is supplied.
- `paper_aware` query variants explicitly use paper profile details such as method, dataset, limitation, baseline, or future work.
- Search result score breakdowns include meaningful values for mode-specific fields.
- `original_query_score` and `expanded_query_score` are derived mainly from matched semantic retrieval scores, not just keyword overlap.
- Clarifying questions are visible in the UI and answers are sent to `/search`.
- Hybrid mode behaves consistently with its chosen definition.
- PDF upload works after fresh `pip install -r requirements.txt`.
- Docker starts without Alembic-related errors.
- Qdrant search works with API key enabled.
- No secrets or local DB files are included in the shared zip.
