from __future__ import annotations

from ..clients.openai_client import embed_text
from ..clients.qdrant_client import search_similar
from ..models import ReadingListItem, ResearchTopic
from ..settings import settings
from .review_utils import truncate_text


def retrieve_paper_chunks_for_review(
    *,
    topic: ResearchTopic,
    item: ReadingListItem,
    chunk_k: int = 3,
    use_fulltext: bool = True,
    use_abstract_fallback: bool = True,
) -> list[dict]:
    paper = item.paper
    chunks: list[dict] = []

    if use_fulltext:
        query_text = f"{topic.title}\n{topic.description}\n{paper.title}\n{(paper.abstract or '')[:1000]}"

        try:
            query_embedding = embed_text(query_text)
            qdrant_filter = {
                "must": [
                    {"key": "paper_id", "match": {"value": str(item.paper_id)}}
                ]
            }
            hits = search_similar(
                query_embedding,
                limit=chunk_k,
                collection=settings.qdrant_fulltext_collection,
                filter=qdrant_filter,
            )

            for idx, hit in enumerate(hits):
                payload = hit.get("payload") or {}
                text = payload.get("text", "") or ""
                if not text.strip():
                    continue

                chunks.append(
                    {
                        "chunk_id": payload.get("point_id")
                        or payload.get("chunk_id")
                        or f"paper-{item.paper_id}-chunk-{idx}",
                        "paper_id": item.paper_id,
                        "score": hit.get("score", 0.0),
                        "text": truncate_text(text, 1800),
                        "source": "qdrant_fulltext",
                    }
                )
        except Exception:
            chunks = []

    if not chunks and use_abstract_fallback and paper.abstract:
        chunks.append(
            {
                "chunk_id": f"paper-{item.paper_id}-abstract",
                "paper_id": item.paper_id,
                "score": 1.0,
                "text": truncate_text(paper.abstract, 2200),
                "source": "abstract_fallback",
            }
        )

    return chunks
