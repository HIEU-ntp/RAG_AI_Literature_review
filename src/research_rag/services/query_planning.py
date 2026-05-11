"""Query Planning Service - LLM-guided query plan generation and validation."""
import json
import uuid
from typing import Any

from ..clients.openai_client import build_query_plan as llm_build_query_plan, extract_paper_profile as llm_extract_paper_profile
from ..schemas import QueryPlan, ResearchIntent, QueryFacet, ClarifyingQuestion, QueryVariant, PaperProfile


def build_query_plan(
    *,
    topic_title: str,
    topic_description: str,
    original_query: str,
    clarifying_answers: dict[str, str] | None = None,
    relation_types: list[str] | None = None,
    max_query_variants: int = 8,
) -> QueryPlan:
    """
    Generate a structured query plan from user's research description.
    
    Args:
        topic_title: Title of the research topic
        topic_description: Description of the research topic
        original_query: Original user's search query
        clarifying_answers: User's answers to clarifying questions
        relation_types: Requested relation types for paper-aware mode
        max_query_variants: Maximum number of query variants to generate
    
    Returns:
        QueryPlan: Structured plan with research intent and query variants
    """
    # Call LLM to generate plan
    plan_dict = llm_build_query_plan(
        topic_title=topic_title,
        topic_description=topic_description,
        original_query=original_query,
        clarifying_answers=clarifying_answers or {},
        relation_types=relation_types or [],
        max_query_variants=max_query_variants,
    )
    
    # Sanitize and validate plan
    plan_dict = sanitize_query_plan(plan_dict, max_query_variants=max_query_variants)
    
    # Ensure original query is always included
    original_variant = QueryVariant(
        query=original_query,
        type="original",
        priority=1.0,
        rationale="Original user query",
        avoid=[]
    )
    
    # Convert to QueryPlan object
    try:
        research_intent_data = plan_dict.get("research_intent", {})
        research_intent = ResearchIntent(
            primary_goal=research_intent_data.get("primary_goal", original_query),
            problem_scope=research_intent_data.get("problem_scope", topic_description),
            key_terms=research_intent_data.get("key_terms", []),
            facets=[
                QueryFacet(
                    name=f.get("name", ""),
                    importance=f.get("importance", 0.5),
                    keywords=f.get("keywords", [])
                )
                for f in research_intent_data.get("facets", [])
            ]
        )
        
        # Build clarifying questions
        clarifying_qs = [
            ClarifyingQuestion(
                id=q.get("id", str(uuid.uuid4())),
                question=q.get("question", ""),
                required=q.get("required", False)
            )
            for q in plan_dict.get("clarifying_questions", [])
        ]
        
        # Build query variants, always include original
        query_variants = []
        seen_queries = {original_query.lower()}
        
        for v in plan_dict.get("query_variants", []):
            query_lower = v.get("query", "").lower().strip()
            if query_lower and query_lower not in seen_queries:
                seen_queries.add(query_lower)
                variant = QueryVariant(
                    query=v.get("query", ""),
                    type=v.get("type", "expanded"),
                    priority=min(1.0, max(0.0, v.get("priority", 0.5))),
                    rationale=v.get("rationale", ""),
                    avoid=v.get("avoid", [])
                )
                query_variants.append(variant)
        
        # Add original if not present
        if original_query.lower() not in seen_queries:
            query_variants.insert(0, original_variant)
        
        # Cap variants
        query_variants = query_variants[:max_query_variants]
        
        query_plan = QueryPlan(
            plan_id=plan_dict.get("plan_id", str(uuid.uuid4())),
            research_intent=research_intent,
            clarifying_questions=clarifying_qs,
            query_variants=query_variants,
            confidence=min(1.0, max(0.0, plan_dict.get("confidence", 0.8))),
            warnings=plan_dict.get("warnings", [])
        )
        
        return query_plan
    except Exception as e:
        # Fallback: create minimal plan
        return QueryPlan(
            plan_id=str(uuid.uuid4()),
            research_intent=ResearchIntent(
                primary_goal=original_query,
                problem_scope=topic_description,
                key_terms=original_query.split()[:5],
                facets=[]
            ),
            clarifying_questions=[],
            query_variants=[original_variant],
            confidence=0.3,
            warnings=[f"Query plan generation failed: {str(e)}"]
        )


def sanitize_query_plan(plan: dict, max_query_variants: int = 8) -> dict:
    """
    Validate and sanitize query plan to remove invalid/duplicate queries.
    
    Rules:
    1. Ensure JSON object parses
    2. Remove duplicate query variants after normalizing
    3. Drop queries with fewer than 2 meaningful tokens
    4. Drop queries longer than 18 words
    5. Drop queries containing fabricated citations
    6. Ensure priority and confidence between 0 and 1
    7. If no valid queries, use fallback
    8. Always include original query as protected variant
    """
    if not isinstance(plan, dict):
        plan = {}
    
    # Sanitize query variants
    variants = plan.get("query_variants", [])
    if not isinstance(variants, list):
        variants = []
    
    sanitized_variants = []
    seen_queries = set()
    
    for variant in variants:
        if not isinstance(variant, dict):
            continue
        
        query = variant.get("query", "").strip()
        if not query:
            continue
        
        # Normalize for deduplication
        query_lower = query.lower()
        if query_lower in seen_queries:
            continue
        
        # Check token count (2-18 words)
        tokens = query.split()
        if len(tokens) < 2 or len(tokens) > 18:
            continue
        
        # Check for fabricated citations (basic heuristic)
        if any(f"{year}" in query for year in range(2000, 2026)) and any(name in query for name in ["et al", "Smith", "Johnson"]):
            continue
        
        # Ensure priority is valid
        priority = variant.get("priority", 0.5)
        try:
            priority = float(priority)
            priority = min(1.0, max(0.0, priority))
        except (ValueError, TypeError):
            priority = 0.5
        
        seen_queries.add(query_lower)
        sanitized_variants.append({
            "query": query,
            "type": variant.get("type", "expanded"),
            "priority": priority,
            "rationale": variant.get("rationale", ""),
            "avoid": variant.get("avoid", []) if isinstance(variant.get("avoid"), list) else []
        })
    
    # Ensure confidence is valid
    confidence = plan.get("confidence", 0.8)
    try:
        confidence = float(confidence)
        confidence = min(1.0, max(0.0, confidence))
    except (ValueError, TypeError):
        confidence = 0.8
    
    # Cap variants
    sanitized_variants = sanitized_variants[:max_query_variants]
    
    # If no variants, provide fallback
    if not sanitized_variants:
        sanitized_variants = [
            {
                "query": plan.get("original_query", "research"),
                "type": "fallback",
                "priority": 1.0,
                "rationale": "Fallback query due to validation failure",
                "avoid": []
            }
        ]
    
    plan["query_variants"] = sanitized_variants
    plan["confidence"] = confidence
    plan["warnings"] = plan.get("warnings", [])
    
    # Ensure research_intent exists
    if "research_intent" not in plan or not isinstance(plan["research_intent"], dict):
        plan["research_intent"] = {
            "primary_goal": "",
            "problem_scope": "",
            "key_terms": [],
            "facets": []
        }
    
    return plan


def flatten_query_variants(plan: QueryPlan) -> list[dict]:
    """
    Extract prioritized query variants from plan for retrieval.
    
    Returns:
        List of query variant dicts sorted by priority (highest first)
    """
    variants = [
        {
            "query": v.query,
            "type": v.type,
            "priority": v.priority,
            "rationale": v.rationale,
            "avoid": v.avoid
        }
        for v in plan.query_variants
    ]
    
    # Sort by priority (highest first)
    variants.sort(key=lambda v: v["priority"], reverse=True)
    
    return variants


def extract_paper_profile(
    *,
    topic_title: str,
    topic_description: str,
    filename: str,
    pdf_text: str,
) -> PaperProfile:
    """
    Extract structured paper profile from uploaded PDF.
    
    Args:
        topic_title: Title of the research topic
        topic_description: Description of the research topic
        filename: Name of the uploaded PDF file
        pdf_text: Extracted text from PDF
    
    Returns:
        PaperProfile: Structured profile of the paper
    """
    profile_dict = llm_extract_paper_profile(
        topic_title=topic_title,
        topic_description=topic_description,
        filename=filename,
        pdf_text=pdf_text,
    )
    
    try:
        return PaperProfile(
            title=profile_dict.get("title", filename),
            abstract=profile_dict.get("abstract", ""),
            problem=profile_dict.get("problem", ""),
            task=profile_dict.get("task", ""),
            methods=profile_dict.get("methods", []) if isinstance(profile_dict.get("methods"), list) else [],
            datasets=profile_dict.get("datasets", []) if isinstance(profile_dict.get("datasets"), list) else [],
            baselines=profile_dict.get("baselines", []) if isinstance(profile_dict.get("baselines"), list) else [],
            limitations=profile_dict.get("limitations", []) if isinstance(profile_dict.get("limitations"), list) else [],
            key_terms=profile_dict.get("key_terms", []) if isinstance(profile_dict.get("key_terms"), list) else [],
            search_intent_suggestions=profile_dict.get("search_intent_suggestions", []) if isinstance(profile_dict.get("search_intent_suggestions"), list) else [],
        )
    except Exception as e:
        return PaperProfile(
            title=filename,
            abstract="",
            problem="",
            task="",
            methods=[],
            datasets=[],
            baselines=[],
            limitations=[],
            key_terms=[],
            search_intent_suggestions=[],
        )
