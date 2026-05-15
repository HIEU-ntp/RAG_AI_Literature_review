# Paper-aware PDF-only Search — Remaining Code Fixes Guide

## 0. Goal

The goal is to finish the **PDF-driven paper-aware search** flow.

Target user flow:

```text
User selects a topic
  ↓
User selects Paper-aware mode
  ↓
User uploads a PDF paper
  ↓
Backend extracts PaperProfile from the PDF
  ↓
Frontend automatically requests a query plan generated from PaperProfile
  ↓
User reviews/enables query variants
  ↓
User approves the plan
  ↓
Search runs without requiring any original user query
```

Important design rule:

```text
In paper_aware PDF-only mode, do NOT create a fake original query.
```

Do not use placeholder queries such as:

```text
paper-aware literature search
research
related papers
PDF-only search
```

as `type="original"` query variants. These generic queries pollute retrieval and scoring.

---

## 1. Current status after the latest code changes

The latest code is already partially correct.

### Already implemented correctly

```text
✅ SearchRequest allows query=None for search_mode="paper_aware".
✅ QueryPlanRequest allows original_query=None for search_mode="paper_aware".
✅ paper_context_id is required for paper_aware mode.
✅ api.py creates an effective query from PaperProfile when user query is empty.
✅ build_query_plan() now supports include_original_variant=False.
✅ OpenAI query planning prompt no longer always forces an original query.
✅ compute_mode3_score() can redistribute original-query weight when there is no original variant.
✅ runSearch() no longer blocks paper_aware search when query is empty.
✅ runSearch() skips /extract-keywords when search_mode="paper_aware" and query is empty.
```

### Still missing or incomplete

```text
❌ Upload PDF does not automatically generate a query plan.
❌ Frontend still shows the main search input as if a query is required.
❌ The Extract Keywords button still appears in paper_aware mode.
❌ previewQueryPlan() still needs a frontend guard for empty query in non-paper-aware modes.
❌ query_plan_override can still contain stale type="original" variants in PDF-only mode.
❌ OpenAI fallback still uses generic "paper-aware literature search" when no original query exists.
❌ Scoring has an edge case where matched query == effective_query can be treated as original even when no original query exists.
❌ /paper-context/upload does not return the extracted PaperProfile, making the UI less transparent.
❌ There are no dedicated tests for PDF-only paper-aware query planning/search.
❌ The project zip/package still contains sensitive or unnecessary files.
```

This guide describes how to finish those remaining pieces.

---

## 2. Files to modify

Primary files:

```text
web/src/App.jsx
src/research_rag/api.py
src/research_rag/schemas.py
src/research_rag/clients/openai_client.py
src/research_rag/services/search_scoring.py
tests/test_paper_aware_pdf_only.py
```

Optional but recommended:

```text
README.md
docs/ARCHITECTURE.md
docs/IMPLEMENTATION_STATUS.md
scripts/package_clean_zip.py
```

---

# Part A — Frontend fixes

## 3. Fix `handlePaperUpload()` to automatically generate the query plan

### Current problem

In `web/src/App.jsx`, `handlePaperUpload()` currently only uploads the PDF and stores the returned context ID:

```js
setPaperContextId(data.id);
setUploadedPaperName(data.filename || file.name);
setNotice("PDF uploaded. You can run paper-aware search.");
```

This means the current flow is:

```text
Upload PDF
  ↓
User manually clicks Preview Plan or Search
  ↓
Then query plan is created
```

But the desired flow is:

```text
Upload PDF
  ↓
PaperProfile is extracted
  ↓
Query plan is automatically generated from PaperProfile
```

### Required change

After a successful upload, immediately call `/query-plan` with:

```js
original_query: null
search_mode: "paper_aware"
paper_context_id: data.id
```

Use `data.id` directly, not `paperContextId`, because React state updates are asynchronous.

### Replace/update `handlePaperUpload()`

Find:

```js
async function handlePaperUpload(e) {
```

Update it to this structure:

```js
async function handlePaperUpload(e) {
  const file = e.target.files?.[0];
  if (!file || !token || !selectedTopicId) return;

  setIsLoading(true);
  setLoadingMessage("Uploading PDF and building paper-aware query plan...");
  setError("");

  try {
    const form = new FormData();
    form.append("file", file);

    const resp = await fetch(`${API_BASE}/paper-context/upload?topic_id=${selectedTopicId}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
      body: form,
    });

    const text = await resp.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = null;
      }
    }

    if (!resp.ok) {
      throw new Error(data?.detail || text || `HTTP ${resp.status}`);
    }

    const newPaperContextId = data.id;

    setPaperContextId(newPaperContextId);
    setUploadedPaperName(data.filename || file.name);
    setSearchMode("paper_aware");

    // Clear stale query-planning state from previous searches.
    setQueryPlanPreview(null);
    setEnabledVariantIndices([]);
    setClarifyingAnswers({});
    setClarifyingSnapshotAtPlan({});
    setQueryPlanApproved(false);
    setQueryPlanStale(false);

    // Optional: clear the old query because paper-aware mode is PDF-driven.
    // If you decide to keep optional focus text, remove this line.
    setQuery("");

    setLoadingMessage("Generating query plan from uploaded paper...");

    const planData = await api("/query-plan", "POST", token, {
      topic_id: selectedTopicId,
      original_query: null,
      search_mode: "paper_aware",
      paper_context_id: newPaperContextId,
      relation_types: relationTypes,
      clarifying_answers: {},
      max_query_variants: 8,
    });

    const plan = planData.plan || null;
    setQueryPlanPreview(plan);

    if (plan) {
      setEnabledVariantIndices(initVariantIndicesFromPlan(plan));
      setClarifyingSnapshotAtPlan({});
      setQueryPlanApproved(false);
      setQueryPlanStale(false);
    }

    setNotice(
      "PDF uploaded and query plan generated from the paper. Review and approve the plan before searching."
    );
  } catch (err) {
    setError(err.message || "Upload failed");
  } finally {
    setIsLoading(false);
    setLoadingMessage("");
    e.target.value = "";
  }
}
```

### Notes

If you prefer to keep user focus text as optional, do **not** call `setQuery("")`. Instead, keep whatever the user typed and pass it as optional focus:

```js
original_query: query.trim() || null
```

However, the user's stated requirement is to remove the need for original query input. Therefore the safer default is:

```js
original_query: null
```

---

## 4. Hide or re-label the query input in paper-aware mode

### Current problem

The UI still shows:

```jsx
<input
  className="field"
  value={query}
  placeholder="Describe the research question (AI will extract keywords automatically)"
/>
```

This contradicts the desired paper-aware workflow because it suggests that the user still has to write a query.

### Option A — hide the query input entirely in paper-aware mode

This matches the user's requirement most closely.

Find the search-bar input around the search controls in `web/src/App.jsx`.

Replace the always-visible input with:

```jsx
{searchMode !== "paper_aware" && (
  <input
    className="field"
    value={query}
    onChange={(e) => setQuery(e.target.value)}
    onKeyDown={(e) => {
      if (e.key === "Enter") {
        runSearch();
      }
    }}
    placeholder="Describe the research question"
    style={{ flex: 1, minWidth: "200px" }}
  />
)}
```

Then add a small explanatory message for paper-aware mode:

```jsx
{searchMode === "paper_aware" && (
  <div className="muted" style={{ flex: 1, minWidth: "260px" }}>
    Search queries will be generated from the uploaded PDF. Upload a paper, review the generated plan, then approve it before searching.
  </div>
)}
```

### Option B — keep the input, but make it clearly optional

Use this if you want the user to optionally guide the search after uploading a PDF.

```jsx
<input
  className="field"
  value={query}
  onChange={(e) => setQuery(e.target.value)}
  onKeyDown={(e) => {
    if (e.key === "Enter") {
      runSearch();
    }
  }}
  placeholder={
    searchMode === "paper_aware"
      ? "Optional focus, e.g., recent extensions, same dataset, or improve limitations"
      : "Describe the research question"
  }
  style={{ flex: 1, minWidth: "200px" }}
/>
```

### Recommendation

For this project, use **Option A** because the requested design is PDF-only paper-aware search.

---

## 5. Hide the Extract Keywords button in paper-aware mode

### Current problem

The `Extract` button still appears in paper-aware mode:

```jsx
<button onClick={extractKeywordsFromQuery}>🔑 Extract</button>
```

This is unnecessary because paper-aware keywords should come from:

```text
PaperProfile.key_terms
PaperProfile.methods
PaperProfile.datasets
PaperProfile.metrics
QueryPlan.research_intent.key_terms
```

### Required change

Wrap the Extract button so it only appears outside paper-aware mode.

Replace:

```jsx
<button
  type="button"
  className="button"
  onClick={extractKeywordsFromQuery}
  disabled={isExtractingKeywords || !query.trim()}
  style={{ background: "#f5f5f5", color: "#333", border: "1px solid #ddd" }}
>
  {isExtractingKeywords ? "⏳ Extracting…" : "🔑 Extract"}
</button>
```

with:

```jsx
{searchMode !== "paper_aware" && (
  <button
    type="button"
    className="button"
    onClick={extractKeywordsFromQuery}
    disabled={isExtractingKeywords || !query.trim()}
    style={{ background: "#f5f5f5", color: "#333", border: "1px solid #ddd" }}
  >
    {isExtractingKeywords ? "⏳ Extracting…" : "🔑 Extract"}
  </button>
)}
```

---

## 6. Fix `previewQueryPlan()` validation for non-paper-aware modes

### Current problem

`previewQueryPlan()` currently only checks:

```js
if (!token || !selectedTopicId) return;
if (searchMode === "paper_aware" && !paperContextId) {
  setError("Upload a PDF first to preview a paper-aware query plan.");
  return;
}
```

For `llm_text` or `hybrid`, if `query` is blank, the frontend still calls `/query-plan`, and the backend returns a validation error.

### Required change

Update `previewQueryPlan()`:

```js
async function previewQueryPlan() {
  if (!token || !selectedTopicId) return;

  if (searchMode === "paper_aware" && !paperContextId) {
    setError("Upload a PDF first to preview a paper-aware query plan.");
    return;
  }

  if (searchMode !== "paper_aware" && !query.trim()) {
    setError("Enter a search query to preview a query plan.");
    return;
  }

  setPreviewPlanLoading(true);
  setError("");

  try {
    const data = await api("/query-plan", "POST", token, buildQueryPlanRequestBody());
    const plan = data.plan || null;
    setQueryPlanPreview(plan);
    if (plan) {
      setEnabledVariantIndices(initVariantIndicesFromPlan(plan));
      setClarifyingSnapshotAtPlan({ ...clarifyingAnswers });
      setQueryPlanStale(false);
      setQueryPlanApproved(false);
    }
    setNotice("Query plan preview updated.");
  } catch (e) {
    setError(e.message);
    setQueryPlanPreview(null);
    setEnabledVariantIndices([]);
    setClarifyingSnapshotAtPlan({});
    setQueryPlanStale(false);
    setQueryPlanApproved(false);
  } finally {
    setPreviewPlanLoading(false);
  }
}
```

---

## 7. Improve `buildQueryPlanRequestBody()` for PDF-only mode

### Current code

The function currently uses:

```js
original_query: searchMode === "paper_aware" ? (query.trim() || null) : query.trim(),
```

This is acceptable if you want optional focus text. But if the intended design is pure PDF-only, then `paper_aware` should send `null` by default.

### Required change for strict PDF-only mode

Use:

```js
original_query: searchMode === "paper_aware" ? null : query.trim(),
```

Full recommended version:

```js
function buildQueryPlanRequestBody() {
  const mode =
    searchMode === "simple_live" ? "llm_text" : searchMode === "live" ? "simple_live" : searchMode;

  return {
    topic_id: selectedTopicId,
    original_query: searchMode === "paper_aware" ? null : query.trim(),
    search_mode: mode,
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
  };
}
```

### Optional-focus version

If you want to allow optional focus in the future, keep:

```js
original_query: searchMode === "paper_aware" ? (query.trim() || null) : query.trim(),
```

but then the UI must label the input clearly as optional focus, not as a required research query.

---

## 8. Fix `runSearch()` payload for strict PDF-only mode

### Current code

```js
query: searchMode === "paper_aware" ? (query.trim() || null) : query.trim(),
```

### Strict PDF-only change

Use:

```js
query: searchMode === "paper_aware" ? null : query.trim(),
```

### Recommended block

Inside `runSearch()` request payload:

```js
const data = await api("/search", "POST", token, {
  topic_id: selectedTopicId,
  query: searchMode === "paper_aware" ? null : query.trim(),
  top_k: Number(topK),
  search_mode: searchMode === "live" ? "simple_live" : searchMode,
  use_query_planning: usePlanning,
  use_personalization: usePersonalization,
  excluded_keywords: excludedKeywords,
  ai_extracted_keywords: keywordsForSearch,
  paper_context_id:
    searchMode === "paper_aware" || searchMode === "hybrid" ? paperContextId : null,
  relation_types:
    searchMode === "paper_aware" || (searchMode === "hybrid" && paperContextId)
      ? relationTypes
      : [],
  clarifying_answers: clarifyingAnswers,
  max_query_variants: 8,
  max_candidates_per_query: 20,
  query_plan_override: planningMode ? buildQueryPlanOverrideForSearch() : null,
});
```

---

## 9. Clear query plan state when the uploaded PDF changes or is removed

### Why

If the user uploads PDF A, previews a plan, then uploads PDF B, the old plan must not remain.

### Add helper function

In `web/src/App.jsx`, add:

```js
function clearQueryPlanState() {
  setQueryPlanPreview(null);
  setEnabledVariantIndices([]);
  setClarifyingAnswers({});
  setClarifyingSnapshotAtPlan({});
  setQueryPlanApproved(false);
  setQueryPlanStale(false);
}
```

Then replace repeated clear blocks with:

```js
clearQueryPlanState();
```

Use this helper when:

```text
- Upload starts successfully before setting the new plan
- Upload fails
- User removes uploaded PDF
- User changes topic
- User changes search mode away from paper_aware
```

---

# Part B — Backend fixes

## 10. Reject stale `query_plan_override` containing `type="original"` in PDF-only mode

### Current problem

In `src/research_rag/api.py`, function:

```python
def _query_plan_from_payload_or_llm(...)
```

currently does:

```python
ov = payload.query_plan_override
if ov is not None:
    try:
        plan = QueryPlan.model_validate(ov)
    except ValidationError as e:
        raise HTTPException(...)
    return plan
```

If the frontend sends a stale plan containing:

```json
{
  "type": "original"
}
```

while the current search is PDF-only paper-aware, backend accepts it. Then scoring may incorrectly assume that there is a real user original query.

### Required change

After validating the override, reject original variants when `include_original_variant=False`.

Patch:

```python
ov = payload.query_plan_override
if ov is not None:
    try:
        plan = QueryPlan.model_validate(ov)
    except ValidationError as e:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid query_plan_override: {e}",
        ) from e

    if not include_original_variant:
        has_original_variant = any(
            str(v.type).lower() == "original"
            for v in (plan.query_variants or [])
        )
        if has_original_variant:
            raise HTTPException(
                status_code=422,
                detail=(
                    "PDF-only paper-aware mode cannot use query variants with type='original'. "
                    "Refresh the query plan after uploading the PDF."
                ),
            )

    return plan
```

### Where to apply

File:

```text
src/research_rag/api.py
```

Function:

```text
_query_plan_from_payload_or_llm
```

---

## 11. Add the same guard for `/query-plan` output if needed

### Why

Even though `build_query_plan(..., include_original_variant=False)` should avoid original variants, it is safer to enforce this after the plan is generated.

### Add helper function in `api.py`

```python
def _assert_no_original_variant_for_pdf_only(plan: QueryPlan, *, include_original_variant: bool) -> None:
    if include_original_variant:
        return
    if any(str(v.type).lower() == "original" for v in (plan.query_variants or [])):
        raise HTTPException(
            status_code=422,
            detail="PDF-only paper-aware query plan must not contain type='original' variants.",
        )
```

Call it after plan generation in:

```text
POST /query-plan
```

and after override validation in:

```text
_query_plan_from_payload_or_llm
```

If you do not want `/query-plan` to fail because of a bad LLM output, you can normalize instead:

```python
for v in plan.query_variants:
    if str(v.type).lower() == "original":
        v.type = "paper_profile"
```

However, rejecting bad override is safer. For direct LLM output, normalization is acceptable.

---

## 12. Improve OpenAI fallback query generation

### Current problem

In `src/research_rag/clients/openai_client.py`, the fallback query is currently:

```python
fallback_query = original_query_clean or "paper-aware literature search"
```

This appears in at least two fallback branches.

For PDF-only paper-aware mode, this is too generic and can damage retrieval.

### Required change

Create a helper that builds fallback text from `paper_profile_json`.

Add near the query-planning helpers in `openai_client.py`:

```python
def _fallback_query_from_paper_profile_json(paper_profile_json: str | None) -> str:
    try:
        data = json.loads(paper_profile_json or "{}")
    except Exception:
        data = {}

    parts: list[str] = []

    for key in ("title", "problem", "task", "domain"):
        value = str(data.get(key) or "").strip()
        if value:
            parts.append(value)

    for key in ("methods", "datasets", "metrics", "baselines", "key_terms"):
        values = data.get(key) or []
        if isinstance(values, list):
            for item in values[:4]:
                item_s = str(item).strip()
                if item_s:
                    parts.append(item_s)

    suggestions = data.get("search_intent_suggestions") or []
    if isinstance(suggestions, list):
        for item in suggestions[:2]:
            item_s = str(item).strip()
            if item_s:
                parts.append(item_s)

    text = " ".join(parts).strip()
    return text[:300] or "academic literature search"
```

Then replace every occurrence of:

```python
fallback_query = original_query_clean or "paper-aware literature search"
```

with:

```python
fallback_query = original_query_clean or _fallback_query_from_paper_profile_json(paper_profile_json)
```

### Also ensure fallback variants are not type="original" when `include_original_variant=False`

If the fallback creates query variants, use:

```python
variant_type = "original" if include_original_variant and original_query_clean else "paper_profile"
```

or:

```python
variant_type = "paper_profile"
```

for PDF-only mode.

---

## 13. Fix scoring edge case: do not compare matched query text to effective query to infer original

### Current problem

In `src/research_rag/services/search_scoring.py`, the code currently has logic similar to:

```python
if mq.lower() == oq_l or t == "original":
    orig_sem = ...
else:
    exp_sem = ...
```

In PDF-only mode, `original_query` is actually `effective_query` generated from PaperProfile. It is not a real user query.

If a generated query variant happens to equal `effective_query`, the score can be incorrectly assigned to `original_query_score`. Since PDF-only scoring sets original weight to 0, this can accidentally discard useful query-match score.

### Required change

Only treat a query as original when its variant type is explicitly `original`.

Replace:

```python
if mq.lower() == oq_l or t == "original":
```

with:

```python
if t == "original":
```

Then update the fallback expanded-score loop.

Current pattern:

```python
for m in matched_variants:
    mq = str(m.get("query", "")).strip()
    if mq.lower() == oq_l:
        continue
    ...
```

Replace with:

```python
for m in matched_variants:
    mq = str(m.get("query", "")).strip()
    t = str(m.get("type", "")).lower()
    if t == "original":
        continue
    w = float(m.get("priority", 0.7) or 0.7)
    s = keyword_overlap_score(paper_text, mq.split()) if mq else 0.0
    expanded_score = max(expanded_score, min(1.0, w * s + s * 0.3))
```

### Expected behavior

For PDF-only paper-aware:

```text
No type="original" variant
→ all generated PDF-derived variants contribute to expanded_query_score
→ original_query_score stays irrelevant
```

For normal LLM text search:

```text
type="original" variant exists
→ original variant contributes to original_query_score
→ expanded variants contribute to expanded_query_score
```

---

## 14. Return `paper_profile` from `/paper-context/upload`

### Current problem

`POST /paper-context/upload` extracts a `PaperProfile` but returns only:

```json
{
  "id": 1,
  "topic_id": 1,
  "filename": "paper.pdf",
  "extracted_text_length": 12345,
  "created_at": "..."
}
```

The frontend cannot show what the system extracted from the paper.

### Required change

Update the response schema in `src/research_rag/schemas.py`.

Find:

```python
class PaperContextResponse(BaseModel):
```

Add:

```python
paper_profile: PaperProfile | None = None
```

Example:

```python
class PaperContextResponse(BaseModel):
    id: int
    topic_id: int
    filename: str
    extracted_text_length: int
    created_at: datetime
    paper_profile: PaperProfile | None = None
```

Then update the response in `src/research_rag/api.py` inside `upload_paper_context()`:

```python
return PaperContextResponse(
    id=paper_ctx.id,
    topic_id=paper_ctx.topic_id,
    filename=paper_ctx.filename,
    extracted_text_length=len(paper_ctx.extracted_text),
    created_at=paper_ctx.created_at,
    paper_profile=paper_profile,
)
```

### Optional frontend display

After upload, show a compact profile summary:

```jsx
{uploadedPaperProfile && (
  <div className="card" style={{ marginTop: "0.75rem" }}>
    <strong>Extracted paper profile</strong>
    <div className="muted">Title: {uploadedPaperProfile.title || "Unknown"}</div>
    <div className="muted">Problem: {uploadedPaperProfile.problem || "N/A"}</div>
    <div className="muted">Task: {uploadedPaperProfile.task || "N/A"}</div>
    <div className="muted">Methods: {(uploadedPaperProfile.methods || []).join(", ")}</div>
    <div className="muted">Datasets: {(uploadedPaperProfile.datasets || []).join(", ")}</div>
  </div>
)}
```

Add state:

```js
const [uploadedPaperProfile, setUploadedPaperProfile] = useState(null);
```

In `handlePaperUpload()`:

```js
setUploadedPaperProfile(data.paper_profile || null);
```

When clearing/removing PDF:

```js
setUploadedPaperProfile(null);
```

---

# Part C — Tests to add

## 15. Add `tests/test_paper_aware_pdf_only.py`

Create:

```text
tests/test_paper_aware_pdf_only.py
```

### Test 1 — `SearchRequest` allows PDF-only paper-aware

```python
import pytest

from research_rag.schemas import SearchRequest, QueryPlanRequest


def test_search_request_allows_pdf_only_paper_aware():
    payload = SearchRequest(
        topic_id=1,
        query=None,
        search_mode="paper_aware",
        paper_context_id=10,
    )
    assert payload.query is None
    assert payload.search_mode == "paper_aware"
    assert payload.paper_context_id == 10
```

### Test 2 — `SearchRequest` rejects paper-aware without PDF

```python
def test_search_request_rejects_paper_aware_without_context():
    with pytest.raises(Exception):
        SearchRequest(
            topic_id=1,
            query=None,
            search_mode="paper_aware",
            paper_context_id=None,
        )
```

### Test 3 — non-paper-aware modes still require query

```python
@pytest.mark.parametrize("mode", ["llm_text", "simple_live", "hybrid"])
def test_non_paper_aware_modes_require_query(mode):
    with pytest.raises(Exception):
        SearchRequest(
            topic_id=1,
            query="",
            search_mode=mode,
        )
```

Note: If `hybrid` is allowed with `paper_context_id` and no query in your intended design, adjust this test. Based on the current requirement, only `paper_aware` should be PDF-only.

### Test 4 — `QueryPlanRequest` allows PDF-only paper-aware

```python
def test_query_plan_request_allows_pdf_only_paper_aware():
    payload = QueryPlanRequest(
        topic_id=1,
        original_query=None,
        search_mode="paper_aware",
        paper_context_id=10,
    )
    assert payload.original_query is None
    assert payload.search_mode == "paper_aware"
```

### Test 5 — `QueryPlanRequest` rejects non-paper-aware blank query

```python
@pytest.mark.parametrize("mode", ["llm_text", "simple_live", "hybrid"])
def test_query_plan_request_non_paper_aware_requires_query(mode):
    with pytest.raises(Exception):
        QueryPlanRequest(
            topic_id=1,
            original_query="",
            search_mode=mode,
        )
```

---

## 16. Add tests for `build_query_plan()` no-original behavior

Create or extend:

```text
tests/test_query_planning_pdf_only.py
```

Example:

```python
from research_rag.schemas import PaperProfile
from research_rag.services.query_planning import build_query_plan


def test_pdf_only_query_plan_has_no_original_variant(monkeypatch):
    profile = PaperProfile(
        title="LLM-guided paper search",
        abstract="A paper about query planning for scholarly search.",
        problem="Scholarly paper retrieval",
        task="Generate better search queries from a seed paper",
        domain="scientific literature search",
        methods=["large language model", "query planning"],
        datasets=["SciDocs"],
        metrics=["nDCG@10", "Recall@20"],
        baselines=["BM25"],
        limitations=["limited benchmark coverage"],
        key_terms=["LLM", "query expansion", "scholarly search"],
        future_work=["paper-aware search"],
        search_intent_suggestions=["LLM query expansion for academic search"],
    )

    plan = build_query_plan(
        topic_title="AI paper search",
        topic_description="Find papers related to AI-assisted literature discovery.",
        original_query="LLM-guided paper search scholarly retrieval",
        search_mode="paper_aware",
        paper_profile=profile,
        include_original_variant=False,
    )

    assert plan.query_variants
    assert all(v.type != "original" for v in plan.query_variants)
```

If this test calls the real OpenAI client, monkeypatch the planner/OpenAI call to avoid network/API usage. The important assertion is:

```python
assert all(v.type != "original" for v in plan.query_variants)
```

---

## 17. Add test for mode-3 score weights without original query

Create or extend:

```text
tests/test_search_scoring_pdf_only.py
```

```python
from research_rag.services.search_scoring import compute_mode3_score


def test_mode3_pdf_only_weights_remove_original_weight():
    final, weights = compute_mode3_score(
        original_query_score=1.0,
        expanded_query_score=0.8,
        paper_profile_score=0.7,
        relation_score=0.6,
        topic_profile_score=0.5,
        recency_score=0.4,
        has_original_query=False,
    )

    assert weights["original"] == 0.0
    assert weights["expanded"] > 0.25
    assert weights["paper"] >= 0.30
    assert final <= 1.0
```

---

## 18. Add API-level tests if the test client exists

If your project already has FastAPI test client fixtures, add tests for:

```text
POST /query-plan with search_mode=paper_aware, original_query=null, paper_context_id=valid_id
POST /search with search_mode=paper_aware, query=null, paper_context_id=valid_id
```

Expected assertions:

```text
- status code is 200
- response.query is not empty because backend creates effective_query
- response.query_plan exists
- no query variant has type="original"
```

Pseudo-code:

```python
def test_query_plan_pdf_only_endpoint(client, auth_headers, topic, paper_context):
    resp = client.post(
        "/query-plan",
        headers=auth_headers,
        json={
            "topic_id": topic.id,
            "original_query": None,
            "search_mode": "paper_aware",
            "paper_context_id": paper_context.id,
            "relation_types": ["same_problem", "same_method"],
            "max_query_variants": 8,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    variants = data["plan"]["query_variants"]
    assert variants
    assert all(v["type"] != "original" for v in variants)
```

---

# Part D — Manual QA checklist

After implementing the fixes, manually test these cases.

## 19. Case 1 — PDF-only paper-aware flow

Steps:

```text
1. Login.
2. Select/create a topic.
3. Select paper_aware mode.
4. Upload a PDF.
5. Do not type anything into the search query input.
6. Confirm the query plan is generated automatically.
7. Confirm generated query variants are meaningful and based on the paper.
8. Confirm no variant has type="original".
9. Approve the query plan.
10. Click Search.
11. Confirm search runs successfully.
```

Expected:

```text
- No query input is required.
- No /extract-keywords call is made.
- Search request sends query=null.
- Backend response contains an effective query for logging/display.
- Score breakdown uses original weight = 0.0.
```

## 20. Case 2 — paper-aware without PDF

Steps:

```text
1. Select paper_aware mode.
2. Do not upload PDF.
3. Click Preview Plan or Search.
```

Expected:

```text
Frontend blocks the action with:
"Upload a PDF first for paper-aware search."
```

Backend should also reject direct API calls without `paper_context_id`.

## 21. Case 3 — normal LLM text mode still requires query

Steps:

```text
1. Select llm_text mode.
2. Leave query blank.
3. Click Preview Plan or Search.
```

Expected:

```text
Frontend shows:
"Enter a search query..."
```

Backend still rejects blank query.

## 22. Case 4 — stale plan prevention

Steps:

```text
1. Use llm_text mode and generate a plan.
2. Switch to paper_aware mode.
3. Upload PDF.
4. Ensure old plan is cleared.
5. Try to search using old plan if possible.
```

Expected:

```text
- Old plan is cleared on upload/mode change.
- Backend rejects query_plan_override with type="original" in PDF-only mode.
```

## 23. Case 5 — OpenAI failure fallback

Simulate OpenAI failure or remove API key in local dev.

Expected:

```text
- Fallback query is derived from PaperProfile.
- Fallback does not use generic "paper-aware literature search" when PaperProfile exists.
- No type="original" variant is generated when include_original_variant=False.
```

---

# Part E — Clean packaging / files that are unnecessary or risky

The submitted zip still contains files that should not be included in a clean code package.

## 24. Remove sensitive files from future zips

Do not include:

```text
.env
web/.env.local
web/.env.production
firebase-sa-key.json
research_rag.db
server.log
.git/
.pytest_cache/
__pycache__/
web/node_modules/
App.old.jsx
```

### Why

```text
.env / web env files          may contain secrets
firebase-sa-key.json          service account key, high risk
research_rag.db               may contain user data/search history
.git/                         unnecessary and large
node_modules/                 unnecessary and huge
__pycache__ / .pytest_cache    generated files
server.log                    may contain private logs or stack traces
```

Use the existing packaging script:

```bash
python scripts/package_clean_zip.py
```

If the script does not exclude all the files above, update it.

---

# Part F — Acceptance criteria

The implementation is complete when all of the following are true.

## 25. Functional acceptance criteria

```text
✅ In paper_aware mode, user can upload PDF and generate a query plan without typing a query.
✅ Uploading a PDF automatically generates a paper-aware query plan.
✅ The frontend does not present the main query input as required in paper_aware mode.
✅ The Extract Keywords button is hidden in paper_aware mode.
✅ /query-plan accepts original_query=null for paper_aware with paper_context_id.
✅ /search accepts query=null for paper_aware with paper_context_id.
✅ Generated query variants in PDF-only mode do not include type="original".
✅ query_plan_override with type="original" is rejected in PDF-only mode.
✅ Scoring uses original weight = 0.0 when no original variant exists.
✅ OpenAI fallback query is based on PaperProfile, not generic placeholder text.
✅ Upload response includes paper_profile, or at least the frontend can display extracted profile through a follow-up endpoint.
✅ Tests cover schema validation, no-original planning, and scoring weights.
```

## 26. Non-regression acceptance criteria

```text
✅ llm_text mode still requires a query.
✅ simple_live mode still requires a query.
✅ hybrid mode behavior remains unchanged unless explicitly intended.
✅ Existing query plan approval flow still works.
✅ Existing search history/logging still works.
✅ Existing literature review functions are unaffected.
```

---

# Part G — Implementation order

Follow this order to avoid breaking the app halfway.

```text
1. Frontend: add clearQueryPlanState().
2. Frontend: update handlePaperUpload() to auto-generate plan.
3. Frontend: hide/relabel query input in paper_aware mode.
4. Frontend: hide Extract button in paper_aware mode.
5. Frontend: fix previewQueryPlan() query validation.
6. Frontend: ensure /search sends query=null for strict PDF-only paper_aware.
7. Backend: reject stale query_plan_override with type="original" in PDF-only mode.
8. Backend: improve OpenAI fallback query from PaperProfile.
9. Backend: fix scoring edge case where matched query text equals effective query.
10. Backend: return PaperProfile from upload response.
11. Tests: add schema, planning, scoring, and API tests.
12. Run backend tests.
13. Run frontend build.
14. Create a clean zip without secrets/generated files.
```

---

# Part H — Commands to run

Backend:

```bash
pip install -r requirements.txt
pytest
python -m py_compile \
  src/research_rag/schemas.py \
  src/research_rag/api.py \
  src/research_rag/clients/openai_client.py \
  src/research_rag/services/search_scoring.py \
  src/research_rag/services/query_planning.py
```

Frontend:

```bash
cd web
rm -rf node_modules package-lock.json
npm install
npm run build
```

Clean package:

```bash
cd ..
python scripts/package_clean_zip.py
```

---

# Final note for the coding agent

Do not revert the already-correct backend work that allows `query=None` for `paper_aware`. The remaining work is mainly to make the frontend truly PDF-driven and to harden backend edge cases.

The most important invariant is:

```text
PDF-only paper-aware mode must never treat a generated/fallback/effective query as a real original user query.
```
