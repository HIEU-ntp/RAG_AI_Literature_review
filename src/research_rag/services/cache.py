"""
Caching service for query embeddings and search results.
Uses in-memory cache with TTL. Can be extended to use Redis.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Optional

from ..settings import settings


class CacheEntry:
    def __init__(self, value: Any, ttl_seconds: int = 900):
        self.value = value
        self.created_at = time.time()
        self.ttl_seconds = ttl_seconds

    def is_expired(self) -> bool:
        return time.time() - self.created_at > self.ttl_seconds


class InMemoryCache:
    """Simple in-memory cache with TTL."""

    def __init__(self):
        self._storage: dict[str, CacheEntry] = {}

    def get(self, key: str) -> Optional[Any]:
        """Retrieve cached value, returns None if expired or missing."""
        entry = self._storage.get(key)
        if entry is None:
            return None
        if entry.is_expired():
            del self._storage[key]
            return None
        return entry.value

    def set(self, key: str, value: Any, ttl_seconds: int = 900) -> None:
        """Store value with TTL."""
        self._storage[key] = CacheEntry(value, ttl_seconds)

    def delete(self, key: str) -> None:
        """Delete cached value."""
        self._storage.pop(key, None)

    def clear(self) -> None:
        """Clear all cached values."""
        self._storage.clear()

    def cleanup_expired(self) -> int:
        """Remove expired entries, returns count removed."""
        expired_keys = [k for k, v in self._storage.items() if v.is_expired()]
        for k in expired_keys:
            del self._storage[k]
        return len(expired_keys)


# Global cache instance
_cache = InMemoryCache()


def _hash_key(key: str) -> str:
    """Hash a cache key to keep it manageable."""
    return hashlib.md5(key.encode()).hexdigest()


def cache_query_embedding(query: str, embedding: list[float]) -> None:
    """Cache a query embedding."""
    key = f"embedding:{_hash_key(query)}"
    _cache.set(key, embedding, ttl_seconds=3600)  # 1 hour


def get_cached_query_embedding(query: str) -> Optional[list[float]]:
    """Retrieve cached query embedding."""
    key = f"embedding:{_hash_key(query)}"
    return _cache.get(key)


def cache_search_results(
    query: str,
    user_id: Optional[int],
    topic_id: Optional[int],
    results: list[dict],
    ttl_seconds: int = 900,
) -> None:
    """
    Cache search results.
    Key includes user_id and topic_id to separate per-topic personalized results.
    """
    cache_key = f"search:{user_id}:{topic_id}:{_hash_key(query)}"
    _cache.set(cache_key, results, ttl_seconds=ttl_seconds)


def cache_live_search_results(
    query: str,
    user_id: Optional[int],
    topic_id: Optional[int],
    results: list[dict],
    ttl_seconds: int = 900,
) -> None:
    """Cache live search results separately from indexed search results."""
    cache_key = f"live_search:{user_id}:{topic_id}:{_hash_key(query)}"
    _cache.set(cache_key, results, ttl_seconds=ttl_seconds)


def cache_literature_review(cache_key: str, content: str, ttl_seconds: int = 1800) -> None:
    """Cache a generated literature review."""
    _cache.set(f"literature_review:{_hash_key(cache_key)}", content, ttl_seconds=ttl_seconds)


def get_cached_literature_review(cache_key: str) -> Optional[str]:
    """Retrieve a cached literature review."""
    return _cache.get(f"literature_review:{_hash_key(cache_key)}")


def get_cached_search_results(
    query: str, user_id: Optional[int] = None, topic_id: Optional[int] = None
) -> Optional[list[dict]]:
    """Retrieve cached search results."""
    cache_key = f"search:{user_id}:{topic_id}:{_hash_key(query)}"
    return _cache.get(cache_key)


def get_cached_live_search_results(
    query: str, user_id: Optional[int] = None, topic_id: Optional[int] = None
) -> Optional[list[dict]]:
    """Retrieve cached live search results."""
    cache_key = f"live_search:{user_id}:{topic_id}:{_hash_key(query)}"
    return _cache.get(cache_key)


def invalidate_user_cache(user_id: int) -> None:
    """
    Invalidate all cached results for a user.
    Useful when user profile changes.
    """
    prefixes = (f"search:{user_id}:", f"live_search:{user_id}:")
    to_delete = [k for k in _cache._storage.keys() if any(k.startswith(p) for p in prefixes)]
    for k in to_delete:
        _cache.delete(k)


def get_cache_stats() -> dict:
    """Get cache statistics."""
    cleanup_count = _cache.cleanup_expired()
    return {
        "total_entries": len(_cache._storage),
        "expired_removed": cleanup_count,
        "remaining_entries": len(_cache._storage) - cleanup_count,
    }


def clear_cache() -> None:
    """Clear entire cache (for testing/admin)."""
    _cache.clear()


# Optional: Redis integration for production
# This is a placeholder for future enhancement
class RedisCache:
    """Redis-backed cache (future integration)."""

    def __init__(self, redis_url: str):
        self.redis_url = redis_url
        self.client = None

    def connect(self):
        """Connect to Redis (not implemented)."""
        # import redis
        # self.client = redis.from_url(self.redis_url)
        pass

    def get(self, key: str) -> Optional[Any]:
        """Retrieve from Redis."""
        # if not self.client:
        #     return None
        # data = self.client.get(key)
        # return json.loads(data) if data else None
        return None

    def set(self, key: str, value: Any, ttl_seconds: int = 900) -> None:
        """Store in Redis."""
        # if not self.client:
        #     return
        # self.client.setex(key, ttl_seconds, json.dumps(value))
        pass


# Initialize cache backend based on settings
def get_cache():
    """Get the active cache instance."""
    # Future: check settings.cache_backend and return appropriate cache
    # For now, always use in-memory
    return _cache
