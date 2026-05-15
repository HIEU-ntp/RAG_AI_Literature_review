from research_rag.schemas import PaperProfile
from research_rag.services import query_planning as qp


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

    def fake_llm_build_query_plan(**kwargs):
        assert kwargs.get("include_original_variant") is False
        q1 = "variant one about retrieval"
        q2 = "variant two about planning"
        return {
            "plan_id": "stub",
            "research_intent": {
                "primary_goal": "Retrieve related scholarly work",
                "problem_scope": "Academic search quality",
                "key_terms": ["retrieval", "LLM"],
                "facets": [],
            },
            "clarifying_questions": [],
            "query_variants": [
                {"query": q1, "type": "expanded", "priority": 0.95, "rationale": "", "avoid": []},
                {"query": q2, "type": "same_method", "priority": 0.85, "rationale": "", "avoid": []},
            ],
            "confidence": 0.8,
            "warnings": [],
        }

    monkeypatch.setattr(qp, "llm_build_query_plan", fake_llm_build_query_plan)

    plan = qp.build_query_plan(
        topic_title="AI paper search",
        topic_description="Find papers related to AI-assisted literature discovery.",
        original_query=None,
        search_mode="paper_aware",
        paper_profile=profile,
        include_original_variant=False,
    )

    assert plan.query_variants
    assert all(str(v.type).lower() != "original" for v in plan.query_variants)


def test_pdf_only_llm_returns_original_coerced_via_api_helper():
    from research_rag.api import _coerce_pdf_only_original_types
    from research_rag.schemas import QueryPlan, QueryVariant, ResearchIntent

    plan = QueryPlan(
        plan_id="z",
        research_intent=ResearchIntent(primary_goal="long enough goal string", problem_scope="", key_terms=[], facets=[]),
        query_variants=[
            QueryVariant(query="only variant", type="original", priority=1.0, rationale="", avoid=[]),
        ],
    )
    out = _coerce_pdf_only_original_types(plan, include_original_variant=False)
    assert all(v.type == "paper_profile" for v in out.query_variants)
