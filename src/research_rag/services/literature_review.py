from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from ..clients.openai_client import generate_literature_review
from ..models import ReadingListItem, ResearchTopic
from .cache import cache_literature_review, get_cached_literature_review
from ..clients.qdrant_client import search_similar
from ..clients.openai_client import embed_text
from ..settings import settings


def _review_cache_key(topic_id: int, items: list[dict]) -> str:
    payload = {
        "topic_id": topic_id,
        "items": [
            {
                "id": item.get("id"),
                "paper_id": item.get("paper_id"),
                "updated": item.get("updated"),
            }
            for item in items
        ],
    }
    digest = hashlib.md5(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return f"{topic_id}:{digest}"


def build_saved_paper_review(db: Session, topic_id: int, user_id: int) -> dict:
    topic = (
        db.query(ResearchTopic)
        .filter(ResearchTopic.id == topic_id, ResearchTopic.user_id == user_id)
        .first()
    )
    if not topic:
        raise ValueError("Topic not found")

    items = (
        db.query(ReadingListItem)
        .filter(ReadingListItem.user_id == user_id, ReadingListItem.topic_id == topic_id)
        .order_by(ReadingListItem.created_at.desc())
        .all()
    )

    papers: list[dict] = []
    for item in items:
        paper = item.paper
        papers.append(
            {
                "id": item.id,
                "paper_id": item.paper_id,
                "title": paper.title,
                "abstract": paper.abstract,
                "year": paper.year,
                "authors": paper.authors,
                "venue": paper.venue,
                "url": paper.url,
                "relevance_summary": item.relevance_summary,
                "updated": item.created_at.isoformat() if item.created_at else "",
            }
        )

    if not papers:
        return {
            "topic_id": topic_id,
            "topic_title": topic.title,
            "paper_count": 0,
            "review": "No saved papers yet. Save a few papers first, then generate the literature review.",
        }

    # enrich papers with top full-text chunks (if collection available)
    try:
        query_embedding = embed_text(topic.title or topic.description or "")
        for p in papers:
            # filter by paper_id payload
            qdrant_filter = {"must": [{"key": "paper_id", "match": {"value": str(p.get("paper_id"))}}]}
            hits = search_similar(query_embedding, limit=3, collection=settings.qdrant_fulltext_collection, filter=qdrant_filter)
            snippets = [h["payload"].get("text", "") for h in hits if h.get("payload")]
            p["fulltext_snippets"] = snippets
    except Exception:
        # ignore enrichment if Qdrant or embeddings are not available
        for p in papers:
            p["fulltext_snippets"] = []

    cache_key = _review_cache_key(topic_id, papers)
    cached = get_cached_literature_review(cache_key)
    if cached:
        return {
            "topic_id": topic_id,
            "topic_title": topic.title,
            "paper_count": len(papers),
            "review": cached,
            "cached": True,
        }

    review = generate_literature_review(topic.title, topic.description, papers)
    cache_literature_review(cache_key, review, ttl_seconds=1800)

    return {
        "topic_id": topic_id,
        "topic_title": topic.title,
        "paper_count": len(papers),
        "review": review,
        "cached": False,
    }