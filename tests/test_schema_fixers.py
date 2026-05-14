from sqlalchemy import create_engine, inspect, text

import research_rag.api as api_module
from research_rag.api import _fix_review_trace_tables, _fix_trace_tables


def test_fix_trace_tables_adds_user_events_search_run_id(monkeypatch, tmp_path):
    db_path = tmp_path / "old_schema.db"
    engine = create_engine(f"sqlite:///{db_path}")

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

    monkeypatch.setattr(api_module, "get_engine", lambda: engine)

    _fix_trace_tables()

    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("user_events")}

    assert "search_run_id" in columns

    index_names = {idx["name"] for idx in inspector.get_indexes("user_events")}

    assert "ix_user_events_search_run_id" in index_names


def test_fix_review_trace_tables_adds_review_run_id(monkeypatch, tmp_path):
    db_path = tmp_path / "llm_old.db"
    engine = create_engine(f"sqlite:///{db_path}")

    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE llm_traces (
                    id INTEGER PRIMARY KEY,
                    search_run_id INTEGER,
                    user_id INTEGER,
                    topic_id INTEGER,
                    stage VARCHAR,
                    model VARCHAR,
                    input_json TEXT,
                    output_json TEXT,
                    prompt_tokens INTEGER,
                    completion_tokens INTEGER,
                    total_tokens INTEGER,
                    latency_ms INTEGER,
                    error TEXT,
                    created_at DATETIME
                )
                """
            )
        )

    monkeypatch.setattr(api_module, "get_engine", lambda: engine)

    _fix_review_trace_tables()

    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("llm_traces")}

    assert "review_run_id" in columns

    index_names = {idx["name"] for idx in inspector.get_indexes("llm_traces")}

    assert "ix_llm_traces_review_run_id" in index_names
