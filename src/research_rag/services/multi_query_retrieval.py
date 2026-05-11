"""Multi-Query Retrieval Service - Execute retrieval with multiple query variants."""
from typing import Optional
import json

from sqlalchemy.orm import Session

from ..services.live_retrieval import live_candidate_search, score_candidates_by_query
from ..schemas import QueryPlan, PaperProfile


def planned_multi_query_search(
    *,
    query_plan: QueryPlan,
    topic_description: str,
    top_k: int = 10,
    topic_id: int = 0,
    user_id: int = 0,
    use_personalization: bool = True,
    paper_profile: Optional[PaperProfile] = None,
) -> list[dict]:
    """
    Execute retrieval with multiple query variants from the plan.
    
    Algorithm:
    1. Build query list from plan variants
    2. For each variant, search Semantic Scholar and arXiv
    3. Merge and deduplicate candidates
    4. Apply mode-specific scoring
    5. Return top_k results
    
    Args:
        query_plan: QueryPlan object with variants
        topic_description: Topic description for context
        top_k: Number of top results to return
        topic_id: Topic ID for tracking
        user_id: User ID for tracking
        use_personalization: Whether to apply personalization scoring
        paper_profile: Optional paper profile for paper-aware mode
    
    Returns:
        List of scored paper results
    """
    # Build candidate pool from all query variants
    all_candidates = {}  # Key: (provider, provider_id), Value: candidate dict
    
    # Always include the first variant with highest priority
    ordered_variants = sorted(query_plan.query_variants, key=lambda v: v.priority, reverse=True)
    
    for variant in ordered_variants:
        try:
            # Search with this variant
            candidates = live_candidate_search(
                query=variant.query,
                topic_description=topic_description,
                source_limit=20,
            )
            
            # Add to pool, tracking which variants matched
            for candidate in candidates:
                key = (candidate.get("provider"), candidate.get("provider_id"))
                if key not in all_candidates:
                    all_candidates[key] = candidate
                    all_candidates[key]["matched_query_variants"] = []
                
                # Track which variant matched this candidate
                all_candidates[key]["matched_query_variants"].append({
                    "query": variant.query,
                    "type": variant.type,
                    "priority": variant.priority
                })
        except Exception as e:
            print(f"Warning: Query variant '{variant.query}' failed: {e}")
            continue
    
    if not all_candidates:
        # Fallback: search with original query + topic
        candidates = live_candidate_search(
            query=query_plan.query_variants[0].query,
            topic_description=topic_description,
            source_limit=20,
        )
        return candidates[:top_k] if candidates else []
    
    # Convert to list and sort by relevance score
    candidates_list = list(all_candidates.values())
    candidates_list.sort(key=lambda c: c.get("relevance_score", 0.0), reverse=True)
    
    # Return top_k
    return candidates_list[:top_k]


def hybrid_planned_search(
    *,
    query_plan: QueryPlan,
    topic_description: str,
    top_k: int = 10,
    topic_id: int = 0,
    user_id: int = 0,
    use_personalization: bool = True,
    paper_profile: Optional[PaperProfile] = None,
) -> list[dict]:
    """
    Execute hybrid search combining live + indexed sources (if available).
    
    For now, this falls back to planned_multi_query_search since Qdrant
    integration may not be fully set up. Can be extended to include
    indexed retrieval when available.
    
    Args:
        Same as planned_multi_query_search
    
    Returns:
        List of scored paper results
    """
    # Fallback to planned multi-query search for now
    # TODO: Add Qdrant indexed search when fully integrated
    return planned_multi_query_search(
        query_plan=query_plan,
        topic_description=topic_description,
        top_k=top_k,
        topic_id=topic_id,
        user_id=user_id,
        use_personalization=use_personalization,
        paper_profile=paper_profile,
    )
