from datetime import datetime, timezone


def _session():
    from research_rag.db import get_session_factory

    return get_session_factory()()


def _create_user(db, email="user@example.com"):
    from research_rag.models import User

    user = User(
        email=email,
        full_name="Test User",
        password_hash="test",
        is_admin=False,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def _create_topic(db, user):
    from research_rag.models import ResearchTopic

    topic = ResearchTopic(
        user_id=user.id,
        title="Test Topic",
        description="Test topic description",
    )
    db.add(topic)
    db.flush()
    return topic


def _create_search_run_with_traces(db, user, topic):
    from research_rag.models import (
        LLMTrace,
        QueryVariantTrace,
        SearchResultLog,
        SearchRun,
        UserEvent,
    )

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
        year="2025",
        url="https://example.com/paper-1",
        relevance_score=0.91,
        relevance_summary="Relevant test paper.",
        score_breakdown_json='{"original_query_score": 0.9}',
        matched_query_variants_json='[{"query": "agentic literature search"}]',
    )
    db.add(result)

    variant = QueryVariantTrace(
        search_run_id=run.id,
        query_variant="agentic literature search",
        variant_type="llm_generated",
        priority=1.0,
        provider="semantic_scholar",
        raw_candidate_count=10,
        filtered_candidate_count=5,
        deduped_candidate_count=4,
        latency_ms=50,
        error="",
    )
    db.add(variant)

    llm_trace = LLMTrace(
        search_run_id=run.id,
        user_id=user.id,
        topic_id=topic.id,
        stage="query_planning_search",
        model="test-model",
        input_json='{"query": "agentic literature search"}',
        output_json='{"query_variants": ["agentic literature search"]}',
        prompt_tokens=10,
        completion_tokens=20,
        total_tokens=30,
        latency_ms=30,
        error="",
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
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db)
        topic = _create_topic(db, user)
        run = _create_search_run_with_traces(db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.get("/search-history")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert any(item["id"] == run.id for item in data)
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_search_history_detail_returns_results_and_traces(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        user = _create_user(db)
        topic = _create_topic(db, user)
        run = _create_search_run_with_traces(db, user, topic)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.get(f"/search-history/{run.id}")
        finally:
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
    from research_rag.api import app
    from research_rag.deps import get_current_user

    db = _session()
    try:
        owner = _create_user(db, "owner@example.com")
        other = _create_user(db, "other@example.com")
        topic = _create_topic(db, owner)
        run = _create_search_run_with_traces(db, owner, topic)

        app.dependency_overrides[get_current_user] = lambda: other
        try:
            response = client.get(f"/search-history/{run.id}")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code in (403, 404)
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_delete_search_history_removes_children(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import (
        LLMTrace,
        QueryVariantTrace,
        SearchResultLog,
        SearchRun,
        UserEvent,
    )

    db = _session()
    try:
        user = _create_user(db)
        topic = _create_topic(db, user)
        run = _create_search_run_with_traces(db, user, topic)
        run_id = run.id

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.delete(f"/search-history/{run_id}")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200

        db.expire_all()
        assert db.query(SearchRun).filter(SearchRun.id == run_id).count() == 0
        assert db.query(SearchResultLog).filter(SearchResultLog.search_run_id == run_id).count() == 0
        assert db.query(QueryVariantTrace).filter(QueryVariantTrace.search_run_id == run_id).count() == 0
        assert db.query(LLMTrace).filter(LLMTrace.search_run_id == run_id).count() == 0
        assert db.query(UserEvent).filter(UserEvent.search_run_id == run_id).count() == 0
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_search_returns_search_run_id(client, monkeypatch):
    from research_rag.api import app
    from research_rag.deps import get_current_user

    fake_paper = {
        "provider": "test",
        "provider_id": "p1",
        "title": "Fake",
        "abstract": "",
        "year": "2024",
        "authors": "",
        "url": "",
        "venue": "",
        "relevance_score": 50.0,
        "citation_bibtex": "",
        "matched_chunk": "",
        "matched_chunk_count": 0,
        "score_breakdown": {},
        "matched_query_variants": [],
    }

    monkeypatch.setattr(
        "research_rag.api.live_rag_search",
        lambda **kwargs: [fake_paper],
    )

    db = _session()
    try:
        user = _create_user(db, "searcher@example.com")
        topic = _create_topic(db, user)

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            response = client.post(
                "/search",
                json={
                    "topic_id": topic.id,
                    "query": "machine learning",
                    "top_k": 5,
                    "search_mode": "simple_live",
                    "use_personalization": False,
                    "use_query_planning": False,
                    "excluded_keywords": [],
                    "ai_extracted_keywords": [],
                    "paper_context_id": None,
                    "relation_types": [],
                    "clarifying_answers": {},
                    "max_query_variants": 8,
                    "max_candidates_per_query": 20,
                    "query_plan_override": None,
                },
            )
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data.get("search_run_id") is not None
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_delete_topic_removes_search_runs(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import SearchRun

    db = _session()
    try:
        user = _create_user(db, "topicdel@example.com")
        topic = _create_topic(db, user)
        run = _create_search_run_with_traces(db, user, topic)
        topic_id = topic.id
        run_id = run.id

        app.dependency_overrides[get_current_user] = lambda: user
        try:
            resp = client.delete(f"/topics/{topic_id}")
        finally:
            app.dependency_overrides.clear()

        assert resp.status_code == 200
        db.expire_all()
        assert db.query(SearchRun).filter(SearchRun.id == run_id).count() == 0
    finally:
        app.dependency_overrides.clear()
        db.close()


def test_admin_cleanup_removes_search_runs_and_trace_tables(client):
    from research_rag.api import app
    from research_rag.deps import get_current_user
    from research_rag.models import (
        LLMTrace,
        PaperContext,
        QueryPlanLog,
        QueryVariantTrace,
        ResearchTopic,
        SearchResultLog,
        SearchRun,
        User,
        UserEvent,
    )

    db = _session()
    try:
        admin = User(
            email="admincleanup@example.com",
            full_name="Admin",
            password_hash="h",
            is_admin=True,
            is_active=True,
        )
        db.add(admin)
        db.flush()

        other = User(
            email="othercleanup@example.com",
            full_name="Other",
            password_hash="h",
            is_admin=False,
            is_active=True,
        )
        db.add(other)
        db.flush()

        topic = ResearchTopic(
            user_id=other.id,
            title="Topic to delete",
            description="Cleanup removes this topic.",
        )
        db.add(topic)
        db.flush()

        qp = QueryPlanLog(
            user_id=other.id,
            topic_id=topic.id,
            plan_json="{}",
            original_query="agentic search",
            search_mode="llm_text",
        )
        db.add(qp)
        db.flush()

        pc = PaperContext(
            user_id=other.id,
            topic_id=topic.id,
            filename="paper.pdf",
            extracted_text="extracted",
            paper_profile_json="{}",
        )
        db.add(pc)
        db.flush()

        run = SearchRun(
            user_id=other.id,
            topic_id=topic.id,
            query="agentic search",
            search_mode="llm_text",
            request_json="{}",
            query_plan_log_id=qp.id,
            paper_context_id=pc.id,
            status="completed",
            result_count=1,
            latency_ms=1,
            started_at=datetime.now(timezone.utc),
            finished_at=datetime.now(timezone.utc),
        )
        db.add(run)
        db.flush()

        db.add(
            SearchResultLog(
                search_run_id=run.id,
                rank=1,
                provider="semantic_scholar",
                provider_id="paper-1",
                title="Result Paper",
                abstract="",
                year="2025",
                relevance_score=0.9,
                score_breakdown_json="{}",
                matched_query_variants_json="[]",
            )
        )
        db.add(
            QueryVariantTrace(
                search_run_id=run.id,
                query_variant="agentic search",
                variant_type="expanded",
                priority=1.0,
                provider="semantic_scholar",
                raw_candidate_count=10,
                filtered_candidate_count=5,
                deduped_candidate_count=5,
                latency_ms=123,
                error="",
            )
        )
        db.add(
            LLMTrace(
                search_run_id=run.id,
                user_id=other.id,
                topic_id=topic.id,
                stage="query_planning_search",
                model="test-model",
                input_json="{}",
                output_json="{}",
                latency_ms=50,
            )
        )
        db.add(
            UserEvent(
                user_id=other.id,
                topic_id=topic.id,
                search_run_id=run.id,
                event_type="search",
                weight=1.0,
                query="agentic search",
            )
        )
        run_id = run.id
        other_id = other.id
        db.commit()

        app.dependency_overrides[get_current_user] = lambda: admin
        try:
            response = client.post("/admin/cleanup")
        finally:
            app.dependency_overrides.clear()

        assert response.status_code == 200
        assert response.json()["status"] == "cleaned"

        db.expire_all()
        assert db.query(SearchResultLog).filter(SearchResultLog.search_run_id == run_id).count() == 0
        assert db.query(QueryVariantTrace).filter(QueryVariantTrace.search_run_id == run_id).count() == 0
        assert db.query(LLMTrace).filter(LLMTrace.search_run_id == run_id).count() == 0
        assert db.query(UserEvent).filter(UserEvent.user_id == other_id).count() == 0
        assert db.query(SearchRun).filter(SearchRun.user_id == other_id).count() == 0
        assert db.query(QueryPlanLog).filter(QueryPlanLog.user_id == other_id).count() == 0
        assert db.query(PaperContext).filter(PaperContext.user_id == other_id).count() == 0
        assert db.query(ResearchTopic).filter(ResearchTopic.user_id == other_id).count() == 0
        assert db.query(User).filter(User.id == other_id).count() == 0
        assert db.query(User).filter(User.id == admin.id).count() == 1
    finally:
        app.dependency_overrides.clear()
        db.close()
