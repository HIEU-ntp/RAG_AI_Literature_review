"""PDF ingestion job: download PDFs for saved papers, extract text, chunk, embed, and upsert chunks to Qdrant.

Usage:
  python -m src.research_rag.jobs.pdf_ingest --limit 10

This job is conservative: it skips non-PDF URLs and paywalled sources.
"""

from __future__ import annotations

import argparse
import logging
import os
import tempfile
from typing import Iterable

import requests
from pypdf import PdfReader

from ..clients.openai_client import embed_texts
from ..clients.qdrant_client import ensure_collection, upsert_chunk_vector
from ..models import ReadingListItem
from ..settings import settings
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from ..services.live_retrieval import _chunk_text, _normalize_text

logger = logging.getLogger(__name__)


def resolve_pdf_url(paper_url: str) -> str | None:
    if not paper_url:
        return None
    # arXiv pattern: convert /abs/ to /pdf/
    if "arxiv.org/abs/" in paper_url:
        return paper_url.replace("/abs/", "/pdf/") + ".pdf"
    # direct PDF link
    if paper_url.lower().endswith(".pdf"):
        return paper_url
    # other hosts: try HEAD to see content-type
    try:
        head = requests.head(paper_url, allow_redirects=True, timeout=8)
        ct = head.headers.get("content-type", "")
        if "pdf" in ct.lower():
            return head.url
    except Exception:
        return None
    return None


def download_pdf(url: str, dest_folder: str) -> str | None:
    try:
        resp = requests.get(url, stream=True, timeout=20)
        resp.raise_for_status()
        fname = os.path.join(dest_folder, os.path.basename(url.split("?")[0]) or "paper.pdf")
        with open(fname, "wb") as fh:
            for chunk in resp.iter_content(1024 * 128):
                if chunk:
                    fh.write(chunk)
        return fname
    except Exception as exc:
        logger.warning(f"Failed download PDF {url}: {exc}")
        return None


def extract_pdf_text(path: str) -> str:
    try:
        reader = PdfReader(path)
        pages = []
        for p in reader.pages:
            try:
                pages.append(p.extract_text() or "")
            except Exception:
                pages.append("")
        return "\n".join(pages)
    except Exception as exc:
        logger.warning(f"PDF extraction failed for {path}: {exc}")
        return ""


def chunk_and_upsert(paper_id: str, text: str, batch_size: int = 64) -> int:
    normalized = _normalize_text(text)
    if not normalized:
        return 0
    chunks = _chunk_text(normalized, chunk_size=400, overlap=80)
    if not chunks:
        return 0

    # ensure collection exists
    from ..clients.qdrant_client import ensure_collection_named
    ensure_collection_named(settings.qdrant_fulltext_collection)

    count = 0
    # embed in batches
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i : i + batch_size]
        embeddings = embed_texts(batch)
        for j, emb in enumerate(embeddings):
            idx = i + j
            point_id = f"{paper_id}_chunk_{idx}"
            payload = {
                "paper_id": paper_id,
                "chunk_index": idx,
                "text": batch[j][:2000],
            }
            upsert_chunk_vector(point_id, emb, payload)
            count += 1
    return count


def iter_saved_papers(db_session) -> Iterable[tuple[str, str]]:
    items = db_session.query(ReadingListItem).all()
    for item in items:
        paper = item.paper
        yield (str(paper.id), paper.url or "")


def main(limit: int = 0):
    engine = create_engine(settings.database_url)
    Session = sessionmaker(bind=engine)
    session = Session()

    tmpdir = tempfile.mkdtemp(prefix="pdf_ingest_")
    processed = 0
    for paper_id, url in iter_saved_papers(session):
        if limit and processed >= limit:
            break
        pdf_url = resolve_pdf_url(url)
        if not pdf_url:
            logger.info(f"Skipping paper {paper_id}: no PDF URL found")
            continue
        path = download_pdf(pdf_url, tmpdir)
        if not path:
            continue
        text = extract_pdf_text(path)
        if not text.strip():
            logger.info(f"No text extracted for {paper_id}")
            continue
        n_chunks = chunk_and_upsert(paper_id, text)
        logger.info(f"Upserted {n_chunks} chunks for paper {paper_id}")
        processed += 1

    logger.info(f"PDF ingest completed, processed {processed} papers")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    main(limit=args.limit)
