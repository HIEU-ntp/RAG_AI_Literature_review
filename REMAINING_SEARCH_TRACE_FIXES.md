# Required Fixes for Search Trace Compatibility

This guide describes the remaining fixes needed after reviewing `A20-App-121(12).zip`.

The new code already implements most of the search-history and trace functionality, including:

- `SearchRun`
- `SearchResultLog`
- `QueryVariantTrace`
- `LLMTrace`
- `/search-history`
- `/search-history/{search_run_id}`
- `DELETE /search-history/{search_run_id}`
- basic tests in `tests/test_search_history.py`
- startup fixer `_fix_trace_tables()` for `user_events.search_run_id`

However, the implementation is not fully complete yet. The main missing part is that `/admin/cleanup` still deletes old data using the previous cleanup logic and does not remove the new trace tables. In addition, tests should be added to ensure this does not regress.

---

## Summary of Remaining Tasks

Implement the following fixes:

1. Update `/admin/cleanup` so it deletes all search trace tables safely.
2. Add a test for `/admin/cleanup` to ensure it removes `SearchRun` and all trace children.
3. Add a test for `_fix_trace_tables()` to ensure it adds `user_events.search_run_id` for old databases.

---

# Task 1: Update `/admin/cleanup` to Delete Search Trace Tables

## Problem

The current `/admin/cleanup` endpoint still uses the old deletion logic.

It deletes old rows from:

```text
user_events
user_profiles
annotations
reading_list_items
search_logs
research_topics
users
```

But it does not delete the new trace-related tables:

```text
search_runs
search_result_logs
query_variant_traces
llm_traces
query_plan_logs
paper_contexts
```

This can cause foreign-key errors when deleting users or topics, especially in PostgreSQL or SQLite with foreign keys enabled.

---

## File to Modify

```text
src/research_rag/api.py
```

Find the endpoint:

```python
@app.post("/admin/cleanup")
def cleanup_old_data(...):
    ...
```

Replace its deletion logic with a version that deletes trace children first, then search runs, then query plans/paper contexts/topics/users.

---

## Required Deletion Order

The deletion order must be:

```text
1. search_result_logs
2. query_variant_traces
3. llm_traces linked to search runs
4. standalone llm_traces for deleted users/topics
5. user_events
6. search_runs
7. user_profiles
8. annotations
9. reading_list_items
10. search_logs
11. query_plan_logs
12. paper_contexts
13. research_topics
14. users
```

The important rule is:

> Delete child rows before parent rows.

For example:

```text
SearchResultLog / QueryVariantTrace / LLMTrace
        ↓
SearchRun
        ↓
ResearchTopic / User / QueryPlanLog / PaperContext
```

---

## Suggested Replacement Code

Replace the body of `/admin/cleanup` with the following logic.

```python
@app.post("/admin/cleanup")
def cleanup_old_data(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")

    from sqlalchemy import text

    params = {"uid": current_user.id}

    # 1. Delete trace children for search runs owned by users that will be removed.
    db.execute(
        text(
            """
            DELETE FROM search_result_logs
            WHERE search_run_id IN (
                SELECT id FROM search_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )

    db.execute(
        text(
            """
            DELETE FROM query_variant_traces
            WHERE search_run_id IN (
                SELECT id FROM search_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )

    db.execute(
        text(
            """
            DELETE FROM llm_traces
            WHERE search_run_id IN (
                SELECT id FROM search_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )

    # 2. Delete standalone or preview LLM traces for users/topics that will be removed.
    # Some LLMTrace rows may not have search_run_id, e.g., query-plan preview traces.
    db.execute(
        text(
            """
            DELETE FROM llm_traces
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )

    # 3. Delete user events before deleting search_runs/topics/users.
    db.execute(
        text(
            """
            DELETE FROM user_events
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
               OR search_run_id IN (
                    SELECT id FROM search_runs WHERE user_id != :uid
               )
            """
        ),
        params,
    )

    # 4. Delete search runs after their child traces and events are deleted.
    db.execute(
        text(
            """
            DELETE FROM search_runs
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )

    # 5. Delete user profiles.
    db.execute(
        text(
            """
            DELETE FROM user_profiles
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )

    # 6. Delete annotations before reading list items.
    db.execute(
        text(
            """
            DELETE FROM annotations
            WHERE reading_list_item_id IN (
                SELECT id FROM reading_list_items WHERE user_id != :uid
            )
            """
        ),
        params,
    )

    # 7. Delete reading list items.
    db.execute(
        text("DELETE FROM reading_list_items WHERE user_id != :uid"),
        params,
    )

    # 8. Delete old search logs.
    db.execute(
        text(
            """
            DELETE FROM search_logs
            WHERE topic_id IN (
                SELECT id FROM research_topics WHERE user_id != :uid
            )
            """
        ),
        params,
    )

    # 9. Delete query plan logs before deleting users/topics.
    # SearchRun rows referencing these query plans were already deleted above.
    db.execute(
        text(
            """
            DELETE FROM query_plan_logs
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )

    # 10. Delete paper contexts before deleting users/topics.
    # SearchRun rows referencing these paper contexts were already deleted above.
    db.execute(
        text(
            """
            DELETE FROM paper_contexts
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )

    # 11. Delete topics owned by removed users.
    db.execute(
        text("DELETE FROM research_topics WHERE user_id != :uid"),
        params,
    )

    # 12. Delete users except the current admin.
    db.execute(
        text("DELETE FROM users WHERE id != :uid"),
        params,
    )

    db.commit()
    return {"status": "cleaned"}
```

---

## Notes

If the project supports databases where some trace tables may not exist yet, this endpoint can fail on old DBs.

If backward compatibility with partially migrated DBs is required, add a small helper to check table existence before executing each delete.

For example:

```python
def _table_exists(db: Session, table_name: str) -> bool:
    return db.execute(
        text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=:table_name"
        ),
        {"table_name": table_name},
    ).first() is not None
```

However, because the app already calls:

```python
Base.metadata.create_all(bind=get_engine())
```

the new tables should exist after startup.

---

# Task 2: Add Test for `/admin/cleanup`

## Goal

Add a test that proves `/admin/cleanup` deletes:

```text
SearchResultLog
QueryVariantTrace
LLMTrace
UserEvent
SearchRun
QueryPlanLog
PaperContext
ResearchTopic
User
```

for users that are not the current admin.

---

## File to Modify

```text
tests/test_search_history.py
```

Add a new test function.

---

## Required Imports

Make sure this test file imports the following models:

```python
from research_rag.models import (
    User,
    ResearchTopic,
    SearchRun,
    SearchResultLog,
    QueryVariantTrace,
    LLMTrace,
    UserEvent,
    QueryPlanLog,
    PaperContext,
)
```

If these imports already exist, extend them instead of duplicating.

---

## Suggested Test Code

Add this test to `tests/test_search_history.py`.

```python
def test_admin_cleanup_removes_search_runs_and_trace_tables(client, db_session):
    # Create admin user who will remain after cleanup.
    admin = User(
        email="admin@example.com",
        password_hash="hash",
        is_admin=True,
        email_verified=True,
    )
    db_session.add(admin)
    db_session.flush()

    # Create normal user who should be removed by cleanup.
    user = User(
        email="remove-me@example.com",
        password_hash="hash",
        is_admin=False,
        email_verified=True,
    )
    db_session.add(user)
    db_session.flush()

    topic = ResearchTopic(
        user_id=user.id,
        title="Topic to delete",
        description="This topic should be removed by admin cleanup.",
    )
    db_session.add(topic)
    db_session.flush()

    query_plan = QueryPlanLog(
        user_id=user.id,
        topic_id=topic.id,
        original_query="agentic search",
        search_mode="llm_text",
        plan_json='{"query_variants": []}',
    )
    db_session.add(query_plan)
    db_session.flush()

    paper_context = PaperContext(
        user_id=user.id,
        topic_id=topic.id,
        filename="paper.pdf",
        title="Uploaded Paper",
        extracted_text="Some extracted text.",
        profile_json='{"title": "Uploaded Paper"}',
    )
    db_session.add(paper_context)
    db_session.flush()

    search_run = SearchRun(
        user_id=user.id,
        topic_id=topic.id,
        query="agentic search",
        search_mode="llm_text",
        status="completed",
        query_plan_log_id=query_plan.id,
        paper_context_id=paper_context.id,
        result_count=1,
    )
    db_session.add(search_run)
    db_session.flush()

    result_log = SearchResultLog(
        search_run_id=search_run.id,
        rank=1,
        provider="semantic_scholar",
        provider_id="paper-1",
        title="Result Paper",
        abstract="Result abstract",
        relevance_score=0.9,
        score_breakdown_json='{"final": 0.9}',
        matched_query_variants_json='["agentic search"]',
    )
    db_session.add(result_log)

    variant_trace = QueryVariantTrace(
        search_run_id=search_run.id,
        query_variant="agentic search",
        variant_type="expanded",
        priority=1,
        provider="semantic_scholar",
        raw_candidate_count=10,
        filtered_candidate_count=5,
        deduped_candidate_count=5,
        latency_ms=123,
    )
    db_session.add(variant_trace)

    llm_trace = LLMTrace(
        search_run_id=search_run.id,
        user_id=user.id,
        topic_id=topic.id,
        stage="query_planning_search",
        model="test-model",
        input_json='{"query": "agentic search"}',
        output_json='{"query_variants": []}',
        latency_ms=50,
    )
    db_session.add(llm_trace)

    user_event = UserEvent(
        user_id=user.id,
        topic_id=topic.id,
        search_run_id=search_run.id,
        event_type="search",
        weight=1.0,
        query="agentic search",
    )
    db_session.add(user_event)

    db_session.commit()

    # Authenticate as admin.
    # Use the existing test auth helper if the project has one.
    # If the existing tests use monkeypatching for get_current_user,
    # follow that same pattern.
    response = client.post(
        "/admin/cleanup",
        headers={"Authorization": "Bearer admin-test-token"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "cleaned"

    assert db_session.query(SearchResultLog).count() == 0
    assert db_session.query(QueryVariantTrace).count() == 0
    assert db_session.query(LLMTrace).count() == 0
    assert db_session.query(UserEvent).filter(UserEvent.user_id == user.id).count() == 0
    assert db_session.query(SearchRun).filter(SearchRun.user_id == user.id).count() == 0
    assert db_session.query(QueryPlanLog).filter(QueryPlanLog.user_id == user.id).count() == 0
    assert db_session.query(PaperContext).filter(PaperContext.user_id == user.id).count() == 0
    assert db_session.query(ResearchTopic).filter(ResearchTopic.user_id == user.id).count() == 0
    assert db_session.query(User).filter(User.id == user.id).count() == 0

    # Admin should remain.
    assert db_session.query(User).filter(User.id == admin.id).count() == 1
```

---

## Important: Adapt Authentication to Existing Test Setup

The above test uses:

```python
headers={"Authorization": "Bearer admin-test-token"}
```

This may not work directly depending on how `tests/conftest.py` currently mocks auth.

Before finalizing the test, check how the existing tests authenticate users.

Search in the test files for:

```text
get_current_user
dependency_overrides
Authorization
Bearer
```

If the tests already override auth like this:

```python
app.dependency_overrides[get_current_user] = lambda: user
```

then use the same pattern:

```python
from research_rag.api import app, get_current_user

app.dependency_overrides[get_current_user] = lambda: admin
response = client.post("/admin/cleanup")
app.dependency_overrides.clear()
```

The final test should follow the project’s existing test style.

---

# Task 3: Add Test for `_fix_trace_tables()`

## Goal

Add a test to prove that old databases without `user_events.search_run_id` can be fixed by `_fix_trace_tables()`.

This protects against the previous blocker:

```text
sqlite3.OperationalError: table user_events has no column named search_run_id
```

---

## Recommended File

Create:

```text
tests/test_schema_fixers.py
```

---

## Suggested Test Code

```python
from sqlalchemy import create_engine, inspect, text

from research_rag.api import _fix_trace_tables
from research_rag import api as api_module


def test_fix_trace_tables_adds_user_events_search_run_id(monkeypatch, tmp_path):
    db_path = tmp_path / "old_schema.db"
    engine = create_engine(f"sqlite:///{db_path}", future=True)

    # Create a deliberately old user_events table without search_run_id.
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE user_events (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    topic_id INTEGER,
                    provider VARCHAR,
                    provider_id VARCHAR,
                    event_type VARCHAR NOT NULL,
                    weight FLOAT NOT NULL,
                    query TEXT,
                    created_at DATETIME
                )
                """
            )
        )

    # Patch get_engine used by _fix_trace_tables() so the fixer runs on this test DB.
    monkeypatch.setattr(api_module, "get_engine", lambda: engine)

    _fix_trace_tables()

    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("user_events")}

    assert "search_run_id" in columns

    indexes = inspector.get_indexes("user_events")
    index_names = {index["name"] for index in indexes}

    assert "ix_user_events_search_run_id" in index_names
```

---

## Notes

This test intentionally does not call:

```python
Base.metadata.create_all()
```

because the goal is to simulate an old database where `user_events` exists but the new column does not.

If the project’s import path differs, adjust:

```python
from research_rag.api import _fix_trace_tables
from research_rag import api as api_module
```

accordingly.

---

# Optional Improvement: Make `_fix_trace_tables()` More Generic

The current fixer only adds:

```text
user_events.search_run_id
```

That is enough for the current blocker.

However, if future deployments may have partially created trace tables, consider adding checks for all new trace tables:

```text
search_runs
search_result_logs
query_variant_traces
llm_traces
```

But do not manually create full tables inside `_fix_trace_tables()` if the app already uses:

```python
Base.metadata.create_all(bind=get_engine())
```

The startup order should remain:

```python
Base.metadata.create_all(bind=get_engine())
_fix_user_profiles_table()
_fix_trace_tables()
```

---

# Final Acceptance Criteria

After implementing the fixes, the following should be true:

## Functional Criteria

- `/admin/cleanup` succeeds without foreign-key errors.
- `/admin/cleanup` deletes trace data for removed users.
- `/admin/cleanup` keeps the current admin user.
- Deleted users no longer have:
  - topics
  - search runs
  - search result logs
  - query variant traces
  - LLM traces
  - query plan logs
  - paper contexts
  - user events

## Migration Criteria

- Old DBs without `user_events.search_run_id` are fixed automatically on startup.
- `_fix_trace_tables()` creates:
  - `user_events.search_run_id`
  - `ix_user_events_search_run_id`

## Test Criteria

Run:

```bash
pip install -r requirements.txt
pytest -q tests/test_search_history.py tests/test_schema_fixers.py
```

Expected result:

```text
all tests pass
```

If there are existing unrelated failing tests, at minimum these tests must pass:

```bash
pytest -q tests/test_search_history.py::test_admin_cleanup_removes_search_runs_and_trace_tables
pytest -q tests/test_schema_fixers.py::test_fix_trace_tables_adds_user_events_search_run_id
```

---

# Developer Checklist

Use this checklist before submitting the final code.

```text
[ ] Updated /admin/cleanup in src/research_rag/api.py
[ ] /admin/cleanup deletes SearchResultLog before SearchRun
[ ] /admin/cleanup deletes QueryVariantTrace before SearchRun
[ ] /admin/cleanup deletes LLMTrace before SearchRun/User/Topic
[ ] /admin/cleanup deletes UserEvent before SearchRun/User/Topic
[ ] /admin/cleanup deletes SearchRun before QueryPlanLog/PaperContext/Topic/User
[ ] /admin/cleanup deletes QueryPlanLog before User/Topic
[ ] /admin/cleanup deletes PaperContext before User/Topic
[ ] Added test_admin_cleanup_removes_search_runs_and_trace_tables
[ ] Added test_fix_trace_tables_adds_user_events_search_run_id
[ ] Tests pass locally
```

---

# Important Non-Blocking Reminder

This guide focuses only on the remaining search-trace compatibility tasks.

The ZIP still contains files that should not be shared or committed:

```text
.env
firebase-sa-key.json
web/.env.local
web/.env.production
research_rag.db
.git
web/node_modules
web/dist
```

Before sharing or deploying the project, remove these files from the package and rotate any exposed keys if they are real.
