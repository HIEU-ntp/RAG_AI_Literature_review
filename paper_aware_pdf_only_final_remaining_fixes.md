# Remaining Fixes for PDF-only Paper-aware Search Flow

## Context

The current codebase has already implemented most of the required PDF-only `paper_aware` search flow:

```text
Upload PDF
→ extract PaperProfile
→ auto-generate query plan from PaperProfile
→ no user original query required
→ user reviews/approves query variants
→ search uses generated PDF-derived query variants
```

However, the latest reviewed version still has several remaining issues that should be fixed before marking the feature complete.

This guide lists exactly what is still missing, where to fix it, and how to validate the final behavior.

---

# 1. Main Remaining Issues

## Current status

The following parts are already implemented correctly:

```text
✅ SearchRequest.query is optional for paper_aware
✅ QueryPlanRequest.original_query is optional for paper_aware
✅ Upload PDF returns PaperProfile
✅ Upload PDF triggers /query-plan automatically
✅ Paper-aware UI no longer requires text query input
✅ Extract Keywords button is hidden in paper_aware mode
✅ Query planner supports include_original_variant=False
✅ OpenAI prompt no longer forces original query in PDF-only mode
✅ Scoring removes original-query weight when no original variant exists
✅ Backend rejects stale query_plan_override containing type="original"
✅ Fallback query uses PaperProfile instead of generic "paper-aware literature search"
✅ Basic tests for PDF-only paper-aware were added
```

The remaining problems are:

```text
❌ query useEffect may clear the auto-generated plan after upload
❌ uploadedPaperProfile may be cleared immediately after upload
⚠️ Changing relation types currently clears the whole plan instead of marking it stale
⚠️ Zip/package still includes secrets, database, node_modules, .git, logs, caches
⚠️ Need final manual QA and regression tests
```

---

# 2. Fix 1 — Prevent query useEffect from clearing auto-generated plan in paper_aware mode

## Problem

In `web/src/App.jsx`, there is a `useEffect` that clears the query plan whenever `query` changes.

Current problematic pattern:

```jsx
useEffect(() => {
  const t = setTimeout(() => {
    setQueryPlanPreview(null);
    setClarifyingAnswers({});
    setQueryPlanStale(false);
    setQueryPlanApproved(false);
    setClarifyingSnapshotAtPlan({});
    setEnabledVariantIndices([]);
  }, 700);

  return () => clearTimeout(t);
}, [query]);
```

During PDF upload, `handlePaperUpload()` calls:

```js
setQuery("");
```

If the previous query was non-empty, this effect starts a 700ms timer.

At the same time, `handlePaperUpload()` calls `/query-plan` and may successfully set:

```js
setQueryPlanPreview(plan);
```

If the timer fires after the plan is generated, it clears the newly generated plan.

## Required behavior

In `paper_aware` mode, query changes should not clear the plan because the plan is generated from the uploaded PDF, not from the user query.

## Required code change

Find the `useEffect` that depends on `[query]`.

Replace it with:

```jsx
useEffect(() => {
  if (searchMode === "paper_aware") return;

  const t = setTimeout(() => {
    setQueryPlanPreview(null);
    setClarifyingAnswers({});
    setQueryPlanStale(false);
    setQueryPlanApproved(false);
    setClarifyingSnapshotAtPlan({});
    setEnabledVariantIndices([]);
  }, 700);

  return () => clearTimeout(t);
}, [query, searchMode]);
```

## Why this works

For normal search modes:

```text
simple_live / llm_text / hybrid
```

changing the query still invalidates the previous plan.

For `paper_aware`:

```text
query is not the source of truth
PDF/PaperProfile is the source of truth
```

so query changes should not delete the plan.

## Acceptance criteria

After this fix:

```text
1. Type a normal query in another mode.
2. Switch to paper_aware.
3. Upload a PDF.
4. The auto-generated query plan should remain visible after 700ms.
5. It should not disappear unexpectedly.
```

---

# 3. Fix 2 — Prevent uploadedPaperProfile from being cleared immediately after upload

## Problem

In `web/src/App.jsx`, there is a `useEffect` that resets multiple states when these dependencies change:

```jsx
[searchMode, selectedTopicId, paperContextId, relationTypesSig]
```

The problematic effect currently includes:

```js
setUploadedPaperProfile(null);
```

During upload, `handlePaperUpload()` does:

```js
setPaperContextId(newPaperContextId);
setUploadedPaperProfile(data.paper_profile || null);
setSearchMode("paper_aware");
```

Because the effect depends on `paperContextId` and `searchMode`, it may run immediately after upload and clear:

```js
uploadedPaperProfile
```

Result: the backend correctly returns `paper_profile`, but the frontend may not show it.

## Required behavior

`uploadedPaperProfile` should remain available after PDF upload so the UI can display the extracted paper profile.

The profile should only be cleared when:

```text
- user clicks Clear PDF
- user uploads a different PDF
- user changes topic, if the existing PDF context no longer applies
- user intentionally leaves/removes paper-aware context
```

It should not be cleared merely because `paperContextId` changes after a successful upload.

## Required code change

Find the effect that looks like this:

```jsx
useEffect(() => {
  setQueryPlanPreview(null);
  setClarifyingAnswers({});
  setQueryPlanStale(false);
  setQueryPlanApproved(false);
  setClarifyingSnapshotAtPlan({});
  setEnabledVariantIndices([]);
  setSelectedSearchRun(null);
  setUploadedPaperProfile(null);
}, [searchMode, selectedTopicId, paperContextId, relationTypesSig]);
```

Change it to:

```jsx
useEffect(() => {
  setQueryPlanPreview(null);
  setClarifyingAnswers({});
  setQueryPlanStale(false);
  setQueryPlanApproved(false);
  setClarifyingSnapshotAtPlan({});
  setEnabledVariantIndices([]);
  setSelectedSearchRun(null);
}, [searchMode, selectedTopicId, paperContextId, relationTypesSig]);
```

Do **not** clear `uploadedPaperProfile` in this generic reset effect.

## Ensure Clear PDF still clears profile

Find the Clear PDF button handler. It should explicitly include:

```js
setPaperContextId(null);
setUploadedPaperName("");
setUploadedPaperProfile(null);
setQueryPlanPreview(null);
setClarifyingAnswers({});
setQueryPlanApproved(false);
setEnabledVariantIndices([]);
```

If the handler is currently inline, make sure it clears both:

```text
paperContextId
uploadedPaperProfile
```

## Optional helper

To avoid repeated reset logic, create a helper:

```js
function clearQueryPlanState() {
  setQueryPlanPreview(null);
  setClarifyingAnswers({});
  setQueryPlanStale(false);
  setQueryPlanApproved(false);
  setClarifyingSnapshotAtPlan({});
  setEnabledVariantIndices([]);
}
```

Then use:

```js
clearQueryPlanState();
```

instead of repeating the same state resets.

## Acceptance criteria

After this fix:

```text
1. Select paper_aware mode.
2. Upload a PDF.
3. The extracted PaperProfile panel should remain visible.
4. The query plan should remain visible.
5. Clicking Clear PDF should remove both the uploaded file state and the extracted profile.
```

---

# 4. Fix 3 — Improve relation type change behavior

## Problem

Currently, changing relation types may fully clear the generated query plan because the reset effect depends on:

```js
relationTypesSig
```

This means when a user changes relation focus, for example:

```text
same_method
same_dataset
recent_extensions
improve_limitation
```

the plan disappears entirely.

This is not necessarily wrong, but the UX is not ideal.

## Preferred behavior

When relation types change, the existing plan should be marked as stale, not immediately removed.

Better flow:

```text
User changes relation focus
→ existing plan remains visible
→ UI shows "Plan is stale. Regenerate plan."
→ user clicks Preview/Regenerate Plan
```

## Suggested code change

Remove `relationTypesSig` from the effect that fully clears the query plan:

```jsx
useEffect(() => {
  setQueryPlanPreview(null);
  setClarifyingAnswers({});
  setQueryPlanStale(false);
  setQueryPlanApproved(false);
  setClarifyingSnapshotAtPlan({});
  setEnabledVariantIndices([]);
  setSelectedSearchRun(null);
}, [searchMode, selectedTopicId, paperContextId]);
```

Then add a separate effect:

```jsx
useEffect(() => {
  if (!queryPlanPreview) return;

  setQueryPlanStale(true);
  setQueryPlanApproved(false);
}, [relationTypesSig]);
```

## Important note

If the relation type change happens during PDF upload auto-planning, avoid marking the plan stale before the new plan is loaded.

If there is an upload/planning loading state such as:

```js
isUploadingPaper
queryPlanLoading
```

guard the effect:

```jsx
useEffect(() => {
  if (!queryPlanPreview) return;
  if (isUploadingPaper || queryPlanLoading) return;

  setQueryPlanStale(true);
  setQueryPlanApproved(false);
}, [relationTypesSig]);
```

If those exact state names do not exist, use the closest existing states.

## Acceptance criteria

After this fix:

```text
1. Upload a PDF.
2. Auto-generate plan.
3. Change relation focus.
4. Existing plan remains visible.
5. UI marks the plan as stale/not approved.
6. User can regenerate the plan.
```

---

# 5. Fix 4 — Add final tests for frontend-state regression

The backend tests cover most schema/planning logic, but the remaining bugs are frontend-state bugs.

If the project already has React tests, add tests for `App.jsx`.

If not, add at least a manual QA checklist in the repository docs.

## Suggested test cases

### Test 1 — Upload PDF auto-generates and preserves plan

Mock:

```text
POST /paper-context/upload
POST /query-plan
```

Expected:

```text
- /query-plan is called with original_query: null
- query plan is displayed
- plan is not cleared after query state is reset
```

### Test 2 — Uploaded paper profile remains visible

Mock `/paper-context/upload` to return:

```json
{
  "id": 123,
  "filename": "paper.pdf",
  "paper_profile": {
    "title": "Test Paper",
    "problem": "Test problem",
    "task": "Test task",
    "methods": ["RAG"],
    "datasets": ["SciDocs"],
    "key_terms": ["paper-aware search"]
  }
}
```

Expected:

```text
- UI displays Test Paper
- UI displays Test problem / task / methods / key terms
- profile does not disappear after upload
```

### Test 3 — Clear PDF removes profile and plan

Expected:

```text
- paperContextId becomes null
- uploadedPaperName becomes empty
- uploadedPaperProfile becomes null
- queryPlanPreview becomes null
```

### Test 4 — Relation type change marks plan stale

Expected:

```text
- plan remains visible
- queryPlanStale becomes true
- queryPlanApproved becomes false
```

---

# 6. Backend Regression Tests to Keep

The following tests should remain and pass:

```text
tests/test_paper_aware_pdf_only.py
tests/test_query_planning_pdf_only.py
```

Make sure they cover:

```text
- SearchRequest allows query=None for paper_aware when paper_context_id exists
- SearchRequest rejects query=None for non-paper-aware modes
- QueryPlanRequest allows original_query=None for paper_aware
- QueryPlanRequest rejects original_query=None for llm_text/hybrid
- build_query_plan(... include_original_variant=False) produces no type="original"
- query_plan_override with type="original" is rejected in PDF-only mode
- fallback query is derived from PaperProfile
```

---

# 7. Packaging and Security Cleanup

The latest zip still contains files that should not be included in a shared or deployable package.

Remove the following from distributed zip files:

```text
.env
.env.*
web/.env.local
web/.env.production
firebase-sa-key.json
research_rag.db
*.db
.git/
web/node_modules/
server.log
__pycache__/
.pytest_cache/
.DS_Store
```

## Why this matters

These files may contain:

```text
- API keys
- Firebase service credentials
- local database data
- user/search history
- huge unnecessary dependency folders
- local logs
```

## Required action

Use or update the existing clean packaging script:

```text
scripts/package_clean_zip.py
```

Make sure it excludes:

```python
EXCLUDE_NAMES = {
    ".git",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".DS_Store",
    "server.log",
    "research_rag.db",
    "firebase-sa-key.json",
}

EXCLUDE_PATTERNS = [
    ".env",
    ".env.*",
    "*.db",
    "*.sqlite",
    "*.sqlite3",
]
```

If the secret files are real credentials, rotate them.

## Acceptance criteria

The final zip should not contain:

```bash
find . -name ".env*" -o -name "firebase-sa-key.json" -o -name "*.db" -o -name "node_modules" -o -name ".git"
```

---

# 8. Manual QA Checklist

Run the following manually in the browser.

## Case A — PDF-only paper-aware happy path

```text
1. Login.
2. Select a research topic.
3. Select paper_aware mode.
4. Upload a PDF.
5. Confirm the UI shows:
   - uploaded filename
   - extracted PaperProfile
   - generated query plan
6. Confirm there is no required query input field.
7. Approve query variants.
8. Run search.
9. Confirm search results appear.
10. Confirm result logs show query variants derived from PDF.
```

Expected:

```text
- No user query is required.
- No generic query like "paper-aware literature search" appears.
- No type="original" variant appears.
```

---

## Case B — Upload PDF after typing old query

```text
1. In llm_text mode, type any query.
2. Switch to paper_aware.
3. Upload PDF.
4. Wait 1–2 seconds.
```

Expected:

```text
- auto-generated plan remains visible
- plan does not disappear after 700ms
- PaperProfile remains visible
```

---

## Case C — Clear PDF

```text
1. Upload PDF and generate plan.
2. Click Clear PDF.
```

Expected:

```text
- uploaded filename disappears
- paper profile disappears
- query plan disappears
- search cannot run until another PDF is uploaded
```

---

## Case D — Relation type change

```text
1. Upload PDF.
2. Auto-generate plan.
3. Change relation focus.
```

Expected:

```text
- existing plan remains visible
- plan becomes stale/unapproved
- user can regenerate plan
```

---

## Case E — Non-paper-aware regression

```text
1. Select llm_text mode.
2. Leave query empty.
3. Try preview plan or search.
```

Expected:

```text
- frontend shows "Enter a search query"
- backend also rejects empty query if called
```

---

# 9. Final Acceptance Criteria

The feature is complete when all statements below are true:

```text
1. In paper_aware mode, the user can upload a PDF and generate a query plan without typing a query.
2. Uploading a PDF automatically calls /query-plan with original_query=null.
3. The generated query plan remains visible after upload.
4. Extracted PaperProfile remains visible after upload.
5. No query input is required in paper_aware mode.
6. Extract Keywords is hidden in paper_aware mode.
7. Query variants do not include type="original" in PDF-only mode.
8. Stale query_plan_override containing type="original" is rejected.
9. Scoring does not allocate weight to original query when no original query exists.
10. Search results are produced from PDF-derived query variants.
11. Changing relation types marks the plan stale rather than silently using old assumptions.
12. Final zip does not contain secrets, local database, node_modules, .git, or logs.
```

---

# 10. Recommended Implementation Order

Use this order to minimize risk:

```text
Step 1 — Fix query useEffect so it does not clear plans in paper_aware.
Step 2 — Remove setUploadedPaperProfile(null) from generic reset effect.
Step 3 — Make Clear PDF explicitly clear profile and plan.
Step 4 — Change relationTypesSig behavior from "clear plan" to "mark stale".
Step 5 — Add frontend/manual tests for upload auto-plan state persistence.
Step 6 — Run backend tests.
Step 7 — Run frontend build.
Step 8 — Create clean zip without secrets/dependencies.
```

Commands:

```bash
# Backend
pip install -r requirements.txt
pytest

# Frontend
cd web
rm -rf node_modules package-lock.json
npm install
npm run build
```

---

# 11. Notes for AI Coding Agent

When editing the code, do not change the core backend PDF-only implementation unless tests fail.

The backend logic is mostly correct now. The remaining required work is mainly in:

```text
web/src/App.jsx
scripts/package_clean_zip.py
tests or docs for QA
```

Be careful not to reintroduce these old bugs:

```text
- Do not require query in paper_aware mode.
- Do not send a fake original query.
- Do not generate type="original" variants in PDF-only mode.
- Do not use "paper-aware literature search" as fallback when PaperProfile exists.
- Do not hide backend errors caused by stale query_plan_override.
```
