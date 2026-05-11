"""Search Scoring Service - Mode-specific scoring formulas."""
from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..schemas import QueryPlan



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
    recency_score: float = 0.0,
) -> float:
    weights = {
        "original": 0.20,
        "expanded": 0.25,
        "paper": 0.25,
        "relation": 0.15,
        "topic": 0.10,
        "recency": 0.05,
    }

    final_score = (
        weights["original"] * original_query_score
        + weights["expanded"] * expanded_query_score
        + weights["paper"] * paper_profile_score
        + weights["relation"] * relation_score
        + weights["topic"] * topic_profile_score
        + weights["recency"] * recency_score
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


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def paper_dedupe_key(paper: dict) -> str:
    doi = (paper.get("doi") or "").strip()
    if doi:
        return f"doi:{doi.lower()}"
    arx = (paper.get("arxiv_id") or "").strip()
    if arx:
        return f"arxiv:{arx.lower()}"
    prov = (paper.get("provider") or "").strip()
    pid = (paper.get("provider_id") or "").strip()
    if prov and pid:
        return f"{prov}:{pid.lower()}"
    return f"title:{normalize_title(str(paper.get('title', '')))}"


def contains_excluded_terms(paper: dict, excluded_keywords: list[str] | None) -> bool:
    if not excluded_keywords:
        return False
    text = f"{paper.get('title', '')} {paper.get('abstract', '')}".lower()
    return any(term.strip().lower() in text for term in excluded_keywords if term and term.strip())


def keyword_overlap_score(text: str, terms: list[str]) -> float:
    if not terms:
        return 0.0
    t = (text or "").lower()
    hits = sum(1 for term in terms if term and str(term).strip().lower() in t)
    return min(1.0, hits / max(1, len(terms)))


def facet_coverage_from_matches(
    matched_variants: list[dict],
    facet_names: list[str],
) -> float:
    if not facet_names:
        return 0.5
    types = {str(m.get("type", "")).lower() for m in matched_variants}
    matched = sum(1 for fn in facet_names if fn.lower() in types)
    return min(1.0, matched / max(1, len(facet_names)))


def compute_relation_match_score(
    paper_text: str,
    paper_profile: "PaperProfile",
    relation_types: list[str] | None,
) -> float:
    if not relation_types:
        return 0.5
    scores: list[float] = []
    pt = (paper_text or "").lower()
    for rt in relation_types:
        r = str(rt).lower()
        s = 0.0
        if r in ("same_dataset", "same_method", "same_problem"):
            for block in (paper_profile.datasets, paper_profile.methods, [paper_profile.problem, paper_profile.task]):
                if isinstance(block, list):
                    s = max(s, keyword_overlap_score(pt, [str(x) for x in block]))
                elif block:
                    s = max(s, keyword_overlap_score(pt, [str(block)]))
        elif r in ("improve_limitation", "compare_baseline", "opposite_or_contrastive"):
            s = keyword_overlap_score(pt, paper_profile.limitations + paper_profile.future_work + paper_profile.baselines)
        elif r in ("survey_background",):
            s = 1.0 if any(x in pt for x in ("survey", "review", "overview", "taxonomy")) else 0.2
        elif r in ("recent_extensions",):
            s = 0.5
        scores.append(min(1.0, s))
    return sum(scores) / max(1, len(scores))


def paper_profile_match_score(paper_text: str, paper_profile: "PaperProfile") -> float:
    terms: list[str] = []
    for block in (
        paper_profile.methods,
        paper_profile.datasets,
        paper_profile.metrics,
        paper_profile.baselines,
        paper_profile.limitations,
        paper_profile.key_terms,
        [paper_profile.problem, paper_profile.task, paper_profile.domain],
    ):
        if isinstance(block, list):
            terms.extend(str(x) for x in block if x)
        elif block:
            terms.append(str(block))
    return keyword_overlap_score(paper_text, terms[:80])


def score_variant_components(
    *,
    paper: dict,
    original_query: str,
    matched_variants: list[dict],
    query_plan: "QueryPlan",
    topic_profile: dict | None,
    ai_extracted_keywords: list[str] | None,
    use_personalization: bool,
    search_mode: str,
    paper_profile: Optional["PaperProfile"] = None,
    relation_types: list[str] | None = None,
) -> tuple[float, dict]:
    from ..schemas import ScoreBreakdown

    paper_text = f"{paper.get('title', '')} {paper.get('abstract', '')}"
    oq = (original_query or "").strip()
    original_score = keyword_overlap_score(paper_text, [oq]) if oq else 0.0

    expanded_score = 0.0
    for m in matched_variants:
        mq = str(m.get("query", ""))
        if mq.lower() == oq.lower():
            continue
        w = float(m.get("priority", 0.7) or 0.7)
        s = keyword_overlap_score(paper_text, mq.split()) if mq else 0.0
        expanded_score = max(expanded_score, min(1.0, w * s + s * 0.3))

    facet_names = [f.name for f in query_plan.research_intent.facets] if query_plan.research_intent.facets else [
        "problem",
        "method",
        "dataset",
        "metric",
        "limitation",
        "survey",
    ]
    facet_cov = facet_coverage_from_matches(matched_variants, facet_names)

    tp_score = 0.0
    if use_personalization and topic_profile:
        kws = list((topic_profile.get("keywords") or {}).keys())
        tp_score = max(tp_score, keyword_overlap_score(paper_text, kws))
        emb = topic_profile.get("embedding") or []
        if emb and len(emb) > 10:
            tp_score = max(tp_score, 0.45)

    key_terms = list(query_plan.research_intent.key_terms or [])
    kw_terms = key_terms + list(ai_extracted_keywords or [])
    if topic_profile and topic_profile.get("keywords"):
        kw_terms.extend((topic_profile.get("keywords") or {}).keys())
    keyword_s = keyword_overlap_score(paper_text, kw_terms[:40])

    recency = compute_recency_score(paper.get("year"))

    if search_mode == "paper_aware" and paper_profile is not None:
        pp_s = paper_profile_match_score(paper_text, paper_profile)
        rel_s = compute_relation_match_score(paper_text, paper_profile, relation_types)
        final = compute_mode3_score(
            original_query_score=original_score,
            expanded_query_score=expanded_score,
            paper_profile_score=pp_s,
            relation_score=rel_s,
            topic_profile_score=tp_score,
            recency_score=recency,
        )
        bd = ScoreBreakdown(
            mode="paper_aware",
            original_query_score=original_score,
            expanded_query_score=expanded_score,
            paper_profile_score=pp_s,
            relation_score=rel_s,
            topic_profile_score=tp_score,
            recency_score=recency,
            final_score=final,
            weights={"original": 0.2, "expanded": 0.25, "paper": 0.25, "relation": 0.15, "topic": 0.1, "recency": 0.05},
        )
        return final, bd.model_dump()

    final = compute_mode2_score(
        original_query_score=original_score,
        expanded_query_score=expanded_score,
        facet_coverage_score=facet_cov,
        topic_profile_score=tp_score,
        keyword_score=keyword_s,
        recency_score=recency,
    )
    bd = ScoreBreakdown(
        mode="llm_text",
        original_query_score=original_score,
        expanded_query_score=expanded_score,
        facet_coverage_score=facet_cov,
        topic_profile_score=tp_score,
        keyword_score=keyword_s,
        recency_score=recency,
        final_score=final,
        weights={
            "original": 0.25,
            "expanded": 0.30,
            "facet": 0.15,
            "topic": 0.15,
            "keyword": 0.10,
            "recency": 0.05,
        },
    )
    return final, bd.model_dump()
