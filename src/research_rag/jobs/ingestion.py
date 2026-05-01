"""
Offline ingestion job: fetches papers, deduplicates, embeds, and upserts to Qdrant.
Usage: python -m src.research_rag.jobs.ingestion [--query "machine learning"] [--limit 100]
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import defaultdict
from typing import Optional

from sqlalchemy.orm import Session

from ..clients.openai_client import embed_text, summarize_relevance
from ..clients.qdrant_client import ensure_collection, upsert_paper_vector
from ..clients.sources import search_arxiv, search_library_catalog, search_semantic_scholar
from ..db import get_db
from ..models import Paper
from ..settings import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def _dedup(papers: list[dict]) -> list[dict]:
    """Remove duplicate papers based on (provider, provider_id)."""
    seen = set()
    out = []
    for p in papers:
        key = (p["provider"], p["provider_id"])
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
    return out


def fetch_papers(query: str, limit: int = 20) -> list[dict]:
    """Fetch papers from all enabled sources."""
    papers: list[dict] = []

    logger.info(f"Fetching papers for query: {query}")

    if settings.enable_semantic_scholar:
        try:
            logger.info("Fetching from Semantic Scholar...")
            papers.extend(search_semantic_scholar(query, limit=limit))
            logger.info(f"Got {len(papers)} papers from Semantic Scholar")
        except Exception as e:
            logger.warning(f"Semantic Scholar fetch failed: {e}")

    if settings.enable_arxiv:
        try:
            logger.info("Fetching from arXiv...")
            arxiv_papers = search_arxiv(query, limit=limit)
            papers.extend(arxiv_papers)
            logger.info(f"Got {len(arxiv_papers)} papers from arXiv")
        except Exception as e:
            logger.warning(f"arXiv fetch failed: {e}")

    if settings.enable_library_catalog:
        try:
            logger.info("Fetching from library catalog...")
            catalog_papers = search_library_catalog(query, limit=limit)
            papers.extend(catalog_papers)
            logger.info(f"Got {len(catalog_papers)} papers from library catalog")
        except Exception as e:
            logger.warning(f"Library catalog fetch failed: {e}")

    deduped = _dedup(papers)
    logger.info(f"After deduplication: {len(deduped)} unique papers")
    return deduped


def embed_and_upsert(
    papers: list[dict],
    db: Session,
    precompute_summaries: bool = False,
    summaries_for: int = 3,
    topic_description: str = "",
) -> tuple[int, int]:
    """
    Embed papers, upsert to Qdrant, and optionally precompute summaries.
    Returns (success_count, failure_count).
    """
    logger.info(f"Ensuring Qdrant collection exists...")
    try:
        ensure_collection()
    except Exception as e:
        logger.warning(f"Collection ensure failed: {e}")
        return 0, len(papers)

    success = 0
    failed = 0

    # First pass: embed and upsert
    for i, p in enumerate(papers):
        try:
            text = f"{p['title']}\n\n{p['abstract']}"
            logger.debug(f"Embedding paper {i+1}/{len(papers)}: {p['title'][:50]}...")
            vec = embed_text(text)

            point_id = f"{p['provider']}::{p['provider_id']}"

            # Upsert to Qdrant
            upsert_paper_vector(
                point_id=point_id,
                vector=vec,
                payload=p,
            )

            # Store in database for reference
            existing = (
                db.query(Paper)
                .filter(
                    Paper.provider == p["provider"],
                    Paper.provider_id == p["provider_id"],
                )
                .first()
            )
            if not existing:
                paper_obj = Paper(
                    provider=p["provider"],
                    provider_id=p["provider_id"],
                    title=p.get("title", ""),
                    abstract=p.get("abstract", ""),
                    year=p.get("year", ""),
                    authors=p.get("authors", ""),
                    url=p.get("url", ""),
                    venue=p.get("venue", ""),
                    citation_bibtex=p.get("citation_bibtex", ""),
                )
                db.add(paper_obj)

            success += 1
        except Exception as e:
            logger.warning(f"Failed to process paper: {e}")
            failed += 1

    db.commit()
    logger.info(f"Upserted {success} papers to Qdrant, {failed} failed")

    # Second pass: optionally precompute summaries for top papers
    if precompute_summaries and topic_description and summaries_for > 0:
        logger.info(f"Precomputing summaries for top {summaries_for} papers...")
        for i, p in enumerate(papers[:summaries_for]):
            try:
                logger.debug(f"Summarizing paper {i+1}/{summaries_for}...")
                summary = summarize_relevance(
                    topic_description=topic_description,
                    paper_title=p.get("title", ""),
                    paper_abstract=p.get("abstract", ""),
                )
                p["relevance_summary"] = summary

                # Store precomputed summary
                paper = (
                    db.query(Paper)
                    .filter(
                        Paper.provider == p["provider"],
                        Paper.provider_id == p["provider_id"],
                    )
                    .first()
                )
                if paper and summary:
                    # Note: We don't have a specific column for precomputed summaries,
                    # so we store it in the payload via Qdrant or omit this for now
                    pass
            except Exception as e:
                logger.warning(f"Failed to precompute summary: {e}")

    return success, failed


def run_ingestion(
    queries: list[str],
    limit: int = 20,
    precompute_summaries: bool = False,
    summaries_for: int = 3,
    topic_description: str = "",
) -> dict:
    """
    Run the full ingestion pipeline for multiple queries.
    Returns stats dict.
    """
    stats = {
        "total_queries": len(queries),
        "total_papers_fetched": 0,
        "total_papers_embedded": 0,
        "total_papers_failed": 0,
    }

    db = next(get_db())

    try:
        for query in queries:
            logger.info(f"=== Processing query: {query} ===")
            papers = fetch_papers(query, limit=limit)
            stats["total_papers_fetched"] += len(papers)

            success, failed = embed_and_upsert(
                papers,
                db,
                precompute_summaries=precompute_summaries,
                summaries_for=summaries_for,
                topic_description=topic_description,
            )
            stats["total_papers_embedded"] += success
            stats["total_papers_failed"] += failed

        logger.info("=== Ingestion complete ===")
        logger.info(f"Stats: {json.dumps(stats, indent=2)}")
        return stats
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(
        description="Ingest papers: fetch, embed, and upsert to Qdrant"
    )
    parser.add_argument(
        "--queries",
        type=str,
        nargs="+",
        default=["machine learning", "deep learning"],
        help="List of queries to fetch papers for",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Number of papers to fetch per query",
    )
    parser.add_argument(
        "--precompute-summaries",
        action="store_true",
        help="Precompute summaries for top papers",
    )
    parser.add_argument(
        "--summaries-for",
        type=int,
        default=3,
        help="Number of papers to precompute summaries for",
    )
    parser.add_argument(
        "--topic-description",
        type=str,
        default="",
        help="Topic description for precomputing summaries",
    )

    args = parser.parse_args()

    stats = run_ingestion(
        queries=args.queries,
        limit=args.limit,
        precompute_summaries=args.precompute_summaries,
        summaries_for=args.summaries_for,
        topic_description=args.topic_description,
    )

    return 0 if stats["total_papers_failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
