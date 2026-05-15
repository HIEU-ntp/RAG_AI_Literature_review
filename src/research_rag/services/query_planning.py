"""Query Planning Service - LLM-guided query plan generation and validation."""
import json
import uuid
from typing import Any, Optional

from ..clients.openai_client import build_query_plan as llm_build_query_plan, extract_paper_profile as llm_extract_paper_profile
from ..schemas import QueryPlan, ResearchIntent, QueryFacet, ClarifyingQuestion, QueryVariant, PaperProfile


def build_fallback_query_plan(
    *,
    original_query: str | None,
    topic_description: str = "",
    paper_profile: PaperProfile | None = None,
    include_original_variant: bool = True,
) -> QueryPlan:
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
    rationale = (
        "Fallback query generated from original query."
        if variant_type == "original"
        else "Fallback query generated from uploaded paper profile."
    )
    original_variant = QueryVariant(
        query=oq,
        type=variant_type,
        priority=1.0 if variant_type == "original" else 0.9,
        rationale=rationale,
        avoid=[],
    )
    pi_goal = (
        "Fallback search using original query"
        if variant_type == "original"
        else "Fallback search using uploaded paper profile"
    )
    return QueryPlan(
        plan_id=str(uuid.uuid4()),
        research_intent=ResearchIntent(
            primary_goal=pi_goal,
            problem_scope=topic_description or "Unknown",
            key_terms=[],
            facets=[],
        ),
        clarifying_questions=[],
        query_variants=[original_variant],
        confidence=0.0,
        warnings=["LLM query planning failed; using fallback plan."],
    )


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
    paper_profile_json = ""
    if paper_profile is not None:
        paper_profile_json = json.dumps(paper_profile.model_dump(), ensure_ascii=False)

    llm_original_text = ((original_query or "").strip() if include_original_variant else "")

    plan_dict = llm_build_query_plan(
        topic_title=topic_title,
        topic_description=topic_description,
        original_query=llm_original_text,
        clarifying_answers=clarifying_answers or {},
        relation_types=relation_types or [],
        max_query_variants=max_query_variants,
        search_mode=search_mode,
        paper_profile_json=paper_profile_json,
        include_original_variant=include_original_variant,
    )

    plan_dict = sanitize_query_plan(
        plan_dict,
        original_query=llm_original_text,
        max_query_variants=max_query_variants,
        include_original_variant=include_original_variant,
    )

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

    try:
        research_intent_data = plan_dict.get("research_intent", {})
        research_intent = ResearchIntent(
            primary_goal=research_intent_data.get("primary_goal", intent_fallback)[:2000],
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

        query_variants = query_variants[:max_query_variants]

        return QueryPlan(
            plan_id=str(plan_dict.get("plan_id") or uuid.uuid4()),
            research_intent=research_intent,
            clarifying_questions=clarifying_qs,
            query_variants=query_variants,
            confidence=min(1.0, max(0.0, float(plan_dict.get("confidence", 0.8) or 0.8))),
            warnings=list(plan_dict.get("warnings", [])) if isinstance(plan_dict.get("warnings"), list) else [],
        )
    except Exception:
        return build_fallback_query_plan(
            original_query=original_query,
            topic_description=topic_description,
            paper_profile=paper_profile,
            include_original_variant=include_original_variant,
        )


def sanitize_query_plan(
    plan: dict,
    *,
    original_query: str,
    max_query_variants: int = 8,
    include_original_variant: bool = True,
) -> dict:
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

    limit = max_query_variants if not include_original_variant else max(0, max_query_variants - 1)
    sanitized_variants = sanitized_variants[:limit]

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
