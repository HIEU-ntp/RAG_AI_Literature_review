from __future__ import annotations

import uuid
import requests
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


def _string_to_uuid(point_id: str) -> str:
    """Convert string point_id to deterministic UUID"""
    # Use namespace UUID to generate deterministic UUID from string
    # This ensures same string always produces same UUID
    namespace = uuid.NAMESPACE_DNS
    return str(uuid.uuid5(namespace, point_id))


def upsert_paper_vector(point_id: str, vector: list[float], payload: dict) -> None:
    client = get_qdrant()
    # Convert string point_id to UUID format (Qdrant requirement)
    uuid_id = _string_to_uuid(point_id)
    # Store original point_id in payload for reference
    payload_with_id = dict(payload)
    payload_with_id["point_id"] = point_id
    client.upsert(
        collection_name=settings.qdrant_collection,
        points=[models.PointStruct(id=uuid_id, vector=vector, payload=payload_with_id)],
    )


def search_similar(query_vector: list[float], limit: int = 20) -> list[dict]:
    """Search similar vectors using Qdrant REST API"""
    # Use REST API directly to avoid client version incompatibilities
    search_url = f"{settings.qdrant_url}/collections/{settings.qdrant_collection}/points/search"
    
    response = requests.post(
        search_url,
        json={"vector": query_vector, "limit": limit, "with_payload": True}
    )
    response.raise_for_status()
    
    results = response.json().get("result", [])
    return [{"score": hit["score"], "payload": hit["payload"]} for hit in results]
