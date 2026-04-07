from __future__ import annotations

from collections import defaultdict

from ..clients.openai_client import embed_text, summarize_relevance
from ..clients.qdrant_client import ensure_collection, search_similar, upsert_paper_vector
from ..clients.sources import search_arxiv, search_library_catalog, search_semantic_scholar
from .personalization import personalize_ranked_results
from ..settings import settings


def _dedup(papers: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for p in papers:
        key = (p["provider"], p["provider_id"])
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
    return out


def retrieve_candidates(query: str, top_k: int) -> list[dict]:
    papers: list[dict] = []

    if settings.enable_semantic_scholar:
        try:
            papers.extend(search_semantic_scholar(query, limit=top_k * 2))
        except Exception:
            pass

    if settings.enable_arxiv:
        try:
            papers.extend(search_arxiv(query, limit=top_k * 2))
        except Exception:
            pass

    if settings.enable_library_catalog:
        try:
            papers.extend(search_library_catalog(query, limit=top_k * 2))
        except Exception:
            pass

    return _dedup(papers)


def index_candidates(papers: list[dict]) -> None:
    if not papers:
        return

    try:
        ensure_collection()
    except Exception:
        return

    for p in papers:
        text = f"{p['title']}\n\n{p['abstract']}"
        try:
            vec = embed_text(text)
            upsert_paper_vector(
                point_id=f"{p['provider']}::{p['provider_id']}",
                vector=vec,
                payload=p,
            )
        except Exception:
            continue


def rag_search(
    query: str,
    topic_description: str,
    top_k: int,
    user_profile: dict | None = None,
) -> list[dict]:
    candidates = retrieve_candidates(query, top_k=top_k)
    index_candidates(candidates)

    ranked: list[dict] = []
    try:
        qvec = embed_text(query)
        hits = search_similar(qvec, limit=top_k)
        for hit in hits:
            payload = hit["payload"] or {}
            payload = dict(payload)
            payload["relevance_score"] = float(hit["score"])
            ranked.append(payload)
    except Exception:
        token_scores = defaultdict(float)
        query_tokens = {tok for tok in query.lower().split() if len(tok) > 2}
        for p in candidates:
            text = f"{p['title']} {p['abstract']}".lower()
            token_scores[(p["provider"], p["provider_id"])] = sum(
                1.0 for t in query_tokens if t in text
            )
        ranked = sorted(
            candidates,
            key=lambda p: token_scores[(p["provider"], p["provider_id"])],
            reverse=True,
        )[:top_k]
        for item in ranked:
            item["relevance_score"] = float(
                token_scores[(item["provider"], item["provider_id"])]
            )

    if user_profile:
        ranked = personalize_ranked_results(ranked, user_profile)

    for item in ranked:
        item["relevance_summary"] = summarize_relevance(
            topic_description=topic_description,
            paper_title=item.get("title", ""),
            paper_abstract=item.get("abstract", ""),
        )

    return ranked[:top_k]
