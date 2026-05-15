from __future__ import annotations

from sqlalchemy.orm import Session, joinedload

from ..models import (
    Paper,
    ReadingListItem,
    ResearchTopic,
    ReviewEvidence,
    ReviewExpansionCandidate,
    ReviewExpansionQuery,
    ReviewRun,
)
from ..settings import settings
from .live_retrieval import live_candidate_search
from .review_extraction import extract_evidence_card


def run_existing_paper_search(
    db: Session,
    *,
    user_id: int,
    topic_id: int,
    query: str,
    limit: int,
) -> list[dict]:
    topic = db.query(ResearchTopic).filter(ResearchTopic.id == topic_id).first()
    topic_description = topic.description if topic else ""

    results = live_candidate_search(
        query=query,
        topic_description=topic_description,
        source_limit=max(1, min(limit, settings.review_hard_max_candidates_per_query)),
        append_topic_description=True,
    )

    normalized: list[dict] = []
    for item in results[:limit]:
        normalized.append(
            {
                "provider": str(item.get("provider") or ""),
                "provider_id": str(item.get("provider_id") or ""),
                "title": str(item.get("title") or ""),
                "abstract": str(item.get("abstract") or ""),
                "authors": str(item.get("authors") or ""),
                "year": str(item.get("year") or ""),
                "venue": str(item.get("venue") or ""),
                "url": str(item.get("url") or ""),
                "relevance_score": float(item.get("relevance_score", 0.0) or 0.0),
            }
        )
    return normalized


def _candidate_key(provider: str, provider_id: str, title: str) -> tuple[str, str]:
    if provider and provider_id:
        return (provider, provider_id)
    return ("title", title.strip().lower()[:200])


def search_expansion_candidates(
    db: Session,
    *,
    review_run: ReviewRun,
    queries: list[ReviewExpansionQuery],
    max_candidates_per_query: int = 5,
) -> list[ReviewExpansionCandidate]:
    max_candidates_per_query = max(
        1, min(max_candidates_per_query, settings.review_hard_max_candidates_per_query)
    )

    existing_keys: set[tuple[str, str]] = set()

    existing_evidence = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .all()
    )
    for ev in existing_evidence:
        if ev.paper_id:
            paper = db.query(Paper).filter(Paper.id == ev.paper_id).first()
            if paper:
                existing_keys.add(_candidate_key(paper.provider, paper.provider_id, paper.title))

    reading_items = (
        db.query(ReadingListItem)
        .options(joinedload(ReadingListItem.paper))
        .filter(
            ReadingListItem.user_id == review_run.user_id,
            ReadingListItem.topic_id == review_run.topic_id,
        )
        .all()
    )
    for item in reading_items:
        if item.paper:
            existing_keys.add(
                _candidate_key(item.paper.provider, item.paper.provider_id, item.paper.title)
            )

    prior_candidates = (
        db.query(ReviewExpansionCandidate)
        .filter(ReviewExpansionCandidate.review_run_id == review_run.id)
        .all()
    )
    for cand in prior_candidates:
        existing_keys.add(_candidate_key(cand.provider, cand.provider_id, cand.title))

    created: list[ReviewExpansionCandidate] = []

    for query_row in queries:
        if query_row.status not in {"pending", "searched"}:
            continue

        try:
            hits = run_existing_paper_search(
                db,
                user_id=review_run.user_id,
                topic_id=review_run.topic_id,
                query=query_row.query_text,
                limit=max_candidates_per_query,
            )
        except Exception:
            query_row.status = "failed"
            db.add(query_row)
            db.flush()
            continue

        added_for_query = 0
        for hit in hits:
            key = _candidate_key(hit.get("provider", ""), hit.get("provider_id", ""), hit.get("title", ""))
            if key in existing_keys:
                continue
            existing_keys.add(key)

            candidate = ReviewExpansionCandidate(
                review_run_id=review_run.id,
                expansion_query_id=query_row.id,
                user_id=review_run.user_id,
                topic_id=review_run.topic_id,
                provider=hit.get("provider", ""),
                provider_id=hit.get("provider_id", ""),
                title=hit.get("title", ""),
                abstract=hit.get("abstract", ""),
                authors=hit.get("authors", ""),
                year=hit.get("year", ""),
                venue=hit.get("venue", ""),
                url=hit.get("url", ""),
                relevance_score=float(hit.get("relevance_score", 0.0) or 0.0),
                rationale=f"Matched expansion query: {query_row.query_text}",
                status="suggested",
            )
            db.add(candidate)
            db.flush()
            created.append(candidate)
            added_for_query += 1

        query_row.status = "searched"
        query_row.candidate_count = added_for_query
        db.add(query_row)

    db.commit()
    return created


def _upsert_paper(db: Session, *, hit: dict) -> Paper:
    provider = str(hit.get("provider") or "unknown")
    provider_id = str(hit.get("provider_id") or hit.get("title", "")[:64])

    paper = (
        db.query(Paper)
        .filter(Paper.provider == provider, Paper.provider_id == provider_id)
        .first()
    )
    if paper:
        return paper

    paper = Paper(
        provider=provider,
        provider_id=provider_id,
        title=str(hit.get("title") or ""),
        abstract=str(hit.get("abstract") or ""),
        year=str(hit.get("year") or ""),
        authors=str(hit.get("authors") or ""),
        url=str(hit.get("url") or ""),
        venue=str(hit.get("venue") or ""),
    )
    db.add(paper)
    db.flush()
    return paper


def approve_expansion_candidates(
    db: Session,
    *,
    review_run: ReviewRun,
    candidate_ids: list[int],
    max_approved_extra_papers: int = 5,
    add_to_reading_list: bool = True,
    extract_evidence: bool = True,
) -> tuple[list[ReviewExpansionCandidate], list[str]]:
    max_approved_extra_papers = max(
        1, min(max_approved_extra_papers, settings.review_hard_max_approved_extra_papers)
    )

    warnings: list[str] = []
    if len(candidate_ids) > max_approved_extra_papers:
        warnings.append(
            f"Only the first {max_approved_extra_papers} candidates were approved due to the limit."
        )
        candidate_ids = candidate_ids[:max_approved_extra_papers]

    topic = review_run.topic
    if not topic:
        raise ValueError("Topic not found for review run")

    if settings.review_expansion_auto_save_approved_papers:
        add_to_reading_list = True

    approved: list[ReviewExpansionCandidate] = []

    for cid in candidate_ids:
        candidate = (
            db.query(ReviewExpansionCandidate)
            .filter(
                ReviewExpansionCandidate.id == cid,
                ReviewExpansionCandidate.review_run_id == review_run.id,
                ReviewExpansionCandidate.user_id == review_run.user_id,
            )
            .first()
        )
        if not candidate:
            warnings.append(f"Candidate {cid} not found or not owned by this review run.")
            continue
        if candidate.status in {"approved", "added_to_review", "rejected"}:
            warnings.append(f"Candidate {cid} is already {candidate.status}.")
            continue

        hit = {
            "provider": candidate.provider,
            "provider_id": candidate.provider_id,
            "title": candidate.title,
            "abstract": candidate.abstract,
            "authors": candidate.authors,
            "year": candidate.year,
            "venue": candidate.venue,
            "url": candidate.url,
        }
        paper = _upsert_paper(db, hit=hit)

        item = None
        if add_to_reading_list or extract_evidence:
            item = (
                db.query(ReadingListItem)
                .filter(
                    ReadingListItem.user_id == review_run.user_id,
                    ReadingListItem.topic_id == review_run.topic_id,
                    ReadingListItem.paper_id == paper.id,
                )
                .first()
            )
            if not item:
                item = ReadingListItem(
                    user_id=review_run.user_id,
                    topic_id=review_run.topic_id,
                    paper_id=paper.id,
                    relevance_score=candidate.relevance_score,
                    relevance_summary=candidate.rationale or "Expansion candidate.",
                )
                db.add(item)
                db.flush()
            if add_to_reading_list:
                candidate.reading_list_item_id = item.id

        candidate.status = "approved"
        db.add(candidate)

        if extract_evidence and item:
            item.paper = paper
            evidence, _cached = extract_evidence_card(
                db,
                review_run=review_run,
                topic=topic,
                item=item,
                chunk_k=1,
                extraction_tier="short",
                enable_cache=True,
                force_refresh_evidence=False,
            )
            candidate.review_evidence_id = evidence.id
            candidate.status = "added_to_review"
            db.add(candidate)

            query_row = (
                db.query(ReviewExpansionQuery)
                .filter(ReviewExpansionQuery.id == candidate.expansion_query_id)
                .first()
            )
            if query_row:
                query_row.selected_count = int(query_row.selected_count or 0) + 1
                db.add(query_row)

        approved.append(candidate)

    review_run.evidence_count = (
        db.query(ReviewEvidence).filter(ReviewEvidence.review_run_id == review_run.id).count()
    )
    db.add(review_run)
    db.commit()

    return approved, warnings
