from __future__ import annotations

from qdrant_client import QdrantClient
from qdrant_client.http import models

from ..settings import settings


def get_qdrant() -> QdrantClient:
    if settings.qdrant_api_key:
        return QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key,
            check_compatibility=False,
        )
    return QdrantClient(url=settings.qdrant_url, check_compatibility=False)


def ensure_collection(vector_size: int = 1536) -> None:
    client = get_qdrant()
    collections = [c.name for c in client.get_collections().collections]
    if settings.qdrant_collection in collections:
        return
    client.create_collection(
        collection_name=settings.qdrant_collection,
        vectors_config=models.VectorParams(size=vector_size, distance=models.Distance.COSINE),
    )


def upsert_paper_vector(point_id: str, vector: list[float], payload: dict) -> None:
    client = get_qdrant()
    client.upsert(
        collection_name=settings.qdrant_collection,
        points=[models.PointStruct(id=point_id, vector=vector, payload=payload)],
    )


def search_similar(query_vector: list[float], limit: int = 20) -> list[dict]:
    client = get_qdrant()
    hits = client.search(
        collection_name=settings.qdrant_collection,
        query_vector=query_vector,
        limit=limit,
        with_payload=True,
    )
    return [{"score": h.score, "payload": h.payload} for h in hits]
