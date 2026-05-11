"""Live research search against Semantic Scholar and arXiv.

This path does not depend on the Qdrant index. It fetches fresh candidates from
the external sources, chunks the returned paper text, embeds the chunks, and
ranks papers by the best matching chunk.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict

from ..clients.openai_client import embed_text, embed_texts
from ..clients.sources import search_arxiv, search_semantic_scholar
from ..settings import settings
from .cache import cache_live_search_results, get_cached_live_search_results, get_cached_query_embedding
from .personalization import personalize_ranked_results

logger = logging.getLogger(__name__)
def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _chunk_text(text: str, chunk_size: int = 80, overlap: int = 20) -> list[str]:
    normalized = _normalize_text(text)
    if not normalized:
        return []

    words = normalized.split()
    if len(words) <= chunk_size:
        return [normalized]

    step = max(chunk_size - overlap, 1)
    chunks: list[str] = []
    for start in range(0, len(words), step):
        chunk_words = words[start:start + chunk_size]
        if len(chunk_words) < 12:
            continue
        chunks.append(" ".join(chunk_words))

    return chunks or [normalized]


def _dedup_candidates(papers: list[dict]) -> list[dict]:
    seen: set[tuple[str, str]] = set()
    unique: list[dict] = []
    for paper in papers:
        key = (paper.get("provider", ""), paper.get("provider_id", ""))
        if key in seen:
            continue
        seen.add(key)
        unique.append(paper)
    return unique


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = sum(a * a for a in vec_a) ** 0.5
    norm_b = sum(b * b for b in vec_b) ** 0.5
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot_product / (norm_a * norm_b)


def _build_candidate_query(query: str, topic_description: str) -> str:
    query = _normalize_text(query)
    topic_description = _normalize_text(topic_description)
    if query and topic_description:
        return f"{query} {topic_description}"
    return query or topic_description


def _collect_candidates(query: str, topic_description: str, source_limit: int) -> list[dict]:
    candidate_query = _build_candidate_query(query, topic_description)
    papers: list[dict] = []

    if settings.enable_semantic_scholar:
        try:
            papers.extend(search_semantic_scholar(candidate_query, limit=source_limit))
        except Exception as exc:
            logger.warning(f"Semantic Scholar live search failed: {exc}")

    if settings.enable_arxiv:
        try:
            papers.extend(search_arxiv(candidate_query, limit=source_limit))
        except Exception as exc:
            logger.warning(f"arXiv live search failed: {exc}")

    return _dedup_candidates(papers)


def _live_raw_cache_token(cache_query: str, top_k: int, candidate_limit: int) -> str:
    return f"{cache_query}\x1fraw_v1\x1ftop_k={top_k}\x1fcand_lim={candidate_limit}"


def live_rag_search(
    query: str,
    topic_description: str = "",
    top_k: int = 10,
    topic_profile: dict | None = None,
    user_id: int | None = None,
    topic_id: int | None = None,
    source_limit: int | None = None,
) -> list[dict]:
    """Search fresh papers from Semantic Scholar and arXiv using chunk ranking."""

    cache_query = _build_candidate_query(query, topic_description)
    candidate_limit = source_limit or max(top_k * 4, 20)
    raw_cache_token = _live_raw_cache_token(cache_query, top_k, candidate_limit)
    raw_cached = get_cached_live_search_results(raw_cache_token, None, None)
    if raw_cached is not None:
        ranked = [{**item} for item in raw_cached]
        logger.debug("Live search raw cache hit for: %s...", query[:50])
    else:
        candidates = _collect_candidates(query, topic_description, candidate_limit)
        if not candidates:
            return []
        try:
            query_embedding = get_cached_query_embedding(query)
            if query_embedding is None:
                query_embedding = embed_text(query)

            chunk_texts: list[str] = []
            chunk_index: list[tuple[int, str]] = []
            paper_chunks: dict[int, list[str]] = defaultdict(list)

            for paper_index, paper in enumerate(candidates):
                text_parts = [paper.get("title", ""), paper.get("abstract", "")]
                chunks = _chunk_text("\n\n".join(part for part in text_parts if part.strip()))
                if not chunks:
                    continue
                for chunk in chunks:
                    chunk_texts.append(chunk)
                    chunk_index.append((paper_index, chunk))

            if not chunk_texts:
                return []

            chunk_embeddings = embed_texts(chunk_texts)
            best_by_paper: dict[int, dict] = {}

            for (paper_index, chunk_text), chunk_embedding in zip(chunk_index, chunk_embeddings):
                score = _cosine_similarity(query_embedding, chunk_embedding)
                current = best_by_paper.get(paper_index)
                if current is None or score > current["relevance_score"]:
                    best_by_paper[paper_index] = {
                        "relevance_score": score,
                        "matched_chunk": chunk_text,
                    }
                paper_chunks[paper_index].append(chunk_text)

            ranked: list[dict] = []
            for paper_index, paper in enumerate(candidates):
                best_match = best_by_paper.get(paper_index)
                if not best_match:
                    continue

                result = dict(paper)
                result["relevance_score"] = float(best_match["relevance_score"])
                result["matched_chunk"] = best_match["matched_chunk"]
                result["matched_chunk_count"] = len(paper_chunks.get(paper_index, []))
                ranked.append(result)

        except Exception as exc:
            logger.error(f"Live chunk ranking failed: {exc}")
            return []

        ranked.sort(key=lambda item: item.get("relevance_score", 0.0), reverse=True)
        ranked = ranked[:top_k]
        cache_live_search_results(
            raw_cache_token,
            None,
            None,
            [{**item} for item in ranked],
            ttl_seconds=900,
        )
        logger.info(
            "Live search '%s...' stored raw ranking (%s papers, cand_limit=%s)",
            query[:50],
            len(ranked),
            candidate_limit,
        )

    if topic_profile and ranked:
        ranked = personalize_ranked_results(
            ranked,
            topic_profile,
            ai_extracted_keywords=topic_profile.get("ai_extracted_keywords", []),
        )

    ranked.sort(key=lambda item: item.get("relevance_score", 0.0), reverse=True)
    return ranked[:top_k]


def live_candidate_search(
    query: str,
    topic_description: str = "",
    source_limit: int = 20,
    append_topic_description: bool = True,
) -> list[dict]:
    """
    Fetch candidates from Semantic Scholar and arXiv using a supplied query string.
    
    Low-level function used by multi-query retrieval. Returns ranked candidates
    without final personalization.
    
    Args:
        query: Search query string
        topic_description: Optional topic context to append to query
        source_limit: Max candidates per source
        append_topic_description: When False, use query only for external search (LLM variants)

    Returns:
        List of candidate papers with relevance scores
    """
    td = topic_description if append_topic_description else ""
    candidates = _collect_candidates(query, td, source_limit)
    if not candidates:
        return []
    
    try:
        query_embedding = embed_text(query)
        
        chunk_texts: list[str] = []
        chunk_index: list[tuple[int, str]] = []
        paper_chunks: dict[int, list[str]] = defaultdict(list)
        
        for paper_index, paper in enumerate(candidates):
            text_parts = [paper.get("title", ""), paper.get("abstract", "")]
            chunks = _chunk_text("\n\n".join(part for part in text_parts if part.strip()))
            if not chunks:
                continue
            for chunk in chunks:
                chunk_texts.append(chunk)
                chunk_index.append((paper_index, chunk))
        
        if not chunk_texts:
            return []
        
        chunk_embeddings = embed_texts(chunk_texts)
        best_by_paper: dict[int, dict] = {}
        
        for (paper_index, chunk_text), chunk_embedding in zip(chunk_index, chunk_embeddings):
            score = _cosine_similarity(query_embedding, chunk_embedding)
            current = best_by_paper.get(paper_index)
            if current is None or score > current["relevance_score"]:
                best_by_paper[paper_index] = {
                    "relevance_score": score,
                    "matched_chunk": chunk_text,
                }
            paper_chunks[paper_index].append(chunk_text)
        
        ranked: list[dict] = []
        for paper_index, paper in enumerate(candidates):
            best_match = best_by_paper.get(paper_index)
            if not best_match:
                continue
            
            result = dict(paper)
            result["relevance_score"] = float(best_match["relevance_score"])
            result["matched_chunk"] = best_match["matched_chunk"]
            result["matched_chunk_count"] = len(paper_chunks.get(paper_index, []))
            ranked.append(result)
    
    except Exception as exc:
        logger.error(f"Live candidate search failed: {exc}")
        return []
    
    ranked.sort(key=lambda item: item.get("relevance_score", 0.0), reverse=True)
    return ranked


def score_candidates_by_query(
    *,
    candidates: list[dict],
    query_text: str,
) -> list[dict]:
    """
    Score a list of candidates by embedding similarity to a query.
    
    Low-level function for custom query scoring. Returns candidates with
    updated relevance scores based on the provided query.
    
    Args:
        candidates: List of paper candidates with title and abstract
        query_text: Query string for embedding
    
    Returns:
        List of candidates with updated relevance scores
    """
    if not candidates or not query_text:
        return candidates
    
    try:
        query_embedding = embed_text(query_text)
        
        chunk_texts: list[str] = []
        chunk_index: list[tuple[int, str]] = []
        
        for cand_index, candidate in enumerate(candidates):
            text_parts = [candidate.get("title", ""), candidate.get("abstract", "")]
            chunks = _chunk_text("\n\n".join(part for part in text_parts if part.strip()))
            if not chunks:
                continue
            for chunk in chunks:
                chunk_texts.append(chunk)
                chunk_index.append((cand_index, chunk))
        
        if not chunk_texts:
            return candidates
        
        chunk_embeddings = embed_texts(chunk_texts)
        best_by_candidate: dict[int, float] = {}
        
        for (cand_index, chunk_text), chunk_embedding in zip(chunk_index, chunk_embeddings):
            score = _cosine_similarity(query_embedding, chunk_embedding)
            current_score = best_by_candidate.get(cand_index, 0.0)
            if score > current_score:
                best_by_candidate[cand_index] = score
        
        # Update scores
        result = []
        for cand_index, candidate in enumerate(candidates):
            result_cand = dict(candidate)
            result_cand["relevance_score"] = best_by_candidate.get(cand_index, 0.0)
            result.append(result_cand)
        
        return result
    
    except Exception as exc:
        logger.error(f"Score candidates failed: {exc}")
        return candidates