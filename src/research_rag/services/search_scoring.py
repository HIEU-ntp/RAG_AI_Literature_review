"""Search Scoring Service - Mode-specific scoring formulas."""
from __future__ import annotations

import functools
import logging
import math
import re
from typing import TYPE_CHECKING, Optional

from ..schemas import PaperProfile

if TYPE_CHECKING:
    from ..schemas import QueryPlan

_logger = logging.getLogger(__name__)


@functools.lru_cache(maxsize=512)
def _cached_embed_text(text: str) -> tuple[float, ...]:
    from ..clients.openai_client import embed_text

    return tuple(embed_text((text or "")[:8000]))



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
    has_original_query: bool = True,
) -> tuple[float, dict]:
    if has_original_query:
        weights = {
            "original": 0.20,
            "expanded": 0.25,
            "paper": 0.25,
            "relation": 0.15,
            "topic": 0.10,
            "recency": 0.05,
        }
    else:
        weights = {
            "original": 0.00,
            "expanded": 0.35,
            "paper": 0.30,
            "relation": 0.20,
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

    return min(1.0, max(0.0, final_score)), weights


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


def normalize_score(value: float | int | None) -> float:
    try:
        v = float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if v > 1.0:
        v = v / 100.0
    return min(1.0, max(0.0, v))


def paper_profile_to_search_text(paper_profile: PaperProfile) -> str:
    parts = [
        paper_profile.title,
        paper_profile.problem,
        paper_profile.task,
        paper_profile.domain,
        " ".join(paper_profile.methods or []),
        " ".join(paper_profile.datasets or []),
        " ".join(paper_profile.metrics or []),
        " ".join(paper_profile.baselines or []),
        " ".join(paper_profile.limitations or []),
        " ".join(paper_profile.future_work or []),
        " ".join(paper_profile.key_terms or []),
    ]
    return " ".join(p for p in parts if p).strip()


def paper_profile_seed_queries(paper_profile: PaperProfile, max_queries: int = 3) -> list[str]:
    queries: list[str] = []

    task = (getattr(paper_profile, "task", "") or "").strip()
    domain = (getattr(paper_profile, "domain", "") or "").strip()
    problem = (getattr(paper_profile, "problem", "") or "").strip()

    methods = [m.strip() for m in (getattr(paper_profile, "methods", []) or []) if m.strip()]
    datasets = [d.strip() for d in (getattr(paper_profile, "datasets", []) or []) if d.strip()]
    limitations = [l.strip() for l in (getattr(paper_profile, "limitations", []) or []) if l.strip()]
    key_terms = [k.strip() for k in (getattr(paper_profile, "key_terms", []) or []) if k.strip()]

    if task and domain:
        queries.append(f'"{task}" "{domain}"')

    if methods and task:
        queries.append(f'"{methods[0]}" "{task}"')

    if datasets and task:
        queries.append(f'"{datasets[0]}" "{task}"')

    if limitations and task:
        short_limitation = " ".join(limitations[0].split()[:8])
        queries.append(f'"{task}" "{short_limitation}"')

    if problem and key_terms:
        short_problem = " ".join(problem.split()[:8])
        queries.append(f'"{short_problem}" "{key_terms[0]}"')

    clean_queries: list[str] = []
    seen: set[str] = set()

    for q in queries:
        q = " ".join(q.split()).strip()
        if not q:
            continue
        if len(q.split()) > 16:
            continue

        key = q.lower()
        if key in seen:
            continue

        seen.add(key)
        clean_queries.append(q)

    return clean_queries[:max_queries]


def paper_profile_score_hybrid(
    paper_text: str,
    paper_profile: PaperProfile,
    profile_embedding: list[float] | None,
    candidate_embedding: list[float] | None,
) -> float:
    kw = paper_profile_match_score(paper_text, paper_profile)
    if (
        profile_embedding
        and candidate_embedding
        and len(profile_embedding) > 10
        and len(candidate_embedding) > 10
    ):
        sem = _cosine_vec(list(profile_embedding), list(candidate_embedding))
        return min(1.0, 0.70 * sem + 0.30 * kw)
    return paper_profile_combined_score(paper_text, paper_profile, profile_embedding=profile_embedding)


def _cosine_vec(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


RELATION_TERM_FIELDS: dict[str, list[str]] = {
    "same_problem": ["problem", "task", "domain", "key_terms"],
    "same_method": ["methods", "key_terms"],
    "same_dataset": ["datasets"],
    "improve_limitation": ["limitations", "future_work", "key_terms"],
    "compare_baseline": ["baselines", "metrics", "datasets"],
    "survey_background": ["task", "domain", "key_terms"],
    "recent_extensions": ["methods", "future_work", "key_terms"],
    "opposite_or_contrastive": ["limitations", "baselines", "key_terms"],
}


def _profile_field_terms(paper_profile: PaperProfile, field: str) -> list[str]:
    if field == "problem":
        return [paper_profile.problem] if paper_profile.problem else []
    if field == "task":
        return [paper_profile.task] if paper_profile.task else []
    if field == "domain":
        return [paper_profile.domain] if paper_profile.domain else []
    if field == "key_terms":
        return list(paper_profile.key_terms or [])
    if field == "methods":
        return list(paper_profile.methods or [])
    if field == "datasets":
        return list(paper_profile.datasets or [])
    if field == "metrics":
        return list(paper_profile.metrics or [])
    if field == "baselines":
        return list(paper_profile.baselines or [])
    if field == "limitations":
        return list(paper_profile.limitations or [])
    if field == "future_work":
        return list(paper_profile.future_work or [])
    return []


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
    paper_profile: PaperProfile,
    relation_types: list[str] | None,
    paper_year: str | int | None = None,
) -> float:
    if not relation_types:
        return 0.5
    pt = (paper_text or "").lower()
    recency = compute_recency_score(paper_year)
    scores: list[float] = []
    for rt in relation_types:
        r = str(rt).lower().strip()
        if r == "survey_background":
            survey_hit = any(
                x in pt for x in ("survey", "review", "overview", "taxonomy", "literature review", "systematic")
            )
            base = 0.85 if survey_hit else 0.22
            survey_terms: list[str] = []
            for f in RELATION_TERM_FIELDS.get(r, ["task", "domain", "key_terms"]):
                survey_terms.extend(str(t) for t in _profile_field_terms(paper_profile, f) if t)
            if survey_terms:
                base = max(base, keyword_overlap_score(pt, survey_terms[:50]))
            scores.append(min(1.0, base))
            continue
        if r == "recent_extensions":
            terms: list[str] = []
            for f in RELATION_TERM_FIELDS.get(r, ["methods", "future_work", "key_terms"]):
                terms.extend(str(t) for t in _profile_field_terms(paper_profile, f) if t)
            kw = keyword_overlap_score(pt, terms[:50]) if terms else 0.0
            scores.append(min(1.0, 0.55 * kw + 0.45 * recency))
            continue
        fields = RELATION_TERM_FIELDS.get(r, ["problem", "key_terms"])
        terms = []
        for f in fields:
            terms.extend(str(t) for t in _profile_field_terms(paper_profile, f) if t)
        s = keyword_overlap_score(pt, terms[:60]) if terms else 0.0
        scores.append(min(1.0, s))
    return sum(scores) / max(1, len(scores))


def paper_profile_match_score(paper_text: str, paper_profile: PaperProfile) -> float:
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


def paper_profile_combined_score(
    paper_text: str,
    paper_profile: PaperProfile,
    profile_embedding: list[float] | None = None,
) -> float:
    kw = paper_profile_match_score(paper_text, paper_profile)
    pv = paper_profile_to_search_text(paper_profile).strip()
    doc = (paper_text or "").strip()
    if len(pv) < 20 or len(doc) < 20:
        return kw
    try:
        if profile_embedding is not None and len(profile_embedding) > 10:
            doc_vec = list(_cached_embed_text(doc[:8000]))
            cos = _cosine_vec(list(profile_embedding), doc_vec)
            return min(1.0, 0.5 * kw + 0.5 * cos)
        prof_vec = list(_cached_embed_text(pv[:8000]))
        doc_vec = list(_cached_embed_text(doc[:8000]))
        cos = _cosine_vec(prof_vec, doc_vec)
        return min(1.0, 0.5 * kw + 0.5 * cos)
    except Exception as exc:
        _logger.warning(
            "Paper profile embedding score failed; using keyword score only: %s",
            exc,
        )
        return kw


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
    paper_profile: Optional[PaperProfile] = None,
    relation_types: list[str] | None = None,
    paper_profile_embedding: list[float] | None = None,
    candidate_embedding: list[float] | None = None,
) -> tuple[float, dict]:
    from ..schemas import ScoreBreakdown

    paper_text = f"{paper.get('title', '')} {paper.get('abstract', '')}"
    oq = (original_query or "").strip()
    oq_l = oq.lower()
    orig_sem = 0.0
    exp_sem = 0.0
    for m in matched_variants:
        mq = str(m.get("query", "")).strip()
        sc = normalize_score(m.get("score"))
        t = str(m.get("type", "")).lower()
        if mq.lower() == oq_l or t == "original":
            w = float(m.get("priority", 1.0) or 1.0)
            orig_sem = max(orig_sem, min(1.0, w * sc))
        else:
            w = float(m.get("priority", 0.7) or 0.7)
            exp_sem = max(exp_sem, min(1.0, w * sc + sc * 0.15))

    original_score = orig_sem if orig_sem > 0 else (keyword_overlap_score(paper_text, [oq]) if oq else 0.0)

    expanded_score = exp_sem
    if exp_sem <= 0.0:
        for m in matched_variants:
            mq = str(m.get("query", "")).strip()
            if mq.lower() == oq_l:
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
            try:
                doc_vec = list(_cached_embed_text(paper_text[:8000]))
                tp_score = max(tp_score, _cosine_vec(emb, doc_vec))
            except Exception:
                pass

    key_terms = list(query_plan.research_intent.key_terms or [])
    kw_terms = key_terms + list(ai_extracted_keywords or [])
    if topic_profile and topic_profile.get("keywords"):
        kw_terms.extend((topic_profile.get("keywords") or {}).keys())
    keyword_s = keyword_overlap_score(paper_text, kw_terms[:40])

    recency = compute_recency_score(paper.get("year"))
    use_paper = paper_profile is not None and search_mode in ("paper_aware", "hybrid")

    if use_paper:
        pp_s = paper_profile_score_hybrid(
            paper_text,
            paper_profile,
            paper_profile_embedding,
            candidate_embedding,
        )
        rel_s = compute_relation_match_score(
            paper_text, paper_profile, relation_types, paper_year=paper.get("year")
        )
        has_original_query = any(str(m.get("type", "")).lower() == "original" for m in matched_variants)
        final, mode3_weights = compute_mode3_score(
            original_query_score=original_score,
            expanded_query_score=expanded_score,
            paper_profile_score=pp_s,
            relation_score=rel_s,
            topic_profile_score=tp_score,
            recency_score=recency,
            has_original_query=has_original_query,
        )
        bd = ScoreBreakdown(
            mode=search_mode,
            original_query_score=original_score,
            expanded_query_score=expanded_score,
            paper_profile_score=pp_s,
            relation_score=rel_s,
            topic_profile_score=tp_score,
            recency_score=recency,
            final_score=final,
            weights=mode3_weights,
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
        mode=search_mode,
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
