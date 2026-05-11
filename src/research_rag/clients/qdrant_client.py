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


def search_similar(query_vector: list[float], limit: int = 20, collection: str | None = None, filter: dict | None = None) -> list[dict]:
    """Search similar vectors using Qdrant REST API

    Parameters:
    - query_vector: embedding vector
    - limit: number of results
    - collection: override collection name (defaults to settings.qdrant_collection)
    - filter: optional Qdrant filter dict to include in the search
    """
    # Use REST API directly to avoid client version incompatibilities
    coll = collection or settings.qdrant_collection
    search_url = f"{settings.qdrant_url}/collections/{coll}/points/search"

    body: dict = {"vector": query_vector, "limit": limit, "with_payload": True}
    if filter is not None:
        body["filter"] = filter

    headers: dict[str, str] = {}
    if settings.qdrant_api_key:
        headers["api-key"] = settings.qdrant_api_key

    try:
        response = requests.post(search_url, json=body, headers=headers, timeout=30)
        response.raise_for_status()
    except requests.HTTPError as exc:
        raise RuntimeError(
            f"Qdrant search failed for collection={coll}: "
            f"{response.status_code} {(response.text or '')[:500]}"
        ) from exc

    results = response.json().get("result", [])
    return [{"score": hit.get("score"), "payload": hit.get("payload")} for hit in results]


def ensure_collection_named(collection_name: str, vector_size: int = 1536) -> None:
    """Ensure a collection exists (used for fulltext chunk collection)."""
    client = get_qdrant()
    collections = [c.name for c in client.get_collections().collections]
    if collection_name in collections:
        return
    client.create_collection(
        collection_name=collection_name,
        vectors_config=models.VectorParams(size=vector_size, distance=models.Distance.COSINE),
    )


def upsert_chunk_vector(point_id: str, vector: list[float], payload: dict, collection: str | None = None) -> None:
    client = get_qdrant()
    coll = collection or settings.qdrant_fulltext_collection
    uuid_id = _string_to_uuid(point_id)
    payload_with_id = dict(payload)
    payload_with_id["point_id"] = point_id
    client.upsert(
        collection_name=coll,
        points=[models.PointStruct(id=uuid_id, vector=vector, payload=payload_with_id)],
    )
