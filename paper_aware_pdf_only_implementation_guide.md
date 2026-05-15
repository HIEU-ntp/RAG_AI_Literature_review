# Implementation Guide: PDF-only Paper-aware Search

## Goal

Update the **paper-aware search** flow so that the user can upload a PDF and generate/search from the extracted paper profile **without entering an original text query**.

Current behavior:

```text
User query + uploaded PDF
   ↓
LLM query planning
   ↓
Search
```

Target behavior:

```text
Upload PDF
   ↓
Extract PaperProfile from PDF
   ↓
Generate query plan from PaperProfile
   ↓
User reviews/approves query variants
   ↓
Search related papers
```

The user query should become **optional** in `paper_aware` mode. If provided, treat it as an optional focus, not as a required original query.

---

## High-level design decision

Use this rule across frontend and backend:

```text
simple_live / llm_text:
    query is required

paper_aware:
    paper_context_id is required
    query is optional

hybrid:
    query is still required
    paper_context_id is optional
```

Why keep query required for `hybrid`?

Because current hybrid mode is designed as user-query-driven search plus optional paper profile. The requested change is specifically for `paper_aware`, where the PDF is the primary source of search intent.

---

## Files to modify

Primary files:

```text
src/research_rag/schemas.py
src/research_rag/api.py
src/research_rag/services/query_planning.py
src/research_rag/clients/openai_client.py
src/research_rag/services/search_scoring.py
web/src/App.jsx
```

Recommended test files to add/update:

```text
tests/test_paper_aware_pdf_only.py
tests/test_query_planning_pdf_only.py
```

Optional documentation files:

```text
SEARCH_FEATURE.md
README.md
docs/ARCHITECTURE.md
```

---

# Step 1 — Update backend schemas

## File

```text
src/research_rag/schemas.py
```

## Problem

Currently `SearchRequest.query` is required:

```python
class SearchRequest(BaseModel):
    topic_id: int
    query: str = Field(min_length=1)
```

and the validator rejects empty query:

```python
@field_validator("query")
def query_not_blank(cls, v: str) -> str:
    s = (v or "").strip()
    if not s:
        raise ValueError("Query cannot be blank.")
    return s
```

`QueryPlanRequest.original_query` is also required:

```python
class QueryPlanRequest(BaseModel):
    topic_id: int
    original_query: str = Field(min_length=1)
```

This prevents PDF-only paper-aware search.

---

## Required change 1.1 — Make `SearchRequest.query` optional

Replace the current `SearchRequest` query field:

```python
query: str = Field(min_length=1)
```

with:

```python
query: str | None = Field(default=None)
```

Then replace the old `@field_validator("query")` with a model-level validator.

Add `model_validator` to imports if it is not already imported:

```python
from pydantic import BaseModel, Field, field_validator, model_validator
```

Then use:

```python
@model_validator(mode="after")
def validate_query_by_search_mode(self):
    q = (self.query or "").strip()

    if self.search_mode == "paper_aware":
        if not self.paper_context_id:
            raise ValueError("paper_context_id is required for paper_aware mode.")
        self.query = q or None
        return self

    if not q:
        raise ValueError("Query cannot be blank unless search_mode='paper_aware'.")

    self.query = q
    return self
```

Expected behavior:

```text
paper_aware + paper_context_id + query=None      -> valid
paper_aware + paper_context_id + query=""        -> valid
paper_aware + no paper_context_id                -> invalid
llm_text + query=""                              -> invalid
simple_live + query=""                           -> invalid
hybrid + query=""                                -> invalid
```

---

## Required change 1.2 — Make `QueryPlanRequest.original_query` optional

Replace:

```python
original_query: str = Field(min_length=1)
```

with:

```python
original_query: str | None = Field(default=None)
```

Remove or replace the old field validator:

```python
@field_validator("original_query")
@classmethod
def strip_original_query(cls, v: str) -> str:
    s = (v or "").strip()
    if not s:
        raise ValueError("original_query cannot be blank.")
    return s
```

Use this model validator instead:

```python
@model_validator(mode="after")
def validate_original_query_by_search_mode(self):
    q = (self.original_query or "").strip()

    if self.search_mode == "paper_aware":
        if not self.paper_context_id:
            raise ValueError("paper_context_id is required for paper_aware mode.")
        self.original_query = q or None
        return self

    if not q:
        raise ValueError("original_query cannot be blank unless search_mode='paper_aware'.")

    self.original_query = q
    return self
```

Expected behavior:

```text
/query-plan with paper_aware + paper_context_id + original_query=null -> valid
/query-plan with paper_aware + paper_context_id + original_query=""   -> valid
/query-plan with llm_text + original_query=""                         -> invalid
```

---

# Step 2 — Add helper for PDF-derived default search intent

## File

```text
src/research_rag/api.py
```

## Problem

Several places assume `payload.query` exists and store it in:

```text
SearchRun.query
SearchLog.query
UserEvent.query
QueryPlanLog.original_query
planned_multi_query_search(original_query=...)
SearchResponse.query
```

For PDF-only paper-aware search, we still need a readable query string for logs/display, but it should be generated from the paper profile and should **not** be treated as an original user query variant.

---

## Required change 2.1 — Add helper function

Add this helper near `_load_or_extract_paper_profile(...)` in `api.py`:

```python
def _paper_profile_default_query(paper_profile: PaperProfile) -> str:
    """Build a short display/logging query from an uploaded paper profile.

    This query is only used for logs, display, fallback retrieval metadata, and
    effective query fields. In PDF-only paper-aware mode, it must not be forced
    into the query plan as an `original` variant.
    """
    parts: list[str] = []

    # Search intent suggestions are usually the best source if available.
    suggestions = getattr(paper_profile, "search_intent_suggestions", None) or []
    if isinstance(suggestions, list):
        parts.extend(str(x).strip() for x in suggestions[:2] if str(x).strip())

    for attr in ("problem", "task", "domain"):
        value = getattr(paper_profile, attr, "") or ""
        if str(value).strip():
            parts.append(str(value).strip())

    methods = getattr(paper_profile, "methods", None) or []
    if isinstance(methods, list) and methods:
        parts.append(" ".join(str(x).strip() for x in methods[:3] if str(x).strip()))

    datasets = getattr(paper_profile, "datasets", None) or []
    if isinstance(datasets, list) and datasets:
        parts.append(" ".join(str(x).strip() for x in datasets[:2] if str(x).strip()))

    key_terms = getattr(paper_profile, "key_terms", None) or []
    if isinstance(key_terms, list) and key_terms:
        parts.append(" ".join(str(x).strip() for x in key_terms[:5] if str(x).strip()))

    text = " ".join(p for p in parts if p).strip()

    if text:
        return text[:500]

    if getattr(paper_profile, "title", ""):
        return str(paper_profile.title).strip()[:500]

    return "PDF-only paper-aware search"
```

---

## Required change 2.2 — Add PDF-only mode detection helper

Add this helper in `api.py`:

```python
def _is_pdf_only_paper_aware(search_mode: str, query: str | None, paper_profile: PaperProfile | None) -> bool:
    return search_mode == "paper_aware" and paper_profile is not None and not (query or "").strip()
```

This makes the logic explicit and avoids repeating fragile conditions.

---

# Step 3 — Update query planning service

## File

```text
src/research_rag/services/query_planning.py
```

## Problem

Current behavior always injects an original query variant:

```python
original_query_clean = (original_query or "").strip()
if not original_query_clean:
    original_query_clean = "research"

original_variant = QueryVariant(
    query=original_query_clean,
    type="original",
    priority=1.0,
    rationale="Original user query (always first to prevent drift).",
    avoid=[],
)

query_variants: list[QueryVariant] = [original_variant]
seen_queries = {original_query_clean.lower()}
```

This is wrong for PDF-only paper-aware search because it can create junk original variants such as:

```text
research
PDF-only paper-aware search
related papers
```

---

## Required change 3.1 — Add `include_original_variant` parameter

Change the signature from:

```python
def build_query_plan(
    *,
    topic_title: str,
    topic_description: str,
    original_query: str,
    search_mode: str = "llm_text",
    paper_profile: Optional[PaperProfile] = None,
    clarifying_answers: dict[str, Any] | None = None,
    relation_types: list[str] | None = None,
    max_query_variants: int = 8,
) -> QueryPlan:
```

to:

```python
def build_query_plan(
    *,
    topic_title: str,
    topic_description: str,
    original_query: str | None,
    search_mode: str = "llm_text",
    paper_profile: Optional[PaperProfile] = None,
    clarifying_answers: dict[str, Any] | None = None,
    relation_types: list[str] | None = None,
    max_query_variants: int = 8,
    include_original_variant: bool = True,
) -> QueryPlan:
```

---

## Required change 3.2 — Pass `include_original_variant` to the OpenAI client

Update the call:

```python
plan_dict = llm_build_query_plan(
    topic_title=topic_title,
    topic_description=topic_description,
    original_query=original_query,
    clarifying_answers=clarifying_answers or {},
    relation_types=relation_types or [],
    max_query_variants=max_query_variants,
    search_mode=search_mode,
    paper_profile_json=paper_profile_json,
)
```

to:

```python
plan_dict = llm_build_query_plan(
    topic_title=topic_title,
    topic_description=topic_description,
    original_query=original_query or "",
    clarifying_answers=clarifying_answers or {},
    relation_types=relation_types or [],
    max_query_variants=max_query_variants,
    search_mode=search_mode,
    paper_profile_json=paper_profile_json,
    include_original_variant=include_original_variant,
)
```

---

## Required change 3.3 — Update sanitize call

Replace:

```python
plan_dict = sanitize_query_plan(plan_dict, original_query=original_query, max_query_variants=max_query_variants)
```

with:

```python
plan_dict = sanitize_query_plan(
    plan_dict,
    original_query=original_query or "",
    max_query_variants=max_query_variants,
    include_original_variant=include_original_variant,
)
```

---

## Required change 3.4 — Do not inject original variant in PDF-only mode

Replace:

```python
original_query_clean = (original_query or "").strip()
if not original_query_clean:
    original_query_clean = "research"

original_variant = QueryVariant(
    query=original_query_clean,
    type="original",
    priority=1.0,
    rationale="Original user query (always first to prevent drift).",
    avoid=[],
)
```

and:

```python
query_variants: list[QueryVariant] = [original_variant]
seen_queries = {original_query_clean.lower()}
```

with:

```python
original_query_clean = (original_query or "").strip()
intent_fallback = original_query_clean or topic_title or "paper-aware search"

query_variants: list[QueryVariant] = []
seen_queries: set[str] = set()

if include_original_variant and original_query_clean:
    original_variant = QueryVariant(
        query=original_query_clean,
        type="original",
        priority=1.0,
        rationale="Original user query.",
        avoid=[],
    )
    query_variants.append(original_variant)
    seen_queries.add(original_query_clean.lower())
```

Then update the research intent fallback:

```python
primary_goal=research_intent_data.get("primary_goal", original_query_clean)[:2000],
```

into:

```python
primary_goal=research_intent_data.get("primary_goal", intent_fallback)[:2000],
```

---

## Required change 3.5 — Guarantee at least one generated variant

After building `query_variants`, add fallback logic:

```python
if not query_variants:
    fallback_terms: list[str] = []
    if paper_profile is not None:
        for attr in ("problem", "task", "domain", "title"):
            value = getattr(paper_profile, attr, "") or ""
            if str(value).strip():
                fallback_terms.append(str(value).strip())
        methods = getattr(paper_profile, "methods", None) or []
        if isinstance(methods, list):
            fallback_terms.extend(str(x).strip() for x in methods[:3] if str(x).strip())

    fallback_query = " ".join(fallback_terms).strip()[:240]
    if not fallback_query:
        fallback_query = original_query_clean or topic_title or "academic literature search"

    query_variants.append(
        QueryVariant(
            query=fallback_query,
            type="paper_profile" if paper_profile is not None else "expanded",
            priority=0.9,
            rationale="Fallback query generated from the uploaded paper profile.",
            avoid=[],
        )
    )
```

This is important because `QueryPlan` requires at least one query variant.

---

## Required change 3.6 — Update `sanitize_query_plan`

Change signature:

```python
def sanitize_query_plan(plan: dict, *, original_query: str, max_query_variants: int = 8) -> dict:
```

to:

```python
def sanitize_query_plan(
    plan: dict,
    *,
    original_query: str,
    max_query_variants: int = 8,
    include_original_variant: bool = True,
) -> dict:
```

Replace:

```python
sanitized_variants = sanitized_variants[: max(0, max_query_variants - 1)]
```

with:

```python
limit = max_query_variants if not include_original_variant else max(0, max_query_variants - 1)
sanitized_variants = sanitized_variants[:limit]
```

Rationale:

- If the system will inject an original variant, keep room for it.
- If PDF-only mode does not inject original variant, allow all slots for generated paper-profile variants.

---

## Required change 3.7 — Update fallback query plan

Current fallback always creates type `original`:

```python
QueryVariant(query=oq, type="original", ...)
```

Change function signature:

```python
def build_fallback_query_plan(
    *,
    original_query: str | None,
    topic_description: str = "",
    paper_profile: PaperProfile | None = None,
    include_original_variant: bool = True,
) -> QueryPlan:
```

Inside:

```python
oq = (original_query or "").strip()

if not oq and paper_profile is not None:
    parts = []
    for attr in ("problem", "task", "domain", "title"):
        value = getattr(paper_profile, attr, "") or ""
        if str(value).strip():
            parts.append(str(value).strip())
    methods = getattr(paper_profile, "methods", None) or []
    if isinstance(methods, list):
        parts.extend(str(x).strip() for x in methods[:3] if str(x).strip())
    oq = " ".join(parts).strip()[:240]

if not oq:
    oq = "academic literature search"

variant_type = "original" if include_original_variant and (original_query or "").strip() else "paper_profile"
```

Then create:

```python
QueryVariant(
    query=oq,
    type=variant_type,
    priority=1.0 if variant_type == "original" else 0.9,
    rationale="Fallback query generated from original query." if variant_type == "original" else "Fallback query generated from uploaded paper profile.",
    avoid=[],
)
```

---

# Step 4 — Update OpenAI query planner prompt

## File

```text
src/research_rag/clients/openai_client.py
```

## Problem

Current prompt always says:

```text
Always preserve the original user query as the first query variant in query_variants.
```

and:

```text
Always keep the original user query as the first query variant with type="original".
```

This is wrong for PDF-only paper-aware mode.

---

## Required change 4.1 — Add parameter

Change function signature:

```python
def build_query_plan(
    *,
    topic_title: str,
    topic_description: str,
    original_query: str,
    clarifying_answers: dict[str, Any] | None = None,
    relation_types: list[str] | None = None,
    max_query_variants: int = 8,
    search_mode: str = "llm_text",
    paper_profile_json: str = "",
) -> dict:
```

to:

```python
def build_query_plan(
    *,
    topic_title: str,
    topic_description: str,
    original_query: str | None,
    clarifying_answers: dict[str, Any] | None = None,
    relation_types: list[str] | None = None,
    max_query_variants: int = 8,
    search_mode: str = "llm_text",
    paper_profile_json: str = "",
    include_original_variant: bool = True,
) -> dict:
```

At the top of the function, define:

```python
original_query_clean = (original_query or "").strip()
pdf_only_paper_aware = search_mode == "paper_aware" and bool(paper_profile_json.strip()) and not original_query_clean
```

---

## Required change 4.2 — Fix no-key fallback

Current no-OpenAI fallback returns:

```python
"primary_goal": original_query,
"key_terms": original_query.split()[:5],
"query_variants": [{"query": original_query, "type": "original", ...}]
```

Update it:

```python
fallback_query = original_query_clean or "paper-aware literature search"
fallback_type = "original" if include_original_variant and original_query_clean else "paper_profile"
```

Then use:

```python
"research_intent": {
    "primary_goal": fallback_query,
    "problem_scope": topic_description,
    "key_terms": fallback_query.split()[:8],
    "facets": [],
},
"query_variants": [
    {
        "query": fallback_query,
        "type": fallback_type,
        "priority": 1.0 if fallback_type == "original" else 0.9,
        "rationale": "Original user query" if fallback_type == "original" else "Fallback query generated from uploaded paper profile context",
        "avoid": [],
    }
],
```

---

## Required change 4.3 — Build conditional prompt rules

Before `system_prompt`, add:

```python
if include_original_variant and original_query_clean:
    original_rule = (
        "The first query variant must preserve the original user query with type=\"original\".\n"
        "Other variants should be complementary angles, not near-duplicates.\n"
    )
else:
    original_rule = (
        "No original user query was provided. Generate all query variants from the uploaded paper profile.\n"
        "Do not create a type=\"original\" variant.\n"
        "The first variant should target papers addressing the same research problem/task as the uploaded paper.\n"
        "Other variants should target methods, datasets, baselines, limitations, recent extensions, and survey/background as relevant.\n"
    )
```

Then replace hardcoded original-query instructions in `system_prompt` with `{original_rule}`.

Example:

```python
system_prompt = (
    "You are a conservative academic search query planner.\n"
    "Do not invent datasets, methods, authors, or benchmark names unless they appear in the "
    "user query, topic description, clarifying answers, or provided paper profile.\n"
    f"{original_rule}"
    "Generate multiple focused query variants; avoid vague queries like 'AI research'.\n"
    "If uncertain, add clarifying_questions instead of inventing specificity.\n"
    "Return exactly one valid JSON object. No markdown fences. No text outside JSON.\n"
    "Give every clarifying_questions entry a stable unique id string; never reuse ids.\n"
    "Treat user clarifying answers as authoritative; do not contradict them when generating variants.\n"
    "Keep query_variants short and distinct.\n"
    "When a paper profile is present, align variants with requested relation types without inventing paper-specific facts.\n\n"
    "Clarifying question rules:\n"
    "- If the search direction cannot be selected confidently, create a clarifying question and set required=true.\n"
    "- If a question is only helpful but not necessary, set required=false.\n"
    "- Do not ask more than 3 clarifying questions.\n"
    "- Prefer multiple-choice questions when possible.\n"
    "- Each question must include a short reason explaining why the answer changes the search strategy.\n\n"
    "Query variant rules:\n"
    "- Generate short academic search queries, preferably 5–14 words.\n"
    "- Do not create very long queries by concatenating all keywords.\n"
    "- Avoid hallucinated datasets, methods, metrics, author names, or benchmark names.\n"
    "- If using a paper profile, generate variants for relation types such as same_problem, same_method, "
    "same_dataset, improve_limitation, compare_baseline, survey_background, recent_extensions, and opposite_or_contrastive when relevant.\n"
    "- If uncertain, ask a clarifying question instead of inventing specificity."
)
```

---

## Required change 4.4 — Update user prompt wording

Current user prompt includes:

```python
f"User research description / search query: {original_query}\n\n"
```

Replace with:

```python
query_block = (
    f"User research description / search query: {original_query_clean}\n\n"
    if original_query_clean
    else "User research description / search query: NONE PROVIDED. Use the uploaded paper profile as the primary search intent.\n\n"
)
```

Then in `user_prompt`:

```python
user_prompt = (
    f"Search mode: {search_mode}\n\n"
    f"Topic title: {topic_title}\n\n"
    f"Topic description: {topic_description}\n\n"
    f"{query_block}"
    f"{paper_block}"
    ...
)
```

---

# Step 5 — Update API search planning logic

## File

```text
src/research_rag/api.py
```

## Problem

`_query_plan_from_payload_or_llm(...)` currently calls:

```python
build_query_plan(..., original_query=payload.query, ...)
```

It has no way to disable original query injection.

---

## Required change 5.1 — Update `_query_plan_from_payload_or_llm` signature

Change:

```python
def _query_plan_from_payload_or_llm(
    *,
    payload: SearchRequest,
    topic: ResearchTopic,
    search_mode: str,
    paper_profile: PaperProfile | None,
    relation_types: list[str],
    response_warnings: list[str],
) -> QueryPlan:
```

To:

```python
def _query_plan_from_payload_or_llm(
    *,
    payload: SearchRequest,
    topic: ResearchTopic,
    search_mode: str,
    paper_profile: PaperProfile | None,
    relation_types: list[str],
    response_warnings: list[str],
    effective_query: str | None = None,
    include_original_variant: bool = True,
) -> QueryPlan:
```

Then change:

```python
original_query=payload.query,
```

into:

```python
original_query=effective_query if effective_query is not None else payload.query,
include_original_variant=include_original_variant,
```

And change fallback:

```python
return build_fallback_query_plan(original_query=payload.query, topic_description=topic.description)
```

into:

```python
return build_fallback_query_plan(
    original_query=effective_query if effective_query is not None else payload.query,
    topic_description=topic.description,
    paper_profile=paper_profile,
    include_original_variant=include_original_variant,
)
```

---

## Required change 5.2 — In `/search`, do not create `SearchRun` before computing effective query for paper-aware

Current code creates `SearchRun` immediately:

```python
search_run = create_search_run(
    db,
    user_id=current_user.id,
    topic_id=topic.id,
    query=payload.query,
    search_mode=payload.search_mode,
    request_payload=payload.model_dump(),
    paper_context_id=payload.paper_context_id,
)
```

For PDF-only paper-aware, `payload.query` may be `None`.

Recommended implementation:

1. Compute `effective_query` before `create_search_run`.
2. Load paper profile early only for `paper_aware` mode.
3. Use `effective_query` for logs/display.

Add before `create_search_run`:

```python
paper_profile_for_search: PaperProfile | None = None
effective_query = (payload.query or "").strip()
include_original_variant = True

if payload.search_mode == "paper_aware":
    if not payload.paper_context_id:
        raise HTTPException(status_code=400, detail="paper_context_id is required for paper_aware mode.")

    paper_profile_for_search = _load_or_extract_paper_profile(
        db=db,
        current_user=current_user,
        topic=topic,
        paper_context_id=payload.paper_context_id,
    )

    if not effective_query:
        effective_query = _paper_profile_default_query(paper_profile_for_search)
        include_original_variant = False
```

Then update `create_search_run`:

```python
search_run = create_search_run(
    db,
    user_id=current_user.id,
    topic_id=topic.id,
    query=effective_query,
    search_mode=payload.search_mode,
    request_payload={**payload.model_dump(), "effective_query": effective_query, "include_original_variant": include_original_variant},
    paper_context_id=payload.paper_context_id,
)
```

Update logs:

```python
db.add(SearchLog(topic_id=topic.id, query=effective_query))
```

and:

```python
log_user_event(
    db,
    user_id=current_user.id,
    topic_id=topic.id,
    event_type="search",
    query=effective_query,
    search_run_id=search_run.id,
)
```

---

## Required change 5.3 — Reuse already-loaded paper profile inside paper-aware branch

Current paper-aware branch loads paper profile again:

```python
paper_profile = _load_or_extract_paper_profile(...)
```

Replace this with:

```python
paper_profile = paper_profile_for_search
if paper_profile is None:
    paper_profile = _load_or_extract_paper_profile(...)
```

---

## Required change 5.4 — Call query planner with `include_original_variant=False` when PDF-only

In paper-aware branch, replace:

```python
query_plan_out = _query_plan_from_payload_or_llm(
    payload=payload,
    topic=topic,
    search_mode="paper_aware",
    paper_profile=paper_profile,
    relation_types=[str(x) for x in (payload.relation_types or [])],
    response_warnings=response_warnings,
)
```

with:

```python
query_plan_out = _query_plan_from_payload_or_llm(
    payload=payload,
    topic=topic,
    search_mode="paper_aware",
    paper_profile=paper_profile,
    relation_types=[str(x) for x in (payload.relation_types or [])],
    response_warnings=response_warnings,
    effective_query=effective_query,
    include_original_variant=include_original_variant,
)
```

Then update `QueryPlanLog`:

```python
original_query=effective_query,
```

Update `planned_multi_query_search`:

```python
original_query=effective_query,
```

Also pass through the PDF-only flag if you add it to scoring later:

```python
pdf_only_paper_aware=not include_original_variant,
```

This requires changing `planned_multi_query_search` signature if you choose the explicit flag approach.

---

## Required change 5.5 — Update `/query-plan` endpoint

Current `/query-plan` endpoint uses:

```python
plan = build_query_plan(
    topic_title=topic.title,
    topic_description=topic.description,
    original_query=payload.original_query,
    search_mode=payload.search_mode,
    paper_profile=preview_paper,
    ...
)
```

Replace the logic with:

```python
preview_paper: PaperProfile | None = None
if payload.search_mode == "paper_aware" and not payload.paper_context_id:
    raise HTTPException(status_code=400, detail="paper_context_id is required for paper_aware mode.")

if payload.search_mode == "paper_aware" and payload.paper_context_id:
    preview_paper = _load_or_extract_paper_profile(
        db=db,
        current_user=current_user,
        topic=topic,
        paper_context_id=payload.paper_context_id,
    )

effective_query = (payload.original_query or "").strip()
include_original_variant = True

if payload.search_mode == "paper_aware" and preview_paper is not None and not effective_query:
    effective_query = _paper_profile_default_query(preview_paper)
    include_original_variant = False

plan = build_query_plan(
    topic_title=topic.title,
    topic_description=topic.description,
    original_query=effective_query,
    search_mode=payload.search_mode,
    paper_profile=preview_paper,
    clarifying_answers=payload.clarifying_answers or {},
    relation_types=relation_types,
    max_query_variants=payload.max_query_variants,
    include_original_variant=include_original_variant,
)
```

Also update `QueryPlanLog.original_query` to:

```python
original_query=effective_query,
```

And include metadata in `plan_json` if useful:

```python
plan_payload = _query_plan_log_payload(...)
# Optional: include include_original_variant/effective_query in payload helper.
```

---

# Step 6 — Update scoring for PDF-only paper-aware search

## File

```text
src/research_rag/services/search_scoring.py
```

## Problem

Current paper-aware score always uses:

```text
0.20 original
0.25 expanded
0.25 paper
0.15 relation
0.10 topic
0.05 recency
```

But in PDF-only mode there is no user original query. The score should emphasize:

```text
query variants generated from paper profile
paper-profile similarity
relation match
```

---

## Simple implementation option

Modify `compute_mode3_score` to accept `has_original_query`:

```python
def compute_mode3_score(
    *,
    original_query_score: float = 0.0,
    expanded_query_score: float = 0.0,
    paper_profile_score: float = 0.0,
    relation_score: float = 0.0,
    topic_profile_score: float = 0.0,
    recency_score: float = 0.0,
    has_original_query: bool = True,
) -> tuple[float, dict]:
    if has_original_query:
        weights = {
            "original": 0.20,
            "expanded": 0.25,
            "paper": 0.25,
            "relation": 0.15,
            "topic": 0.10,
            "recency": 0.05,
        }
    else:
        weights = {
            "original": 0.00,
            "expanded": 0.35,
            "paper": 0.30,
            "relation": 0.20,
            "topic": 0.10,
            "recency": 0.05,
        }

    final_score = (
        weights["original"] * original_query_score
        + weights["expanded"] * expanded_query_score
        + weights["paper"] * paper_profile_score
        + weights["relation"] * relation_score
        + weights["topic"] * topic_profile_score
        + weights["recency"] * recency_score
    )

    return min(1.0, max(0.0, final_score)), weights
```

Then update calls in `score_variant_components`.

Current:

```python
final = compute_mode3_score(
    original_query_score=original_score,
    expanded_query_score=expanded_score,
    paper_profile_score=pp_s,
    relation_score=rel_s,
    topic_profile_score=tp_score,
    recency_score=recency,
)
```

Replace with:

```python
has_original_query = bool(oq)
final, mode3_weights = compute_mode3_score(
    original_query_score=original_score,
    expanded_query_score=expanded_score,
    paper_profile_score=pp_s,
    relation_score=rel_s,
    topic_profile_score=tp_score,
    recency_score=recency,
    has_original_query=has_original_query,
)
```

Then replace hardcoded weights:

```python
weights={"original": 0.2, "expanded": 0.25, "paper": 0.25, "relation": 0.15, "topic": 0.1, "recency": 0.05},
```

with:

```python
weights=mode3_weights,
```

Important: if `effective_query` is a generated display query, `oq` may be non-empty even though there was no original user query. Therefore, for full correctness, pass an explicit flag such as `has_original_user_query` from `api.py` into `planned_multi_query_search` and then into `score_variant_components`.

If you do not want to update function signatures deeply, use this simpler rule:

```python
has_original_query = any(str(m.get("type", "")).lower() == "original" for m in matched_variants)
```

This is better because in PDF-only mode query planning should not produce type `original`.

Use:

```python
has_original_query = any(str(m.get("type", "")).lower() == "original" for m in matched_variants)
```

instead of:

```python
has_original_query = bool(oq)
```

---

# Step 7 — Update multi-query retrieval only if necessary

## File

```text
src/research_rag/services/multi_query_retrieval.py
```

## Current behavior

This file passes `original_query` into scoring:

```python
score_variant_components(
    paper=...,
    original_query=original_query,
    matched_variants=...,
    query_plan=query_plan,
    ...
)
```

If you implement the scoring logic using `matched_variants` to detect whether an `original` variant exists, you may not need to change this file.

Recommended minimal approach:

```text
Do not modify multi_query_retrieval.py unless tests show that original_query is still affecting PDF-only scoring incorrectly.
```

If you want the clean approach, add:

```python
has_original_user_query: bool = True
```

to `planned_multi_query_search`, `hybrid_planned_search`, and pass it into `score_variant_components`.

---

# Step 8 — Update frontend flow

## File

```text
web/src/App.jsx
```

---

## Required change 8.1 — Allow paper-aware search without query

Current `runSearch()` starts with:

```js
if (!query.trim() || !token) return;
```

Replace with:

```js
if (!token) return;

const isPaperAware = searchMode === "paper_aware";

if (!selectedTopicId) {
  setError("Select a topic first.");
  return;
}

if (isPaperAware && !paperContextId) {
  setError("Upload a PDF first for paper-aware search.");
  return;
}

if (!isPaperAware && !query.trim()) {
  setError("Enter a search query.");
  return;
}
```

Remove the duplicate existing selected-topic and paper-aware checks if necessary.

---

## Required change 8.2 — Update `buildQueryPlanRequestBody()`

Current:

```js
original_query: query,
```

Replace with:

```js
original_query: searchMode === "paper_aware" ? (query.trim() || null) : query.trim(),
```

Full function should look like:

```js
function buildQueryPlanRequestBody() {
  const mode =
    searchMode === "simple_live" ? "llm_text" : searchMode === "live" ? "simple_live" : searchMode;
  return {
    topic_id: selectedTopicId,
    original_query: searchMode === "paper_aware" ? (query.trim() || null) : query.trim(),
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

---

## Required change 8.3 — Update search request payload

Current:

```js
query,
```

Replace with:

```js
query: searchMode === "paper_aware" ? (query.trim() || null) : query.trim(),
```

---

## Required change 8.4 — Do not extract keywords from empty query in paper-aware mode

Current code:

```js
let keywordsForSearch = [...selectedKeywords];
if (keywordsForSearch.length === 0) {
  setLoadingMessage("Extracting keywords with AI...");
  const extractData = await api("/extract-keywords", "POST", token, { query });
  keywordsForSearch = extractData.keywords || [];
  setAiExtractedKeywords(keywordsForSearch);
  setSelectedKeywords(keywordsForSearch);
}
```

Replace with:

```js
let keywordsForSearch = [...selectedKeywords];

if (searchMode !== "paper_aware" && keywordsForSearch.length === 0) {
  setLoadingMessage("Extracting keywords with AI...");
  const extractData = await api("/extract-keywords", "POST", token, { query: query.trim() });
  keywordsForSearch = extractData.keywords || [];
  setAiExtractedKeywords(keywordsForSearch);
  setSelectedKeywords(keywordsForSearch);
}

if (searchMode === "paper_aware" && !query.trim()) {
  keywordsForSearch = [];
}
```

Rationale:

The paper-aware query plan already uses extracted paper profile terms. Keyword extraction from an empty query is unnecessary and will fail because `/extract-keywords` requires a non-empty query.

---

## Required change 8.5 — Allow preview plan without query for paper-aware mode

Current:

```js
async function previewQueryPlan() {
  if (!query.trim() || !token || !selectedTopicId) return;
  if (searchMode === "paper_aware" && !paperContextId) {
    setError("Upload a PDF first to preview a paper-aware query plan.");
    return;
  }
  ...
}
```

Replace with:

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
  ...
}
```

---

## Required change 8.6 — Hide or relabel query input in paper-aware mode

Current UI always shows:

```jsx
<input
  className="field"
  value={query}
  onChange={(e) => setQuery(e.target.value)}
  onKeyDown={(e) => { if (e.key === 'Enter') { runSearch(); } }}
  placeholder="Describe the research question (AI will extract keywords automatically)"
  style={{ flex: 1, minWidth: "200px" }}
/>
```

Recommended UX option A: hide input completely for paper-aware mode.

```jsx
{searchMode !== "paper_aware" && (
  <input
    className="field"
    value={query}
    onChange={(e) => setQuery(e.target.value)}
    onKeyDown={(e) => { if (e.key === "Enter") { runSearch(); } }}
    placeholder="Describe the research question (AI will extract keywords automatically)"
    style={{ flex: 1, minWidth: "200px" }}
  />
)}
```

Recommended UX option B: keep optional focus input.

```jsx
<input
  className="field"
  value={query}
  onChange={(e) => setQuery(e.target.value)}
  onKeyDown={(e) => { if (e.key === "Enter") { runSearch(); } }}
  placeholder={
    searchMode === "paper_aware"
      ? "Optional focus, e.g., recent extensions, same dataset, or improve limitations"
      : "Describe the research question (AI will extract keywords automatically)"
  }
  style={{ flex: 1, minWidth: "200px" }}
/>
```

Recommended choice: **Option B**. It keeps the PDF as the primary source, but still lets the user narrow the search when needed.

---

## Required change 8.7 — Disable Extract button in paper-aware mode when query is empty

Current:

```jsx
disabled={isExtractingKeywords || !query.trim()}
```

Better:

```jsx
disabled={isExtractingKeywords || !query.trim() || searchMode === "paper_aware"}
```

Or hide the button:

```jsx
{searchMode !== "paper_aware" && (
  <button ...>
    {isExtractingKeywords ? "⏳ Extracting…" : "🔑 Extract"}
  </button>
)}
```

Recommended choice: hide it in paper-aware mode.

---

## Required change 8.8 — Auto-generate query plan after PDF upload

Current upload handler only sets PDF context:

```js
setPaperContextId(data.id);
setUploadedPaperName(data.filename || file.name);
setNotice("PDF uploaded. You can run paper-aware search.");
```

Target behavior:

```text
Upload PDF
   ↓
Set paper-aware mode
   ↓
Generate query plan from PDF profile
   ↓
Show plan to user
```

Update `handlePaperUpload(e)` after successful upload:

```js
setPaperContextId(data.id);
setUploadedPaperName(data.filename || file.name);
setSearchMode("paper_aware");
setNotice("PDF uploaded. Generating query plan from the paper...");

try {
  setPreviewPlanLoading(true);
  const planData = await api("/query-plan", "POST", token, {
    topic_id: selectedTopicId,
    original_query: null,
    search_mode: "paper_aware",
    paper_context_id: data.id,
    relation_types: relationTypes,
    clarifying_answers: clarifyingAnswers,
    max_query_variants: 8,
  });

  const plan = planData.plan || null;
  setQueryPlanPreview(plan);
  if (plan) {
    setEnabledVariantIndices(initVariantIndicesFromPlan(plan));
    setClarifyingSnapshotAtPlan({ ...clarifyingAnswers });
    setQueryPlanStale(false);
    setQueryPlanApproved(false);
  }
  setNotice("PDF uploaded and query plan generated from the paper. Review and approve it before searching.");
} catch (planErr) {
  setNotice("PDF uploaded. Query plan could not be generated automatically; click Preview Plan to try again.");
} finally {
  setPreviewPlanLoading(false);
}
```

Important: because state updates are async, use `data.id` directly instead of relying on `paperContextId` immediately after `setPaperContextId(data.id)`.

---

## Required change 8.9 — Clear query plan when clearing PDF

Current clear button:

```js
onClick={() => {
  setPaperContextId(null);
  setUploadedPaperName("");
}}
```

Replace with:

```js
onClick={() => {
  setPaperContextId(null);
  setUploadedPaperName("");
  setQueryPlanPreview(null);
  setEnabledVariantIndices([]);
  setQueryPlanApproved(false);
  setClarifyingAnswers({});
  setClarifyingSnapshotAtPlan({});
  setQueryPlanStale(false);
}}
```

---

# Step 9 — Optional: return paper profile in upload response

## Files

```text
src/research_rag/schemas.py
src/research_rag/api.py
web/src/App.jsx
```

## Reason

Current upload endpoint extracts `PaperProfile` but frontend only gets basic upload metadata. It would be useful to show what was extracted.

---

## Optional backend change

Find `PaperContextUploadResponse` in `schemas.py` and add:

```python
paper_profile: PaperProfile | None = None
```

Then in `/paper-context/upload`, return:

```python
return PaperContextUploadResponse(
    id=paper_ctx.id,
    filename=paper_ctx.filename,
    extracted_text_length=len(extracted_text or ""),
    paper_profile=paper_profile,
)
```

Frontend can then show:

```text
Detected title
Detected task/problem
Detected methods
Detected datasets
Detected limitations
```

This is optional but strongly recommended for transparency.

---

# Step 10 — Optional: add dedicated upload-and-plan endpoint

## File

```text
src/research_rag/api.py
```

Instead of frontend doing:

```text
POST /paper-context/upload
POST /query-plan
```

create one endpoint:

```text
POST /paper-context/upload-and-plan?topic_id=...
```

Return:

```json
{
  "paper_context": {
    "id": 1,
    "filename": "paper.pdf",
    "extracted_text_length": 12345
  },
  "paper_profile": {
    "title": "...",
    "problem": "...",
    "task": "...",
    "methods": [],
    "datasets": [],
    "key_terms": []
  },
  "query_plan": {
    "plan_id": "...",
    "research_intent": {},
    "query_variants": []
  }
}
```

This is cleaner but not required. The two-call frontend approach is easier to implement quickly.

---

# Step 11 — Add tests

## Test file 1

```text
tests/test_paper_aware_pdf_only.py
```

Add tests for schema validation.

Example:

```python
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


def test_search_request_rejects_non_paper_aware_blank_query():
    try:
        SearchRequest(topic_id=1, query="", search_mode="llm_text")
        assert False, "Expected validation error"
    except Exception:
        assert True


def test_query_plan_request_allows_pdf_only_paper_aware():
    payload = QueryPlanRequest(
        topic_id=1,
        original_query=None,
        search_mode="paper_aware",
        paper_context_id=10,
    )
    assert payload.original_query is None
```

---

## Test file 2

```text
tests/test_query_planning_pdf_only.py
```

Add tests for query planner behavior.

Example:

```python
from research_rag.schemas import PaperProfile
from research_rag.services.query_planning import build_fallback_query_plan


def test_pdf_only_fallback_does_not_create_original_variant():
    profile = PaperProfile(
        title="LLM-guided academic search",
        problem="scholarly paper retrieval",
        task="query planning",
        methods=["large language model query expansion"],
    )
    plan = build_fallback_query_plan(
        original_query=None,
        topic_description="research assistant",
        paper_profile=profile,
        include_original_variant=False,
    )
    assert plan.query_variants
    assert plan.query_variants[0].type != "original"
    assert "retrieval" in plan.query_variants[0].query.lower() or "query" in plan.query_variants[0].query.lower()
```

If you mock OpenAI, add test for `build_query_plan(... include_original_variant=False)`:

```python
def test_pdf_only_query_plan_has_no_original_variant(monkeypatch):
    def fake_llm_build_query_plan(**kwargs):
        assert kwargs["include_original_variant"] is False
        return {
            "plan_id": "x",
            "research_intent": {
                "primary_goal": "Find papers related to uploaded paper",
                "problem_scope": "paper-aware search",
                "key_terms": ["paper retrieval"],
                "facets": [],
            },
            "clarifying_questions": [],
            "query_variants": [
                {
                    "query": "scholarly paper retrieval query planning",
                    "type": "same_problem",
                    "priority": 0.9,
                    "rationale": "Same problem as uploaded paper",
                    "avoid": [],
                }
            ],
            "confidence": 0.8,
            "warnings": [],
        }

    monkeypatch.setattr(
        "research_rag.services.query_planning.llm_build_query_plan",
        fake_llm_build_query_plan,
    )

    from research_rag.services.query_planning import build_query_plan
    from research_rag.schemas import PaperProfile

    plan = build_query_plan(
        topic_title="Research RAG",
        topic_description="Search academic papers",
        original_query="paper retrieval query planning",
        search_mode="paper_aware",
        paper_profile=PaperProfile(problem="paper retrieval", task="query planning"),
        include_original_variant=False,
    )

    assert all(v.type != "original" for v in plan.query_variants)
```

---

# Step 12 — Manual QA checklist

After implementation, test these flows manually.

## Case A — Paper-aware PDF-only search

```text
1. Select a topic.
2. Select Paper-aware mode.
3. Upload a PDF.
4. Do not type anything in the query box.
5. Confirm query plan is generated from PDF.
6. Confirm no query variant has type="original".
7. Approve plan.
8. Click Search.
9. Confirm results are returned.
10. Confirm score breakdown uses paper/expanded/relation more than original.
```

Expected:

```text
No "query cannot be blank" error.
No "original" query variant generated from "research" or "PDF-only paper-aware search".
SearchRun.query contains a readable paper-derived effective query.
```

---

## Case B — Paper-aware with optional focus

```text
1. Upload PDF.
2. Type optional focus: "recent extensions".
3. Preview plan.
4. Confirm query variants combine paper profile + focus.
5. Confirm original variant may exist if include_original_variant=True.
```

Expected:

```text
The focus is treated as a user-provided narrowing instruction.
The plan still uses the uploaded paper profile.
```

---

## Case C — LLM text search still requires query

```text
1. Select LLM text mode.
2. Leave query blank.
3. Click Preview Plan or Search.
```

Expected:

```text
Frontend shows "Enter a search query".
Backend rejects blank query if frontend bypassed.
```

---

## Case D — Simple live search still requires query

```text
1. Select Simple live.
2. Leave query blank.
3. Click Search.
```

Expected:

```text
Frontend shows "Enter a search query".
Backend rejects blank query if frontend bypassed.
```

---

## Case E — Clear PDF resets paper-aware state

```text
1. Upload PDF.
2. Let plan generate.
3. Click Clear PDF.
```

Expected:

```text
paperContextId cleared.
queryPlanPreview cleared.
enabledVariantIndices cleared.
queryPlanApproved false.
```

---

# Step 13 — Recommended final UX

Use this frontend design:

```text
Search mode: Paper-aware
PDF upload: required
Query input: optional focus only
Preview Plan: enabled after PDF upload, even if query is empty
Search: requires approved plan
```

Recommended labels:

```text
Paper-aware (PDF-driven)
Upload PDF
Optional focus
Generate plan from paper
Approve plan
Search related papers
```

Do not label the optional focus as the main query.

---

# Step 14 — Summary of expected final pipeline

Final paper-aware flow:

```text
User selects Paper-aware mode
   ↓
User uploads PDF
   ↓
Backend extracts text and PaperProfile
   ↓
Frontend automatically requests /query-plan with original_query=null
   ↓
Backend builds effective query from PaperProfile for logging only
   ↓
Query planner generates variants from PaperProfile
   ↓
No forced original query variant
   ↓
User approves variants
   ↓
/search runs multi-query paper-aware retrieval
   ↓
Scoring emphasizes expanded variants + paper profile + relation match
   ↓
Results returned with score breakdown
```

---

# Step 15 — Minimal patch order

Implement in this order to reduce breakage:

```text
1. schemas.py
   - Allow query/original_query optional only for paper_aware.

2. query_planning.py
   - Add include_original_variant.
   - Avoid injecting original variant in PDF-only mode.
   - Ensure fallback has at least one paper-profile query.

3. openai_client.py
   - Add include_original_variant.
   - Make prompt conditional.

4. api.py
   - Add _paper_profile_default_query.
   - Compute effective_query.
   - Use include_original_variant=False for PDF-only paper-aware.
   - Update /query-plan endpoint.

5. search_scoring.py
   - Reweight mode3 when there is no original variant.

6. web/src/App.jsx
   - Remove query requirement for paper_aware.
   - Make query optional focus.
   - Skip keyword extraction when empty in paper_aware.
   - Auto-generate plan after upload.
   - Clear plan when clearing PDF.

7. tests
   - Add schema tests.
   - Add query-planning tests.
   - Manually test frontend flow.
```

---

# Step 16 — Do not do these shortcuts

Avoid these quick fixes:

```text
Do not send query="research" from frontend just to satisfy backend.
Do not keep type="original" for a generated PDF-derived query.
Do not preserve "Always keep original query" in the LLM prompt for PDF-only mode.
Do not call /extract-keywords with an empty query.
Do not score PDF-only paper-aware search with 20% weight assigned to original query.
```

These shortcuts will make the system appear to work, but the query plan and ranking will be polluted by artificial original queries.

---

# Final acceptance criteria

The change is complete when all of the following are true:

```text
[ ] User can select paper-aware mode, upload PDF, and generate a query plan without typing a query.
[ ] Backend accepts /query-plan paper_aware with original_query=null and paper_context_id set.
[ ] Backend accepts /search paper_aware with query=null and paper_context_id set.
[ ] Query plan generated from PDF-only mode has no forced type="original" variant.
[ ] Query plan contains meaningful variants from PaperProfile fields.
[ ] Search uses approved variants and returns results.
[ ] Score breakdown does not give 20% weight to original query when there is no original variant.
[ ] LLM text/simple live modes still require non-empty user query.
[ ] Clearing uploaded PDF clears the existing query plan.
[ ] Tests pass.
```
