"""Query Planning Service - LLM-guided query plan generation and validation."""
import json
import uuid
from typing import Any, Optional

from ..clients.openai_client import build_query_plan as llm_build_query_plan, extract_paper_profile as llm_extract_paper_profile
from ..schemas import QueryPlan, ResearchIntent, QueryFacet, ClarifyingQuestion, QueryVariant, PaperProfile


def build_fallback_query_plan(*, original_query: str, topic_description: str = "") -> QueryPlan:
    oq = (original_query or "").strip() or "research"
    original_variant = QueryVariant(
        query=oq,
        type="original",
        priority=1.0,
        rationale="Fallback because LLM query planning failed.",
        avoid=[],
    )
    return QueryPlan(
        plan_id=str(uuid.uuid4()),
        research_intent=ResearchIntent(
            primary_goal="Fallback search using original query",
            problem_scope=topic_description or "Unknown",
            key_terms=[],
            facets=[],
        ),
        clarifying_questions=[],
        query_variants=[original_variant],
        confidence=0.0,
        warnings=["LLM query planning failed; fallback to original query."],
    )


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
    paper_profile_json = ""
    if paper_profile is not None:
        paper_profile_json = json.dumps(paper_profile.model_dump(), ensure_ascii=False)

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

    plan_dict = sanitize_query_plan(plan_dict, original_query=original_query, max_query_variants=max_query_variants)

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

    try:
        research_intent_data = plan_dict.get("research_intent", {})
        research_intent = ResearchIntent(
            primary_goal=research_intent_data.get("primary_goal", original_query_clean)[:2000],
            problem_scope=research_intent_data.get("problem_scope", topic_description)[:4000],
            key_terms=research_intent_data.get("key_terms", []) if isinstance(research_intent_data.get("key_terms"), list) else [],
            facets=[
                QueryFacet(
                    name=f.get("name", ""),
                    importance=float(f.get("importance", 0.5) or 0.5),
                    keywords=f.get("keywords", []) if isinstance(f.get("keywords"), list) else [],
                )
                for f in research_intent_data.get("facets", [])
                if isinstance(f, dict) and f.get("name")
            ],
        )

        clarifying_qs = []
        for q in plan_dict.get("clarifying_questions", []):
            if not isinstance(q, dict):
                continue
            qid = q.get("id") or str(uuid.uuid4())
            qtext = (q.get("question") or "").strip()
            if len(qtext) < 3:
                continue
            opts = q.get("options", [])
            if not isinstance(opts, list):
                opts = []
            eat = q.get("expected_answer_type", "free_text")
            if eat not in ("single_choice", "multi_choice", "free_text"):
                eat = "free_text"
            clarifying_qs.append(
                ClarifyingQuestion(
                    id=str(qid),
                    question=qtext,
                    reason=(q.get("reason") or "")[:500],
                    options=[str(x) for x in opts][:20],
                    required=bool(q.get("required", False)),
                    expected_answer_type=eat,
                )
            )

        query_variants: list[QueryVariant] = [original_variant]
        seen_queries = {original_query_clean.lower()}

        for v in plan_dict.get("query_variants", []):
            if not isinstance(v, dict):
                continue
            query_text = (v.get("query") or "").strip()
            if not query_text:
                continue
            qkey = query_text.lower()
            if qkey in seen_queries:
                continue
            seen_queries.add(qkey)
            query_variants.append(
                QueryVariant(
                    query=query_text,
                    type=v.get("type", "expanded"),
                    priority=min(1.0, max(0.0, float(v.get("priority", 0.7) or 0.7))),
                    rationale=(v.get("rationale") or v.get("reason") or "")[:500],
                    avoid=v.get("avoid", []) if isinstance(v.get("avoid"), list) else [],
                )
            )

        query_variants = query_variants[:max_query_variants]

        return QueryPlan(
            plan_id=str(plan_dict.get("plan_id") or uuid.uuid4()),
            research_intent=research_intent,
            clarifying_questions=clarifying_qs,
            query_variants=query_variants,
            confidence=min(1.0, max(0.0, float(plan_dict.get("confidence", 0.8) or 0.8))),
            warnings=list(plan_dict.get("warnings", [])) if isinstance(plan_dict.get("warnings"), list) else [],
        )
    except Exception as e:
        return build_fallback_query_plan(original_query=original_query_clean, topic_description=topic_description)


def sanitize_query_plan(plan: dict, *, original_query: str, max_query_variants: int = 8) -> dict:
    if not isinstance(plan, dict):
        plan = {}

    variants = plan.get("query_variants", [])
    if not isinstance(variants, list):
        variants = []

    sanitized_variants = []
    seen_queries: set[str] = set()

    for variant in variants:
        if not isinstance(variant, dict):
            continue

        query = (variant.get("query") or "").strip()
        if not query:
            continue

        query_lower = query.lower()
        if query_lower in seen_queries:
            continue

        tokens = query.split()
        if len(tokens) < 1 or len(tokens) > 18:
            continue

        priority = variant.get("priority", 0.5)
        try:
            priority = float(priority)
            priority = min(1.0, max(0.0, priority))
        except (ValueError, TypeError):
            priority = 0.5

        seen_queries.add(query_lower)
        sanitized_variants.append(
            {
                "query": query,
                "type": variant.get("type", "expanded"),
                "priority": priority,
                "rationale": variant.get("rationale", variant.get("reason", "")),
                "avoid": variant.get("avoid", []) if isinstance(variant.get("avoid"), list) else [],
            }
        )

    sanitized_variants = sanitized_variants[: max(0, max_query_variants - 1)]

    confidence = plan.get("confidence", 0.8)
    try:
        confidence = float(confidence)
        confidence = min(1.0, max(0.0, confidence))
    except (ValueError, TypeError):
        confidence = 0.8

    warnings = plan.get("warnings", [])
    if not isinstance(warnings, list):
        warnings = []
    oq = (original_query or "").strip().lower()
    if oq:
        for v in sanitized_variants:
            vt = (v.get("query") or "").strip().lower()
            if vt and oq not in vt and all(tok not in vt for tok in oq.split() if len(tok) > 3):
                pass

    plan["query_variants"] = sanitized_variants
    plan["confidence"] = confidence
    plan["warnings"] = warnings

    if "research_intent" not in plan or not isinstance(plan["research_intent"], dict):
        plan["research_intent"] = {
            "primary_goal": "",
            "problem_scope": "",
            "key_terms": [],
            "facets": [],
        }

    return plan


def flatten_query_variants(plan: QueryPlan) -> list[dict]:
    variants = [
        {
            "query": v.query,
            "type": v.type,
            "priority": v.priority,
            "rationale": v.rationale,
            "avoid": v.avoid,
        }
        for v in plan.query_variants
    ]
    variants.sort(key=lambda v: v["priority"], reverse=True)
    return variants


def extract_paper_profile(
    *,
    topic_title: str,
    topic_description: str,
    filename: str,
    pdf_text: str,
) -> PaperProfile:
    profile_dict = llm_extract_paper_profile(
        topic_title=topic_title,
        topic_description=topic_description,
        filename=filename,
        pdf_text=pdf_text,
    )

    def _list(key: str) -> list[str]:
        v = profile_dict.get(key)
        if isinstance(v, list):
            return [str(x) for x in v if str(x).strip()]
        return []

    try:
        return PaperProfile(
            title=profile_dict.get("title", filename) or filename,
            abstract=profile_dict.get("abstract", "") or "",
            abstract_summary=profile_dict.get("abstract_summary", "") or "",
            problem=profile_dict.get("problem", "") or "",
            task=profile_dict.get("task", "") or "",
            domain=profile_dict.get("domain", "") or "",
            methods=_list("methods"),
            datasets=_list("datasets"),
            metrics=_list("metrics"),
            baselines=_list("baselines"),
            limitations=_list("limitations"),
            key_terms=_list("key_terms"),
            contributions=_list("contributions"),
            future_work=_list("future_work"),
            related_work_seeds=_list("related_work_seeds"),
            search_intent_suggestions=_list("search_intent_suggestions"),
            confidence=float(profile_dict.get("confidence") or 0.0),
        )
    except Exception:
        return PaperProfile(title=filename or "paper")
