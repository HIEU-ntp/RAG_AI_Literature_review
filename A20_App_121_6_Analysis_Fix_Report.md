# A20-App-121(6) — Detailed Analysis and Remaining Fix Specification

## 0. Executive summary

This version is a clear improvement over `A20-App-121(5)`. Most of the high-priority issues from the previous review have been addressed:

- `simple_live`, `llm_text`, `paper_aware`, and `hybrid` modes exist and are wired through the API.
- The frontend now has search mode selection, PDF upload, query plan preview, relation focus options, and basic clarifying-question UI.
- `/query-plan` now supports `paper_aware` and `hybrid` with `paper_context_id`.
- PDF upload now extracts text and saves `paper_profile_json`.
- `paper_profile` is passed into query planning and hybrid search.
- Mode 2/3 scoring now uses `matched_query_variants` semantic scores instead of only keyword overlap.
- `python-multipart` has been added.
- Qdrant REST search now includes the API key header.
- Docker Compose no longer calls missing Alembic migrations.
- Simple-live score formula in the UI has been corrected.

Approximate completion relative to the original requirement: **85-90%**.

The remaining issues are mostly around **cost/latency**, **clarifying-question workflow**, **cache correctness**, **frontend state consistency**, and **packaging/security hygiene**.

---

## 1. Verification performed

### Backend compile check

Command:

```bash
python -m compileall -q src/research_rag
```

Result: **passed**.

### Frontend build check

`npm run build` could not be verified because the zipped `node_modules` is inconsistent:

```text
vite: Permission denied
Cannot find module @rollup/rollup-linux-x64-gnu
```

This appears to be a packaging/dependency issue rather than a direct React syntax error. The zip contains `node_modules`, but Rollup optional native dependency is missing and `node_modules/.bin/vite` is not executable.

Recommended fix:

```bash
cd web
rm -rf node_modules package-lock.json
npm install
npm run build
```

For future zips, exclude `node_modules/`.

---

## 2. Status against the previous fix list

| Previous issue | Status in version 6 | Notes |
|---|---:|---|
| Mode 2/3 scoring should use semantic scores from matched query variants | Mostly fixed | `score_variant_components()` now uses `matched_variants[].score`. |
| Hybrid frontend/backend mismatch | Mostly fixed | Hybrid now accepts optional PDF. UI still should be renamed for clarity. |
| Query plan preview UI | Fixed at basic level | Preview exists. Clarifying answers can be entered. |
| `/query-plan` support for `paper_aware` | Fixed | Loads paper profile when `paper_context_id` is provided. |
| `python-multipart` missing | Fixed | Present in `requirements.txt`. |
| Qdrant REST API key missing | Fixed | Header `api-key` added. |
| Docker Compose Alembic issue | Fixed | Compose now runs Uvicorn directly. |
| Simple-live score formula wrong in UI | Fixed | UI now shows 40/15/10/35 formula. |
| Sensitive files in zip | Not fixed | `.env`, `.git`, DB, node_modules/pycache still included. |

---

# 3. Remaining issues and exact fixes

---

## Issue 1 — Paper-aware scoring is semantically better now, but too expensive

### Severity

High for production/demo reliability.

### Where

```text
src/research_rag/services/search_scoring.py
```

Current function:

```python
def paper_profile_combined_score(paper_text: str, paper_profile: PaperProfile) -> float:
    kw = paper_profile_match_score(paper_text, paper_profile)
    pv = paper_profile_to_search_text(paper_profile).strip()
    if len(pv) < 20:
        return kw
    try:
        from ..clients.openai_client import embed_text

        prof_vec = embed_text(pv[:8000])
        doc_vec = embed_text((paper_text or "")[:8000])
        cos = _cosine_vec(prof_vec, doc_vec)
        return min(1.0, 0.5 * kw + 0.5 * cos)
    except Exception:
        return kw
```

### Problem

This function is called once per candidate. For every candidate, it embeds:

1. the same `paper_profile_text` repeatedly, and
2. the candidate `paper_text`.

If the candidate pool has 80 papers, this may trigger up to **160 embedding calls** just for scoring. This can make `paper_aware` and `hybrid` slow and expensive.

### Required fix

Cache the paper profile embedding and candidate text embeddings.

### Minimal fix option

Add cached embedding helper in `search_scoring.py`:

```python
from functools import lru_cache

@lru_cache(maxsize=1024)
def _cached_embed_text(text: str) -> tuple[float, ...]:
    from ..clients.openai_client import embed_text
    return tuple(embed_text(text[:8000]))
```

Then modify:

```python
def paper_profile_combined_score(paper_text: str, paper_profile: PaperProfile) -> float:
    kw = paper_profile_match_score(paper_text, paper_profile)
    pv = paper_profile_to_search_text(paper_profile).strip()
    doc = (paper_text or "").strip()
    if len(pv) < 20 or len(doc) < 20:
        return kw
    try:
        prof_vec = list(_cached_embed_text(pv[:8000]))
        doc_vec = list(_cached_embed_text(doc[:8000]))
        cos = _cosine_vec(prof_vec, doc_vec)
        return min(1.0, 0.5 * kw + 0.5 * cos)
    except Exception:
        return kw
```

### Better fix option

Compute profile embedding once inside `planned_multi_query_search()` and pass it into `score_variant_components()`.

Suggested signature change:

```python
def score_variant_components(..., paper_profile_embedding: list[float] | None = None) -> tuple[float, dict]:
```

And add:

```python
profile_embedding = None
if paper_profile is not None:
    profile_text = paper_profile_to_search_text(paper_profile)
    profile_embedding = embed_text(profile_text[:8000])
```

Then reuse `profile_embedding` for every candidate.

### Definition of done

- Paper-aware search should not call `embed_text(paper_profile_text)` once per candidate.
- A paper-aware search with 50 candidates should use roughly 1 profile embedding call plus candidate embeddings, preferably batched or cached.
- Add debug logging for number of embedding calls or scoring time.

---

## Issue 2 — Clarifying questions are displayed, but the workflow is still optional

### Severity

High for matching the original requirement.

### Original requirement

The desired flow was:

```text
User description or PDF
→ LLM analyzes intent
→ LLM asks contrastive/clarifying questions
→ user answers
→ system generates/refines queries
→ search
```

### Current behavior

The UI now has a `Preview query plan` button and displays clarifying questions. However, the user can still press `Search` directly. In that case, the backend generates a plan and searches immediately, without forcing or encouraging the user to answer any clarifying question.

So the actual flow can still be:

```text
User query
→ backend generates plan
→ backend searches immediately
```

This is not fully aligned with the desired “ask questions before search” workflow.

### Where

```text
web/src/App.jsx
```

Functions:

```javascript
previewQueryPlan()
runSearch()
```

### Required fix

For `llm_text`, `paper_aware`, and `hybrid`, make query planning a two-step workflow.

### Suggested frontend logic

Add helper:

```javascript
function hasUnansweredRequiredQuestions(plan, answers) {
  return (plan?.clarifying_questions || []).some((q) => {
    if (!q.required) return false;
    const value = answers[q.id];
    return !value || String(value).trim().length === 0;
  });
}
```

Modify `runSearch()`:

```javascript
async function runSearch() {
  if (!query.trim() || !token) return;

  const planningMode = ["llm_text", "paper_aware", "hybrid"].includes(searchMode);

  if (searchMode === "paper_aware" && !paperContextId) {
    setError("Upload a PDF first for paper-aware search.");
    return;
  }

  if (planningMode && !queryPlanPreview) {
    await previewQueryPlan();
    setNotice("Query plan generated. Review/answer clarifying questions, then click Search again.");
    return;
  }

  if (planningMode && hasUnansweredRequiredQuestions(queryPlanPreview, clarifyingAnswers)) {
    setError("Please answer the required clarifying questions before searching.");
    return;
  }

  // existing search logic
}
```

### Optional stricter behavior

If any clarifying question is generated, force one preview-search cycle even if questions are not required:

```javascript
if (planningMode && queryPlanPreview?.clarifying_questions?.length > 0 && !hasConfirmedPlan) {
  setNotice("Please review the query plan before searching.");
  return;
}
```

### Definition of done

- In `llm_text`, `paper_aware`, and `hybrid`, clicking Search first should generate/preview a plan instead of immediately searching.
- Required questions block search until answered.
- After answers are entered, the final search payload includes `clarifying_answers`.

---

## Issue 3 — Clarifying question options are not rendered according to type

### Severity

Medium.

### Where

```text
web/src/App.jsx
```

Current UI renders every clarifying question as a free-text input:

```jsx
<input
  className="field"
  value={clarifyingAnswers[q.id] || ""}
  onChange={(e) => setClarifyingAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))}
/>
```

But schema supports:

```python
expected_answer_type: "single_choice" | "multi_choice" | "free_text"
options: list[str]
```

### Required fix

Render controls based on `q.expected_answer_type`.

### Suggested JSX

```jsx
function renderClarifyingAnswerInput(q) {
  const type = q.expected_answer_type || "free_text";
  const options = q.options || [];

  if (type === "single_choice" && options.length > 0) {
    return (
      <select
        className="field"
        value={clarifyingAnswers[q.id] || ""}
        onChange={(e) => setClarifyingAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))}
      >
        <option value="">Select an option</option>
        {options.map((opt) => (
          <option key={opt} value={opt}>{opt}</option>
        ))}
      </select>
    );
  }

  if (type === "multi_choice" && options.length > 0) {
    const selected = String(clarifyingAnswers[q.id] || "")
      .split("||")
      .filter(Boolean);
    return (
      <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
        {options.map((opt) => (
          <label key={opt} style={{ fontSize: "13px" }}>
            <input
              type="checkbox"
              checked={selected.includes(opt)}
              onChange={(e) => {
                const next = e.target.checked
                  ? [...selected, opt]
                  : selected.filter((x) => x !== opt);
                setClarifyingAnswers((prev) => ({ ...prev, [q.id]: next.join("||") }));
              }}
            />{" "}
            {opt}
          </label>
        ))}
      </div>
    );
  }

  return (
    <input
      className="field"
      value={clarifyingAnswers[q.id] || ""}
      onChange={(e) => setClarifyingAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))}
      placeholder="Your answer"
    />
  );
}
```

Then replace the existing input with:

```jsx
{renderClarifyingAnswerInput(q)}
```

### Definition of done

- `single_choice` questions render as dropdowns.
- `multi_choice` questions render as checkboxes.
- `free_text` questions render as text input.
- `q.reason` is shown to explain why the question matters.

---

## Issue 4 — Query plan preview and clarifying answers can become stale

### Severity

Medium.

### Where

```text
web/src/App.jsx
```

State variables:

```javascript
queryPlanPreview
clarifyingAnswers
paperContextId
searchMode
selectedTopicId
query
relationTypes
```

### Problem

If the user previews a query plan, then changes the query/search mode/topic/PDF/relation types, the old plan and old answers may still remain in state.

This can cause the frontend to send clarifying answers for a different query or paper.

### Required fix

Reset preview state when key search context changes.

### Add useEffect

```javascript
useEffect(() => {
  setQueryPlanPreview(null);
  setClarifyingAnswers({});
}, [query, searchMode, selectedTopicId, paperContextId, JSON.stringify(relationTypes)]);
```

If the effect fires too often while typing, debounce or reset only when query is submitted/previewed. A simpler version is acceptable for now.

### Definition of done

- Changing search mode clears old preview.
- Changing uploaded PDF clears old preview.
- Changing relation focus clears old preview.
- Changing topic clears old preview and clarifying answers.

---

## Issue 5 — Hybrid mode is now logically better, but the UI label is still ambiguous

### Severity

Low to medium.

### Current behavior

Backend `hybrid` now supports:

```text
LLM query plan
→ live search
→ Qdrant indexed search
→ optional paper profile if paper_context_id is provided
```

This is good.

However, frontend label says:

```text
Hybrid (live + index)
```

while the UI also shows PDF upload for hybrid. This can confuse users.

### Where

```text
web/src/App.jsx
```

### Required fix

Change option label:

```jsx
<option value="hybrid">Hybrid (live + index, optional PDF)</option>
```

Also change PDF label text for hybrid:

```jsx
{searchMode === "hybrid" ? "Optional PDF context" : "PDF"}
```

### Definition of done

- Users understand that PDF is required for `paper_aware`, optional for `hybrid`.

---

## Issue 6 — Multi-query search appends full topic description to every generated query

### Severity

Medium.

### Where

```text
src/research_rag/services/live_retrieval.py
src/research_rag/services/multi_query_retrieval.py
```

Current flow:

```python
live_candidate_search(query=variant.query, topic_description=topic_description)
```

Then `live_candidate_search()` calls:

```python
_collect_candidates(query, topic_description)
```

And `_collect_candidates()` uses:

```python
candidate_query = query + " " + topic_description
```

### Problem

For Mode 2/3, the LLM-generated query variant should already be concise and self-contained. Appending the full topic description to every variant can:

- make queries too long,
- reduce precision,
- dilute relation-specific queries,
- cause search APIs to return generic topic papers rather than relation-focused papers.

### Required fix

Add an argument to `live_candidate_search()`:

```python
def live_candidate_search(
    query: str,
    topic_description: str = "",
    source_limit: int = 20,
    append_topic_description: bool = True,
) -> list[dict]:
```

Then:

```python
candidates = _collect_candidates(
    query,
    topic_description if append_topic_description else "",
    source_limit,
)
```

In `planned_multi_query_search()`, call:

```python
candidates = live_candidate_search(
    query=variant.query,
    topic_description=topic_description,
    source_limit=max_candidates_per_query,
    append_topic_description=False,
)
```

For fallback original query, you may keep:

```python
append_topic_description=True
```

### Definition of done

- Mode 2/3 query variants are searched as LLM-generated concise queries.
- Simple live search can still use `query + topic_description`.

---

## Issue 7 — Simple-live cache can return stale personalized results

### Severity

Medium.

### Where

```text
src/research_rag/services/live_retrieval.py
src/research_rag/services/cache.py
src/research_rag/services/personalization.py
```

### Problem

`live_rag_search()` checks cache before personalization:

```python
cached = get_cached_live_search_results(cache_query, user_id, topic_id)
if cached is not None:
    return cached[:top_k]
```

But it caches results after personalization:

```python
cache_live_search_results(cache_query, user_id, topic_id, results, ttl_seconds=900)
```

The cache key does not include:

- `use_personalization`,
- topic profile fingerprint,
- AI extracted keywords,
- excluded keywords,
- `top_k`.

This means simple-live results may be stale if user profile or AI keywords change.

Also:

```python
def invalidate_user_cache(user_id: int):
    to_delete = [k for k in _cache._storage.keys() if k.startswith(f"search:{user_id}:")]
```

This does not invalidate keys that start with:

```text
live_search:<user_id>:
```

### Required fix option A — cache raw results only

Recommended:

1. Cache raw live retrieval results before personalization.
2. Apply personalization after cache retrieval.

Pseudo-code:

```python
raw_cached = get_cached_live_search_results(cache_query, None, None)
if raw_cached is not None:
    ranked = [dict(x) for x in raw_cached]
else:
    ranked = run_raw_live_retrieval(...)
    cache_live_search_results(cache_query, None, None, ranked)

if topic_profile:
    ranked = personalize_ranked_results(...)

return ranked[:top_k]
```

### Required fix option B — include profile fingerprint in cache key

If caching personalized results, include a fingerprint:

```python
profile_fingerprint = hashlib.md5(json.dumps({
    "keywords": topic_profile.get("keywords", {}),
    "ai": topic_profile.get("ai_extracted_keywords", []),
}, sort_keys=True).encode()).hexdigest()

cache_query = f"{candidate_query}|profile={profile_fingerprint}|top_k={top_k}"
```

### Also fix invalidation

```python
def invalidate_user_cache(user_id: int) -> None:
    prefixes = [f"search:{user_id}:", f"live_search:{user_id}:"]
    to_delete = [k for k in _cache._storage.keys() if any(k.startswith(p) for p in prefixes)]
    for k in to_delete:
        _cache.delete(k)
```

### Definition of done

- Changing AI keywords or user profile does not return stale cached personalized results.
- `invalidate_user_cache()` clears both normal and live search caches.

---

## Issue 8 — Excluded keyword logic accidentally removes AI keyword boost for simple-live

### Severity

Medium.

### Where

```text
src/research_rag/api.py
```

Current code:

```python
if payload.ai_extracted_keywords:
    topic_profile["ai_extracted_keywords"] = payload.ai_extracted_keywords

if payload.excluded_keywords:
    excluded = {...}
    if excluded:
        topic_profile = {
            "keywords": {
                keyword: weight
                for keyword, weight in (topic_profile.get("keywords") or {}).items()
                if keyword.strip().lower() not in excluded
            },
            "embedding": topic_profile.get("embedding") or [],
        }
```

### Problem

If `excluded_keywords` are present, this reconstructs `topic_profile` and drops:

```python
topic_profile["ai_extracted_keywords"]
```

So simple-live AI keyword boost disappears whenever excluded keywords exist.

### Required fix

Preserve all profile keys:

```python
if payload.excluded_keywords:
    excluded = {keyword.strip().lower() for keyword in payload.excluded_keywords if keyword and keyword.strip()}
    if excluded:
        filtered_keywords = {
            keyword: weight
            for keyword, weight in (topic_profile.get("keywords") or {}).items()
            if keyword.strip().lower() not in excluded
        }
        topic_profile = {
            **topic_profile,
            "keywords": filtered_keywords,
        }
```

### Definition of done

- `topic_profile["ai_extracted_keywords"]` remains present after excluded keyword filtering.

---

## Issue 9 — AI keyword checkbox UX still does not work as advertised

### Severity

Medium.

### Where

```text
web/src/App.jsx
```

### Problem

The UI says the user can check/uncheck AI extracted keywords:

```text
(check/uncheck to include in search)
```

But `runSearch()` does this:

```javascript
const extractData = await api("/extract-keywords", "POST", token, { query });
const extractedKeywords = extractData.keywords || [];
setAiExtractedKeywords(extractedKeywords);
setSelectedKeywords(extractedKeywords);
...
ai_extracted_keywords: extractedKeywords,
```

The search happens immediately after extraction. The user has no chance to check/uncheck before the search payload is sent.

### Required fix option A — remove checkbox claim

Simplest: change the UI text to:

```text
AI extracted keywords used for this search
```

and remove checkbox interactions.

### Required fix option B — two-step keyword extraction

Better:

1. Add a separate button: `Extract keywords`.
2. User can check/uncheck extracted keywords.
3. Search sends `selectedKeywords`.

Modify search payload:

```javascript
ai_extracted_keywords: selectedKeywords,
```

And do not auto-extract during `runSearch()` if keywords already exist.

Pseudo-code:

```javascript
async function extractKeywordsOnly() {
  const data = await api("/extract-keywords", "POST", token, { query });
  setAiExtractedKeywords(data.keywords || []);
  setSelectedKeywords(data.keywords || []);
}

async function runSearch() {
  const keywordsForSearch = selectedKeywords.length > 0 ? selectedKeywords : [];
  ...
  ai_extracted_keywords: keywordsForSearch,
}
```

### Definition of done

- If the UI shows checkboxes, the checked state must affect the actual search payload.

---

## Issue 10 — Topic personalization score in Mode 2/3 is still weak

### Severity

Medium.

### Where

```text
src/research_rag/services/search_scoring.py
```

Current code:

```python
tp_score = 0.0
if use_personalization and topic_profile:
    kws = list((topic_profile.get("keywords") or {}).keys())
    tp_score = max(tp_score, keyword_overlap_score(paper_text, kws))
    emb = topic_profile.get("embedding") or []
    if emb and len(emb) > 10:
        tp_score = max(tp_score, 0.45)
```

### Problem

If a topic embedding exists, this gives every paper at least `0.45` topic score, without comparing the candidate paper to the topic embedding.

That means personalization is not truly semantic in Mode 2/3.

### Required fix

Compute actual cosine similarity between topic embedding and candidate text embedding.

Minimal fix using cached embedding:

```python
if emb and len(emb) > 10:
    try:
        doc_vec = list(_cached_embed_text(paper_text[:8000]))
        tp_score = max(tp_score, _cosine_vec(emb, doc_vec))
    except Exception:
        pass
```

### Definition of done

- `topic_profile_score` is based on actual candidate-topic similarity, not a constant boost.

---

## Issue 11 — Query plan preview does not show enough details for debugging

### Severity

Low to medium.

### Where

```text
web/src/App.jsx
```

Current preview shows:

- goal,
- clarifying questions,
- number of query variants,
- confidence.

But it does not show the actual query variants in the preview card.

### Required fix

In the preview card, render query variants before the user searches:

```jsx
{(queryPlanPreview.query_variants || []).length > 0 && (
  <div style={{ marginTop: "0.5rem" }}>
    <div style={{ fontWeight: 600 }}>Generated queries</div>
    <ul style={{ paddingLeft: "1.2rem" }}>
      {queryPlanPreview.query_variants.map((v, i) => (
        <li key={i}>
          <b>{v.type}</b> [{Number(v.priority).toFixed(2)}]: {v.query}
          {v.rationale ? <div style={{ color: "#607473" }}>{v.rationale}</div> : null}
        </li>
      ))}
    </ul>
  </div>
)}
```

### Definition of done

- User can see the generated queries before running the search.

---

## Issue 12 — Packaging/security hygiene is still not fixed

### Severity

High if sharing the project externally.

### Where

Zip contents still include:

```text
.env
.git
research_rag.db
web/.env.local
web/.env.production
node_modules/
__pycache__/
```

`.gitignore` and `.dockerignore` are improved, but the actual zip still contains these files.

### Required fix

When creating the zip, exclude sensitive/generated files:

```bash
zip -r A20-App-clean.zip A20-App-121 \
  -x "*/.git/*" \
  -x "*/.env" \
  -x "*/.env.*" \
  -x "*/research_rag.db" \
  -x "*/node_modules/*" \
  -x "*/__pycache__/*" \
  -x "*.pyc"
```

If any real API keys were inside `.env`, rotate them.

### Definition of done

- Clean zip does not include `.env`, `.git`, DB files, `node_modules`, or `__pycache__`.

---

## Issue 13 — LLM query planning fallback contains a duplicate JSON key

### Severity

Low.

### Where

```text
src/research_rag/clients/openai_client.py
```

Fallback object contains duplicate key:

```python
{
    "query": original_query,
    "type": "original",
    "type": "original",
    "priority": 1.0,
}
```

### Required fix

Remove one duplicate:

```python
{
    "query": original_query,
    "type": "original",
    "priority": 1.0,
    "rationale": "Original user query (fallback due to parsing error)",
    "avoid": [],
}
```

### Definition of done

- No duplicate keys in fallback JSON-like dicts.

---

## Issue 14 — Paper-aware embedding fallback is silent

### Severity

Low to medium.

### Where

```text
src/research_rag/services/search_scoring.py
```

Current behavior:

```python
except Exception:
    return kw
```

### Problem

If embedding calls fail during paper-aware scoring, the system silently falls back to keyword matching. The user sees no warning, and paper-aware ranking quality may drop without explanation.

### Required fix

At minimum, log warning:

```python
import logging
logger = logging.getLogger(__name__)
...
except Exception as exc:
    logger.warning("Paper profile embedding score failed; falling back to keyword score: %s", exc)
    return kw
```

Better: add a warning to response if semantic paper-profile score failed globally.

### Definition of done

- Embedding failures are logged.
- Debugging paper-aware ranking degradation is possible.

---

# 4. Recommended implementation priority

## Priority 1 — Correctness and workflow

1. Enforce or guide the two-step clarifying-question workflow.
2. Render clarifying question options according to `expected_answer_type`.
3. Reset stale query plan preview/answers when query context changes.
4. Preserve `ai_extracted_keywords` after excluded keyword filtering.

## Priority 2 — Cost and performance

5. Cache or precompute paper profile embeddings.
6. Replace constant topic embedding boost with actual candidate-topic similarity.
7. Avoid appending the full topic description to every LLM-generated query variant.

## Priority 3 — UX and transparency

8. Show generated query variants in preview.
9. Fix AI keyword checkbox workflow or remove the misleading checkbox wording.
10. Rename hybrid label to show PDF is optional.

## Priority 4 — Packaging/security

11. Remove `.env`, `.git`, DB, `node_modules`, and `__pycache__` from shared zip.
12. Fix frontend dependency packaging by using `npm ci`/`npm install` instead of shipping `node_modules`.
13. Remove duplicate key in fallback dict.
14. Add logging for semantic scoring fallbacks.

---

# 5. Final assessment

Version 6 is much closer to the target design than version 5. The main backend architecture is now correct:

```text
simple_live: original live retrieval
llm_text: LLM query planning + multi-query retrieval + mode-specific scoring
paper_aware: PDF profile + paper-aware query planning + paper-aware scoring
hybrid: live + indexed search + optional paper context
```

The remaining gap is less about missing modules and more about making the system robust:

- The clarifying-question loop should happen before final search, not just after optional preview.
- Paper-aware semantic scoring should be cached/precomputed to avoid high latency and cost.
- Cache keys should not return stale personalized results.
- Frontend state and packaging need cleanup.

After fixing these points, the implementation will be very close to the intended **LLM-guided query planning + paper-aware research search** workflow.
