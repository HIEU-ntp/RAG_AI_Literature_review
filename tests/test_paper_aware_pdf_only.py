import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from research_rag.schemas import QueryPlanRequest, SearchRequest
from research_rag.api import _query_plan_from_payload_or_llm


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


def test_search_request_rejects_paper_aware_without_context():
    with pytest.raises(ValidationError):
        SearchRequest(
            topic_id=1,
            query=None,
            search_mode="paper_aware",
            paper_context_id=None,
        )


@pytest.mark.parametrize("mode", ["llm_text", "simple_live", "hybrid"])
def test_non_paper_aware_modes_require_query(mode):
    with pytest.raises(ValidationError):
        SearchRequest(
            topic_id=1,
            query="",
            search_mode=mode,
        )


def test_query_plan_request_allows_pdf_only_paper_aware():
    payload = QueryPlanRequest(
        topic_id=1,
        original_query=None,
        search_mode="paper_aware",
        paper_context_id=10,
    )
    assert payload.original_query is None
    assert payload.search_mode == "paper_aware"


@pytest.mark.parametrize("mode", ["llm_text", "simple_live", "hybrid"])
def test_query_plan_request_non_paper_aware_requires_query(mode):
    with pytest.raises(ValidationError):
        QueryPlanRequest(
            topic_id=1,
            original_query="",
            search_mode=mode,
        )


def test_pdf_only_rejects_query_plan_override_with_original_variant():
    topic = type("T", (), {"title": "T", "description": "d"})()

    override = {
        "plan_id": "p1",
        "research_intent": {
            "primary_goal": "primary research goal text",
            "problem_scope": "",
            "key_terms": [],
            "facets": [],
        },
        "clarifying_questions": [],
        "query_variants": [
            {"query": "seed query text", "type": "original", "priority": 1.0, "rationale": "", "avoid": []},
        ],
        "confidence": 0.8,
        "warnings": [],
    }

    payload = SearchRequest(
        topic_id=1,
        query=None,
        search_mode="paper_aware",
        paper_context_id=5,
        query_plan_override=override,
    )

    with pytest.raises(HTTPException) as exc_info:
        _query_plan_from_payload_or_llm(
            payload=payload,
            topic=topic,
            search_mode="paper_aware",
            paper_profile=None,
            relation_types=[],
            response_warnings=[],
            effective_query="effective from profile",
            include_original_variant=False,
        )
    assert exc_info.value.status_code == 422


def test_query_plan_override_allowed_when_original_variant_expected():
    topic = type("T", (), {"title": "T", "description": "d"})()
    override = {
        "plan_id": "p1",
        "research_intent": {
            "primary_goal": "primary research goal text",
            "problem_scope": "",
            "key_terms": [],
            "facets": [],
        },
        "clarifying_questions": [],
        "query_variants": [
            {"query": "user query retained", "type": "original", "priority": 1.0, "rationale": "", "avoid": []},
        ],
        "confidence": 0.8,
        "warnings": [],
    }
    payload = SearchRequest(
        topic_id=1,
        query="focus",
        search_mode="paper_aware",
        paper_context_id=5,
        query_plan_override=override,
    )
    plan = _query_plan_from_payload_or_llm(
        payload=payload,
        topic=topic,
        search_mode="paper_aware",
        paper_profile=None,
        relation_types=[],
        response_warnings=[],
        effective_query="focus",
        include_original_variant=True,
    )
    assert any(str(v.type).lower() == "original" for v in plan.query_variants)
