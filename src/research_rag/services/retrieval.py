"""
Production-ready retrieval service: READ-ONLY semantic search.
Does NOT fetch papers, upsert to Qdrant, or generate summaries.
All ingestion happens offline via jobs/ingestion.py.
"""

from __future__ import annotations

from collections import defaultdict
import logging

from ..clients.openai_client import embed_text
from ..clients.qdrant_client import search_similar
from .cache import cache_query_embedding, get_cached_query_embedding, cache_search_results, get_cached_search_results
from .personalization import personalize_ranked_results

logger = logging.getLogger(__name__)


def rag_search(
    query: str,
    topic_description: str = "",
    top_k: int = 10,
    user_profile: dict | None = None,
    user_id: int | None = None,
    topic_id: int | None = None,
) -> list[dict]:
    """
    Production-ready search: embed query, search Qdrant, optionally rerank.
    
    Flow:
    1. Check cache for search results (personalized by user_id + topic_id + query)
    2. If cache miss: check cache for query embedding
    3. If embedding cache miss: embed query and cache
    4. Search Qdrant with embedding
    5. Optionally personalize results
    6. Cache results
    7. Return results (NO summaries, NO fetching)
    
    Args:
        query: Search query string
        topic_description: Topic description (for context, not used in this version)
        top_k: Number of results to return
        user_profile: User profile dict for personalization
        user_id: User ID for result caching
        topic_id: Topic ID for per-topic result caching and personalization
    
    Returns:
        List of result dicts with relevance_score, no summaries
    """
    
    # Check for cached search results (personalized by user and topic)
    cached = get_cached_search_results(query, user_id, topic_id)
    if cached is not None:
        logger.debug(f"Cache hit for search: {query[:50]}...")
        return cached[:top_k]
    
    ranked: list[dict] = []
    
    try:
        # Try to get cached embedding
        qvec = get_cached_query_embedding(query)
        if qvec is None:
            logger.debug(f"Embedding query: {query[:50]}...")
            qvec = embed_text(query)
            cache_query_embedding(query, qvec)
        else:
            logger.debug(f"Using cached embedding for: {query[:50]}...")
        
        # Search Qdrant
        logger.debug(f"Searching Qdrant for: {query[:50]}...")
        hits = search_similar(qvec, limit=top_k * 2)  # Fetch extra for personalization
        
        for hit in hits:
            payload = hit["payload"] or {}
            payload = dict(payload)
            payload["relevance_score"] = float(hit["score"])
            # Remove internal fields
            payload.pop("vector", None)
            ranked.append(payload)
            
    except Exception as e:
        import traceback
        logger.error(f"Semantic search failed: {e}")
        logger.error(traceback.format_exc())
        return []
    
    # Apply personalization if user profile exists
    if user_profile and ranked:
        logger.debug(f"Applying personalization for user_id={user_id}")
        ranked = personalize_ranked_results(ranked, user_profile)
    
    # Trim to requested size
    results = ranked[:top_k]
    
    # Cache results for future requests
    if results:
        cache_search_results(query, user_id, topic_id, results, ttl_seconds=900)  # 15 min TTL
    
    logger.info(f"Search '{query[:50]}...' returned {len(results)} results")
    for i, r in enumerate(results[:3]):  # Log top 3
        logger.info(f"  #{i+1}: {r.get('title', '')[:50]}... (score: {r.get('relevance_score', 0):.4f})")
    return results
