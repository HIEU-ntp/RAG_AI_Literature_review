"""Search Scoring Service - Mode-specific scoring formulas."""
from typing import Optional
import math


def compute_mode1_score(
    *,
    base_score: float = 0.0,
    embedding_score: float = 0.0,
    keyword_score: float = 0.0,
    ai_keyword_score: float = 0.0,
) -> float:
    """
    Mode 1 (simple_live) scoring formula - backward compatible with existing system.
    
    Formula:
        final_score = 0.40 × base + 0.15 × embedding + 0.10 × keyword + 0.35 × ai_keyword
    
    Args:
        base_score: Base chunk similarity score (0-1)
        embedding_score: Topic profile embedding similarity (0-1)
        keyword_score: Keyword overlap score (0-1)
        ai_keyword_score: AI extracted keyword score (0-1)
    
    Returns:
        Weighted final score (0-1)
    """
    weights = {
        "base": 0.40,
        "embedding": 0.15,
        "keyword": 0.10,
        "ai_keyword": 0.35,
    }
    
    final_score = (
        weights["base"] * base_score +
        weights["embedding"] * embedding_score +
        weights["keyword"] * keyword_score +
        weights["ai_keyword"] * ai_keyword_score
    )
    
    return min(1.0, max(0.0, final_score))


def compute_mode2_score(
    *,
    original_query_score: float = 0.0,
    expanded_query_score: float = 0.0,
    facet_coverage_score: float = 0.0,
    topic_profile_score: float = 0.0,
    keyword_score: float = 0.0,
    recency_score: float = 0.0,
) -> float:
    """
    Mode 2 (llm_text) scoring formula - expanded query planning.
    
    Formula:
        final_score = 0.25 × original + 0.30 × expanded + 0.15 × facet +
                      0.15 × topic + 0.10 × keyword + 0.05 × recency
    
    Args:
        original_query_score: Score from original query (0-1)
        expanded_query_score: Max weighted score from query variants (0-1)
        facet_coverage_score: Fraction of facets covered (0-1)
        topic_profile_score: Topic profile embedding similarity (0-1)
        keyword_score: Keyword overlap (0-1)
        recency_score: Soft boost for recent papers (0-1)
    
    Returns:
        Weighted final score (0-1)
    """
    weights = {
        "original": 0.25,
        "expanded": 0.30,
        "facet": 0.15,
        "topic": 0.15,
        "keyword": 0.10,
        "recency": 0.05,
    }
    
    final_score = (
        weights["original"] * original_query_score +
        weights["expanded"] * expanded_query_score +
        weights["facet"] * facet_coverage_score +
        weights["topic"] * topic_profile_score +
        weights["keyword"] * keyword_score +
        weights["recency"] * recency_score
    )
    
    return min(1.0, max(0.0, final_score))


def compute_mode3_score(
    *,
    original_query_score: float = 0.0,
    expanded_query_score: float = 0.0,
    paper_profile_score: float = 0.0,
    relation_score: float = 0.0,
    topic_profile_score: float = 0.0,
    keyword_score: float = 0.0,
    recency_score: float = 0.0,
) -> float:
    """
    Mode 3 (paper_aware) scoring formula - finding related work.
    
    Formula:
        final_score = 0.20 × original + 0.20 × expanded + 0.25 × paper +
                      0.15 × relation + 0.10 × topic + 0.05 × keyword + 0.05 × recency
    
    Args:
        original_query_score: Score from original query (0-1)
        expanded_query_score: Score from query variants (0-1)
        paper_profile_score: Similarity to current paper profile (0-1)
        relation_score: Match to requested relations (0-1)
        topic_profile_score: Topic profile similarity (0-1)
        keyword_score: Keyword overlap (0-1)
        recency_score: Soft boost for recent papers (0-1)
    
    Returns:
        Weighted final score (0-1)
    """
    weights = {
        "original": 0.20,
        "expanded": 0.20,
        "paper": 0.25,
        "relation": 0.15,
        "topic": 0.10,
        "keyword": 0.05,
        "recency": 0.05,
    }
    
    final_score = (
        weights["original"] * original_query_score +
        weights["expanded"] * expanded_query_score +
        weights["paper"] * paper_profile_score +
        weights["relation"] * relation_score +
        weights["topic"] * topic_profile_score +
        weights["keyword"] * keyword_score +
        weights["recency"] * recency_score
    )
    
    return min(1.0, max(0.0, final_score))


def compute_recency_score(year: str | int | None) -> float:
    """
    Compute soft recency boost for recent papers.
    
    Newer papers get slightly higher scores, but the effect is minimal (max 5% boost).
    Papers from last 5 years get a boost, older papers get penalty.
    
    Args:
        year: Publication year as string or int
    
    Returns:
        Recency score (0-1), with 0.5 as neutral
    """
    if not year:
        return 0.5  # Neutral if unknown
    
    try:
        year_int = int(year)
    except (ValueError, TypeError):
        return 0.5
    
    # Current year (or assume 2024 if not available)
    current_year = 2026
    
    years_old = current_year - year_int
    
    if years_old < 0:
        return 0.5  # Future year, neutral
    elif years_old <= 2:
        return 0.9  # Very recent, boost
    elif years_old <= 5:
        return 0.7  # Recent, modest boost
    elif years_old <= 10:
        return 0.5  # Normal, neutral
    else:
        # Old papers, slight penalty but not too much
        decay = math.exp(-0.05 * (years_old - 10))
        return max(0.1, 0.5 * decay)


def normalize_scores(scores: list[float]) -> list[float]:
    """
    Normalize a list of scores to 0-1 range using min-max normalization.
    
    Args:
        scores: List of raw scores
    
    Returns:
        List of normalized scores (0-1)
    """
    if not scores:
        return []
    
    min_score = min(scores)
    max_score = max(scores)
    
    if min_score == max_score:
        # All scores are the same
        return [0.5] * len(scores)
    
    range_score = max_score - min_score
    return [(s - min_score) / range_score for s in scores]
