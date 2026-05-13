# Implementation Guide: Fix Search Trace Compatibility, Cleanup, and Tests

This guide describes the required code changes for the current `A20-App-121` project after adding search history and tracing features.

The goal is to finish three tasks:

1. Add a migration/startup fixer for `user_events.search_run_id`.
2. Update `delete_topic` and admin/user cleanup so `SearchRun`, `SearchResultLog`, `QueryVariantTrace`, and `LLMTrace` are deleted safely.
3. Add minimum tests for `/search-history`.

The instructions below are written for an AI coding assistant. Please apply the changes directly in the project codebase.

---

## Current Problem Summary

The project already added the following tracing models:

- `SearchRun`
- `SearchResultLog`
- `QueryVariantTrace`
- `LLMTrace`

The project also added `search_run_id` to `UserEvent` in the SQLAlchemy model:

```python
search_run_id = mapped_column(ForeignKey("search_runs.id"), nullable=True, index=True)
```

However, the existing SQLite database file `research_rag.db` does **not** contain the `search_run_id` column in the `user_events` table. Therefore, when `/search` or `/reading-list/save` tries to log a user event with `search_run_id`, the app may crash with an error similar to:

```text
sqlite3.OperationalError: table user_events has no column named search_run_id
```

In addition, deleting topics/users currently does not fully delete trace-related records. This can create foreign-key errors in PostgreSQL or leave orphan trace data.

Finally, the new `/search-history` endpoints need basic tests.

---

# Task 1 — Add Migration / Startup Fixer for `user_events.search_run_id`

## Objective

Make the app compatible with existing databases by automatically adding the missing `search_run_id` column to the `user_events` table if it does not already exist.

This task is required because `Base.metadata.create_all(...)` only creates missing tables. It does **not** add missing columns to existing tables.

---

## Files to Modify

Primary file:

```text
src/research_rag/api.py
```

Possibly referenced files:

```text
src/research_rag/db.py
src/research_rag/models.py
```

---

## Step 1.1 — Check existing startup schema-fix pattern

Open:

```text
src/research_rag/api.py
```

Look for startup code similar to:

```python
Base.metadata.create_all(bind=get_engine())
_fix_user_profiles_table()
```

or any existing schema fixer such as:

```python
def _fix_user_profiles_table():
    ...
```

Add the new trace fixer next to the existing schema fixer.

---

## Step 1.2 — Add imports if missing

At the top of `src/research_rag/api.py`, ensure these imports exist:

```python
from sqlalchemy import inspect, text
```

If `inspect` or `text` is already imported, do not duplicate.

---

## Step 1.3 — Add `_fix_trace_tables()` function

Add this function near the existing startup/schema-fix helper functions:

```python
def _fix_trace_tables() -> None:
    """Apply small backward-compatible schema fixes for search tracing tables.

    This project currently does not use Alembic migrations. `create_all()` creates
    missing tables, but it does not add missing columns to existing tables.

    The `search_run_id` column was added to UserEvent after some databases had
    already been created, so we add it here if necessary.
    """
    engine = get_engine()
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    if "user_events" not in tables:
        return

    columns = {column["name"] for column in inspector.get_columns("user_events")}

    with engine.begin() as conn:
        if "search_run_id" not in columns:
            conn.execute(text("ALTER TABLE user_events ADD COLUMN search_run_id INTEGER"))

        # Optional but useful for SQLite/PostgreSQL performance. Creating an index
        # can fail if it already exists, so use IF NOT EXISTS.
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_user_events_search_run_id "
                "ON user_events (search_run_id)"
            )
        )
```

Why this is enough:

- Existing events can have `NULL` search run IDs.
- The new column is nullable in the model, so existing rows remain valid.
- SQLite supports `ALTER TABLE ... ADD COLUMN` for nullable columns.
- The index improves lookup and is safe with `IF NOT EXISTS`.

---

## Step 1.4 — Call `_fix_trace_tables()` during startup

In the startup section of `api.py`, after `Base.metadata.create_all(...)`, call:

```python
_fix_trace_tables()
```

The order should be:

```python
Base.metadata.create_all(bind=get_engine())
_fix_user_profiles_table()
_fix_trace_tables()
```

If `_fix_user_profiles_table()` does not exist, just call `_fix_trace_tables()` after `create_all()`.

---

## Step 1.5 — Make the fixer robust

The startup should not crash just because the index creation fails on a specific DB backend. If the project already uses logging around existing fixers, follow the same pattern.

Recommended robust version:

```python
try:
    _fix_trace_tables()
except Exception as exc:
    logger.warning("Trace table schema fixer failed: %s", exc)
```

However, if the existing app treats schema-fix failures as fatal, follow the existing style.

---

## Step 1.6 — Optional long-term improvement: add Alembic migration

If the project uses Alembic later, create a migration like:

```python
def upgrade():
    op.add_column("user_events", sa.Column("search_run_id", sa.Integer(), nullable=True))
    op.create_index("ix_user_events_search_run_id", "user_events", ["search_run_id"])
    op.create_foreign_key(
        "fk_user_events_search_run_id_search_runs",
        "user_events",
        "search_runs",
        ["search_run_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade():
    op.drop_constraint("fk_user_events_search_run_id_search_runs", "user_events", type_="foreignkey")
    op.drop_index("ix_user_events_search_run_id", table_name="user_events")
    op.drop_column("user_events", "search_run_id")
```

But for the current project, the startup fixer is the required immediate fix.

---

## Acceptance Criteria for Task 1

After applying this task:

1. Starting the app with an old `research_rag.db` does not crash.
2. The `user_events` table contains a nullable `search_run_id` column.
3. Calling `/search` does not fail when `log_user_event(..., search_run_id=...)` is executed.
4. Calling `/reading-list/save` with `search_run_id` does not fail.
5. Existing databases without the new column are automatically upgraded at startup.

---

# Task 2 — Update Topic/User Cleanup for Search Trace Tables

## Objective

When deleting a topic or user, delete all related trace records safely and in the correct order:

- `SearchResultLog`
- `QueryVariantTrace`
- `LLMTrace`
- `UserEvent`
- `SearchRun`
- `QueryPlanLog`
- other existing topic/user records

This prevents foreign-key errors and orphaned trace records.

---

## Files to Modify

Primary file:

```text
src/research_rag/api.py
```

Potentially referenced files:

```text
src/research_rag/models.py
```

---

## Step 2.1 — Ensure trace models are imported in `api.py`

In `src/research_rag/api.py`, find the import block from `research_rag.models`.

Make sure these models are imported:

```python
from research_rag.models import (
    ...,
    SearchRun,
    SearchResultLog,
    QueryVariantTrace,
    LLMTrace,
)
```

Do not duplicate imports. Add only missing names.

---

## Step 2.2 — Add a reusable helper to delete traces by search run IDs

Add this helper near other internal helper functions in `api.py`:

```python
def _delete_search_run_children(db: Session, search_run_ids: list[int]) -> None:
    """Delete child trace rows for the given search runs.

    Delete child tables before deleting SearchRun rows to avoid foreign-key
    constraint errors in PostgreSQL and other strict databases.
    """
    if not search_run_ids:
        return

    db.query(SearchResultLog).filter(
        SearchResultLog.search_run_id.in_(search_run_ids)
    ).delete(synchronize_session=False)

    db.query(QueryVariantTrace).filter(
        QueryVariantTrace.search_run_id.in_(search_run_ids)
    ).delete(synchronize_session=False)

    db.query(LLMTrace).filter(
        LLMTrace.search_run_id.in_(search_run_ids)
    ).delete(synchronize_session=False)
```

Important: this helper does **not** delete `SearchRun` itself. It only deletes child rows.

---

## Step 2.3 — Update `delete_topic()` cleanup

Find the endpoint/function similar to:

```python
@app.delete("/topics/{topic_id}")
def delete_topic(...):
    ...
```

Currently it likely deletes items such as:

```python
db.query(ReadingListItem).filter(...).delete(...)
db.query(SearchLog).filter(...).delete(...)
db.query(UserEvent).filter(...).delete(...)
db.query(QueryPlanLog).filter(...).delete(...)
db.query(PaperContext).filter(...).delete(...)
db.delete(topic)
```

Replace or extend the cleanup logic so trace records are deleted before deleting topic/query plan/paper context rows.

Recommended structure:

```python
@app.delete("/topics/{topic_id}")
def delete_topic(
    topic_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    topic = (
        db.query(ResearchTopic)
        .filter(
            ResearchTopic.id == topic_id,
            ResearchTopic.user_id == current_user.id,
        )
        .first()
    )
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    search_run_ids = [
        row[0]
        for row in db.query(SearchRun.id)
        .filter(SearchRun.topic_id == topic_id)
        .all()
    ]

    _delete_search_run_children(db, search_run_ids)

    # User events may reference search_run_id. Delete them before SearchRun.
    db.query(UserEvent).filter(UserEvent.topic_id == topic_id).delete(
        synchronize_session=False
    )

    if search_run_ids:
        db.query(SearchRun).filter(SearchRun.id.in_(search_run_ids)).delete(
            synchronize_session=False
        )

    # Existing cleanup logic. Keep existing project-specific deletions.
    db.query(ReadingListItem).filter(ReadingListItem.topic_id == topic_id).delete(
        synchronize_session=False
    )
    db.query(SearchLog).filter(SearchLog.topic_id == topic_id).delete(
        synchronize_session=False
    )
    db.query(Annotation).filter(Annotation.topic_id == topic_id).delete(
        synchronize_session=False
    ) if "Annotation" in globals() else None
    db.query(QueryPlanLog).filter(QueryPlanLog.topic_id == topic_id).delete(
        synchronize_session=False
    )
    db.query(PaperContext).filter(PaperContext.topic_id == topic_id).delete(
        synchronize_session=False
    )

    db.delete(topic)
    db.commit()

    return {"ok": True}
```

Adapt the exact code to the current function style. Do not introduce `Annotation` cleanup if annotations are already deleted elsewhere or if the model has a different field structure.

Important ordering:

```text
SearchResultLog / QueryVariantTrace / LLMTrace
→ UserEvent
→ SearchRun
→ QueryPlanLog / PaperContext / SearchLog / ReadingListItem / Annotation
→ ResearchTopic
```

---

## Step 2.4 — Update admin delete user cleanup

Find admin user deletion endpoint in `api.py`. It may look like:

```python
@app.delete("/admin/users/{user_id}")
def admin_delete_user(...):
    ...
```

or similar.

Update it to delete trace records belonging to that user.

Recommended logic:

```python
search_run_ids = [
    row[0]
    for row in db.query(SearchRun.id)
    .filter(SearchRun.user_id == user_id)
    .all()
]

_delete_search_run_children(db, search_run_ids)

# Delete user events before deleting SearchRun.
db.query(UserEvent).filter(UserEvent.user_id == user_id).delete(
    synchronize_session=False
)

if search_run_ids:
    db.query(SearchRun).filter(SearchRun.id.in_(search_run_ids)).delete(
        synchronize_session=False
    )
```

Then keep existing cleanup for:

```text
ReadingListItem
Annotation
SearchLog
QueryPlanLog
PaperContext
ResearchTopic
UserProfile
User
```

Recommended deletion order for user cleanup:

```text
1. Find all topic IDs for user.
2. Find all search_run_ids for user.
3. Delete SearchResultLog, QueryVariantTrace, LLMTrace by search_run_ids.
4. Delete UserEvent by user_id.
5. Delete SearchRun by user_id.
6. Delete ReadingListItem, Annotation, SearchLog.
7. Delete QueryPlanLog and PaperContext.
8. Delete ResearchTopic.
9. Delete UserProfile.
10. Delete User.
```

If there are relationships with cascading deletes already configured, still prefer explicit deletion here for compatibility.

---

## Step 2.5 — Update delete search history endpoint if needed

The new endpoint likely exists:

```text
DELETE /search-history/{search_run_id}
```

Ensure it deletes children in this order:

```python
_delete_search_run_children(db, [search_run_id])

db.query(UserEvent).filter(UserEvent.search_run_id == search_run_id).delete(
    synchronize_session=False
)

db.delete(search_run)
db.commit()
```

Important: check ownership first:

```python
search_run = (
    db.query(SearchRun)
    .filter(SearchRun.id == search_run_id, SearchRun.user_id == current_user.id)
    .first()
)
if not search_run:
    raise HTTPException(status_code=404, detail="Search run not found")
```

---

## Step 2.6 — Optional model-level cascade improvement

In `models.py`, if relationships exist, you can add cascade rules:

```python
results = relationship(
    "SearchResultLog",
    back_populates="search_run",
    cascade="all, delete-orphan",
)
variant_traces = relationship(
    "QueryVariantTrace",
    back_populates="search_run",
    cascade="all, delete-orphan",
)
llm_traces = relationship(
    "LLMTrace",
    back_populates="search_run",
    cascade="all, delete-orphan",
)
```

But do not rely only on ORM cascade if the app uses bulk `query(...).delete(...)`, because bulk deletes bypass ORM cascades.

The explicit cleanup in `api.py` is still required.

---

## Acceptance Criteria for Task 2

After applying this task:

1. Deleting a topic no longer leaves trace rows behind.
2. Deleting a topic does not fail because `SearchRun` references `ResearchTopic`, `QueryPlanLog`, or `PaperContext`.
3. Admin deleting a user removes that user's search runs and trace records.
4. Deleting one search history item removes:
   - `SearchRun`
   - `SearchResultLog`
   - `QueryVariantTrace`
   - `LLMTrace`
   - linked `UserEvent` rows
5. The app works on SQLite and should also work on PostgreSQL with foreign-key constraints.

---

# Task 3 — Add Minimum Tests for `/search-history`

## Objective

Add tests that verify the new search history and trace endpoints work correctly.

Minimum required behavior:

1. `/search` returns `search_run_id`.
2. `/search-history` returns the search run.
3. `/search-history/{search_run_id}` returns detailed traces/results.
4. `DELETE /search-history/{search_run_id}` deletes the run and its children.
5. Users cannot access another user's search history.

---

## Files to Add or Modify

Add tests under:

```text
tests/
```

Recommended new file:

```text
tests/test_search_history.py
```

If the project already has a test structure, follow the existing pattern.

---

## Step 3.1 — Check existing test infrastructure

First check whether these files exist:

```text
tests/conftest.py
pytest.ini
pyproject.toml
```

If there is existing test setup, reuse it.

If no test setup exists, add a minimal one.

---

## Step 3.2 — Add test dependencies if missing

Check `requirements.txt`.

If missing, add:

```text
pytest
httpx
```

If using FastAPI `TestClient`, `httpx` is usually needed by Starlette/FastAPI.

---

## Step 3.3 — Create `tests/conftest.py` if no fixture exists

Add a minimal test setup that uses an isolated SQLite database.

File:

```text
tests/conftest.py
```

Suggested content:

```python
import os
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    """Create a test client with an isolated temporary SQLite database.

    Adjust environment variable names to match the project settings.
    """
    db_fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(db_fd)

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("JWT_SECRET", "test-secret")
    monkeypatch.setenv("ENV", "test")

    # Import app after env vars are set.
    from research_rag.api import app

    with TestClient(app) as test_client:
        yield test_client

    try:
        os.remove(db_path)
    except FileNotFoundError:
        pass
```

Important:

- If the app imports settings before the fixture sets env vars, this may not work because settings are cached.
- If the project has a `get_engine()` cache, clear/reset it if necessary.
- If existing fixtures already solve this, use them instead.

---

## Step 3.4 — Prefer direct DB setup over calling real search providers

Do **not** make tests call real OpenAI, Semantic Scholar, arXiv, Qdrant, or Firebase.

Use one of these strategies:

### Strategy A — Directly create database records

This is the most stable approach for `/search-history` endpoint tests.

Create:

- one `User`
- one `ResearchTopic`
- one `SearchRun`
- one `SearchResultLog`
- one `QueryVariantTrace`
- one `LLMTrace`

Then call:

```text
GET /search-history
GET /search-history/{id}
DELETE /search-history/{id}
```

### Strategy B — Mock search internals

Patch live retrieval functions so `/search` returns fake papers and creates logs naturally.

This tests more of the full pipeline but is more fragile.

For minimum tests, use Strategy A first.

---

## Step 3.5 — Add helper for authentication

Look at how `get_current_user` is implemented in `auth.py` and how existing tests authenticate.

If there is no simple test auth, override the FastAPI dependency in tests.

Example:

```python
from research_rag.api import app, get_current_user
from research_rag.models import User


def override_current_user():
    return test_user

app.dependency_overrides[get_current_user] = override_current_user
```

However, the exact dependency name may be imported from `research_rag.auth`. Use the actual dependency used in `api.py`.

Recommended pattern inside each test:

```python
app.dependency_overrides[get_current_user] = lambda: user
try:
    response = client.get("/search-history")
finally:
    app.dependency_overrides.clear()
```

---

## Step 3.6 — Add test file `tests/test_search_history.py`

Suggested test content. Adjust imports and DB session setup to match the project.

```python
from datetime import datetime, timezone

from research_rag.api import app, get_current_user
from research_rag.db import SessionLocal
from research_rag.models import (
    User,
    ResearchTopic,
    SearchRun,
    SearchResultLog,
    QueryVariantTrace,
    LLMTrace,
    UserEvent,
)


def _create_user(db, email="user@example.com"):
    user = User(email=email, password_hash="test", is_active=True)
    db.add(user)
    db.flush()
    return user


def _create_topic(db, user):
    topic = ResearchTopic(
        user_id=user.id,
        title="Test Topic",
        description="Test topic description",
    )
    db.add(topic)
    db.flush()
    return topic


def _create_search_run_with_traces(db, user, topic):
    run = SearchRun(
        user_id=user.id,
        topic_id=topic.id,
        query="agentic literature search",
        search_mode="llm_text",
        request_json='{"top_k": 5}',
        status="completed",
        result_count=1,
        latency_ms=123,
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
    )
    db.add(run)
    db.flush()

    result = SearchResultLog(
        search_run_id=run.id,
        rank=1,
        provider="semantic_scholar",
        provider_id="paper-1",
        title="Test Paper",
        abstract="This is a test abstract.",
        year=2025,
        url="https://example.com/paper-1",
        relevance_score=0.91,
        relevance_summary="Relevant test paper.",
        score_breakdown_json='{"original_query_score": 0.9}',
        matched_query_variants_json='["agentic literature search"]',
    )
    db.add(result)

    variant = QueryVariantTrace(
        search_run_id=run.id,
        query_variant="agentic literature search",
        variant_type="llm_generated",
        priority=1,
        provider="semantic_scholar",
        raw_candidate_count=10,
        filtered_candidate_count=5,
        deduped_candidate_count=4,
        latency_ms=50,
        error=None,
    )
    db.add(variant)

    llm_trace = LLMTrace(
        search_run_id=run.id,
        stage="query_planning_search",
        model="test-model",
        input_json='{"query": "agentic literature search"}',
        output_json='{"query_variants": ["agentic literature search"]}',
        prompt_tokens=10,
        completion_tokens=20,
        latency_ms=30,
        error=None,
    )
    db.add(llm_trace)

    event = UserEvent(
        user_id=user.id,
        topic_id=topic.id,
        search_run_id=run.id,
        event_type="search",
        weight=1.0,
        query="agentic literature search",
    )
    db.add(event)

    db.commit()
    db.refresh(run)
    return run


def test_search_history_list_returns_runs(client):
    db = SessionLocal()
    try:
        user = _create_user(db)
        topic = _create_topic(db, user)
        run = _create_search_run_with_traces(db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        response = client.get("/search-history")
        app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert any(item["id"] == run.id for item in data)
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_search_history_detail_returns_results_and_traces(client):
    db = SessionLocal()
    try:
        user = _create_user(db)
        topic = _create_topic(db, user)
        run = _create_search_run_with_traces(db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        response = client.get(f"/search-history/{run.id}")
        app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == run.id
        assert data["query"] == "agentic literature search"
        assert len(data.get("results", [])) == 1
        assert len(data.get("variant_traces", [])) == 1
        assert len(data.get("llm_traces", [])) == 1
        assert data["results"][0]["title"] == "Test Paper"
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_search_history_detail_forbidden_for_other_user(client):
    db = SessionLocal()
    try:
        owner = _create_user(db, "owner@example.com")
        other = _create_user(db, "other@example.com")
        topic = _create_topic(db, owner)
        run = _create_search_run_with_traces(db, owner, topic)

        app.dependency_overrides[get_current_user] = lambda: other
        response = client.get(f"/search-history/{run.id}")
        app.dependency_overrides.clear()

        assert response.status_code in (403, 404)
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_delete_search_history_removes_children(client):
    db = SessionLocal()
    try:
        user = _create_user(db)
        topic = _create_topic(db, user)
        run = _create_search_run_with_traces(db, user, topic)
        run_id = run.id

        app.dependency_overrides[get_current_user] = lambda: user
        response = client.delete(f"/search-history/{run_id}")
        app.dependency_overrides.clear()

        assert response.status_code == 200

        assert db.query(SearchRun).filter(SearchRun.id == run_id).count() == 0
        assert db.query(SearchResultLog).filter(SearchResultLog.search_run_id == run_id).count() == 0
        assert db.query(QueryVariantTrace).filter(QueryVariantTrace.search_run_id == run_id).count() == 0
        assert db.query(LLMTrace).filter(LLMTrace.search_run_id == run_id).count() == 0
        assert db.query(UserEvent).filter(UserEvent.search_run_id == run_id).count() == 0
    finally:
        app.dependency_overrides.clear()
        db.close()
```

Notes:

- The field names for `User`, `ResearchTopic`, and trace models may differ slightly in the actual code. Adjust the test constructors to match `models.py`.
- If `User` requires more fields, add them.
- If `ResearchTopic` uses `name` instead of `title`, adjust accordingly.
- If date fields are auto-generated, you can omit them.
- If `get_current_user` is imported from another module, import and override the exact dependency object used by the route.

---

## Step 3.7 — Optional full-pipeline test for `/search`

If feasible, add one test proving that `/search` returns `search_run_id`.

Do not call real external services. Monkeypatch retrieval functions.

Example outline:

```python
def test_search_returns_search_run_id(client, monkeypatch):
    # 1. Create user and topic.
    # 2. Override auth.
    # 3. Monkeypatch retrieval function to return one fake paper result.
    # 4. POST /search.
    # 5. Assert response.status_code == 200.
    # 6. Assert response.json()["search_run_id"] is not None.
```

Because the actual retrieval function names may differ, inspect `/search` in `api.py` and patch the function that performs live/planned retrieval.

Minimum check:

```python
assert "search_run_id" in data
assert data["search_run_id"] is not None
```

---

## Step 3.8 — Run tests

Run:

```bash
pytest -q tests/test_search_history.py
```

If the project has import path issues, run with:

```bash
PYTHONPATH=src pytest -q tests/test_search_history.py
```

For Windows PowerShell:

```powershell
$env:PYTHONPATH="src"
pytest -q tests/test_search_history.py
```

---

## Acceptance Criteria for Task 3

After applying this task:

1. `pytest -q tests/test_search_history.py` passes.
2. `/search-history` returns only the current user's runs.
3. `/search-history/{search_run_id}` returns:
   - search run metadata
   - logged results
   - query variant traces
   - LLM traces
4. Deleting a search history item removes all child rows.
5. Another user cannot read or delete someone else's search run.

---

# Final Checklist

Before considering the implementation complete, verify the following:

## Database compatibility

- [ ] Starting with an old SQLite database automatically adds `user_events.search_run_id`.
- [ ] `/search` works without DB column errors.
- [ ] `/reading-list/save` works when `search_run_id` is provided.

## Cleanup behavior

- [ ] Deleting a topic deletes all linked `SearchRun` rows.
- [ ] Deleting a topic deletes all linked trace child rows.
- [ ] Admin deleting a user deletes all linked search trace data.
- [ ] Deleting one search history item deletes only that search run and its children.

## API behavior

- [ ] `GET /search-history` lists the current user's runs.
- [ ] `GET /search-history/{id}` returns detail for the current user's run.
- [ ] `GET /search-history/{id}` returns 404 or 403 for another user's run.
- [ ] `DELETE /search-history/{id}` deletes the current user's run.

## Tests

- [ ] Add `tests/test_search_history.py`.
- [ ] Tests do not call OpenAI, Semantic Scholar, arXiv, Firebase, or Qdrant.
- [ ] Tests use isolated test DB or existing project test fixtures.
- [ ] Tests pass with `PYTHONPATH=src pytest -q`.

---

# Recommended Commit Message

```text
fix(search-tracing): add schema fixer, cleanup trace deletes, and search history tests
```

Recommended commit body:

```text
- Add startup schema fixer for user_events.search_run_id
- Delete search trace child rows before SearchRun deletion
- Update topic/user/search-history cleanup paths
- Add minimum tests for search history list/detail/delete behavior
```
