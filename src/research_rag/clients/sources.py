from __future__ import annotations

import json
from pathlib import Path
import re
import time
import xml.etree.ElementTree as ET

import httpx

from ..settings import settings


class SemanticScholarRateLimitError(RuntimeError):
    """Raised when Semantic Scholar API returns HTTP 429 after retries."""


def _safe_text(value: str | None) -> str:
    return (value or "").strip()


def search_semantic_scholar(query: str, limit: int = 20) -> list[dict]:
    headers = {}
    if settings.semantic_scholar_api_key:
        headers["x-api-key"] = settings.semantic_scholar_api_key

    fields = "title,abstract,authors,year,url,venue,paperId"
    payload = None
    retry_limit = max(1, int(limit))
    with httpx.Client(timeout=15) as client:
        for attempt in range(3):
            resp = client.get(
                f"{settings.semantic_scholar_url}/paper/search",
                params={"query": query, "limit": retry_limit, "fields": fields},
                headers=headers,
            )
            if resp.status_code == 429:
                # Backoff and reduce request size to improve chance of successful retry.
                if attempt < 2:
                    retry_limit = max(5, retry_limit // 2)
                    time.sleep(0.6 * (attempt + 1))
                    continue
                raise SemanticScholarRateLimitError("Semantic Scholar rate limit exceeded (HTTP 429)")

            resp.raise_for_status()
            payload = resp.json()
            break

    if payload is None:
        return []

    out: list[dict] = []
    for item in payload.get("data", []):
        authors = ", ".join(a.get("name", "") for a in item.get("authors", []))
        out.append(
            {
                "provider": "semantic_scholar",
                "provider_id": _safe_text(item.get("paperId")),
                "title": _safe_text(item.get("title")),
                "abstract": _safe_text(item.get("abstract")),
                "year": str(item.get("year") or ""),
                "authors": authors,
                "url": _safe_text(item.get("url")),
                "venue": _safe_text(item.get("venue")),
                "citation_bibtex": "",
            }
        )
    return out


def _strip_xml(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def search_arxiv(query: str, limit: int = 20) -> list[dict]:
    with httpx.Client(timeout=15) as client:
        resp = client.get(
            settings.arxiv_url,
            params={
                "search_query": f"all:{query}",
                "start": 0,
                "max_results": limit,
            },
        )
        resp.raise_for_status()

    root = ET.fromstring(resp.text)
    ns = {"a": "http://www.w3.org/2005/Atom"}

    out: list[dict] = []
    for entry in root.findall("a:entry", ns):
        entry_id = _safe_text(entry.findtext("a:id", default="", namespaces=ns))
        title = _strip_xml(entry.findtext("a:title", default="", namespaces=ns))
        abstract = _strip_xml(entry.findtext("a:summary", default="", namespaces=ns))
        published = _safe_text(entry.findtext("a:published", default="", namespaces=ns))
        year = published[:4] if len(published) >= 4 else ""
        authors = ", ".join(
            _safe_text(a.findtext("a:name", default="", namespaces=ns))
            for a in entry.findall("a:author", ns)
        )
        out.append(
            {
                "provider": "arxiv",
                "provider_id": entry_id.split("/")[-1],
                "title": title,
                "abstract": abstract,
                "year": year,
                "authors": authors,
                "url": entry_id,
                "venue": "arXiv",
                "citation_bibtex": "",
            }
        )
    return out


def search_library_catalog(query: str, limit: int = 20) -> list[dict]:
    if not settings.library_catalog_api_url:
        if not settings.use_local_seed_catalog:
            return []

        seed_path = Path(__file__).resolve().parents[3] / "data" / "library_catalog_seed.json"
        if not seed_path.exists():
            return []

        query_tokens = {tok for tok in query.lower().split() if len(tok) > 2}
        payload = {"results": json.loads(seed_path.read_text())}
        scored = []
        for item in payload.get("results", []):
            text = f"{item.get('title', '')} {item.get('abstract', '')}".lower()
            score = sum(1 for tok in query_tokens if tok in text)
            scored.append((score, item))
        scored.sort(key=lambda x: x[0], reverse=True)
        payload["results"] = [item for _, item in scored[:limit]]
    else:
        with httpx.Client(timeout=15) as client:
            resp = client.get(
                settings.library_catalog_api_url,
                params={"query": query, "limit": limit},
            )
            resp.raise_for_status()
            payload = resp.json()

    out: list[dict] = []
    for item in payload.get("results", []):
        out.append(
            {
                "provider": "library_catalog",
                "provider_id": _safe_text(str(item.get("id", ""))),
                "title": _safe_text(item.get("title")),
                "abstract": _safe_text(item.get("abstract")),
                "year": _safe_text(str(item.get("year", ""))),
                "authors": _safe_text(item.get("authors")),
                "url": _safe_text(item.get("url")),
                "venue": _safe_text(item.get("venue")),
                "citation_bibtex": _safe_text(item.get("citation_bibtex")),
            }
        )
    return out
