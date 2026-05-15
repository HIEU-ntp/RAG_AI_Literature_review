from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..models import ReadingListItem, ReviewEvidence, ReviewEvidenceCache, ReviewRun


def find_cached_evidence(
    db: Session,
    *,
    user_id: int,
    paper_id: int | None,
    source_hash: str,
    prompt_version: str,
    extraction_tier: str,
) -> ReviewEvidenceCache | None:
    if not paper_id:
        return None

    return (
        db.query(ReviewEvidenceCache)
        .filter(
            ReviewEvidenceCache.user_id == user_id,
            ReviewEvidenceCache.paper_id == paper_id,
            ReviewEvidenceCache.source_hash == source_hash,
            ReviewEvidenceCache.prompt_version == prompt_version,
            ReviewEvidenceCache.extraction_tier == extraction_tier,
        )
        .order_by(ReviewEvidenceCache.created_at.desc())
        .first()
    )


def save_evidence_to_cache(
    db: Session,
    *,
    review_run: ReviewRun,
    item: ReadingListItem,
    source_hash: str,
    prompt_version: str,
    extraction_tier: str,
    evidence_json: str,
    source_chunks_json: str,
    warnings_json: str,
    confidence: float,
) -> ReviewEvidenceCache:
    existing = find_cached_evidence(
        db,
        user_id=review_run.user_id,
        paper_id=item.paper_id,
        source_hash=source_hash,
        prompt_version=prompt_version,
        extraction_tier=extraction_tier,
    )
    if existing:
        existing.evidence_json = evidence_json
        existing.source_chunks_json = source_chunks_json
        existing.warnings_json = warnings_json
        existing.confidence = confidence
        existing.topic_id = review_run.topic_id
        existing.reading_list_item_id = item.id
        db.add(existing)
        db.flush()
        return existing

    paper = item.paper
    cache = ReviewEvidenceCache(
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        paper_id=item.paper_id,
        reading_list_item_id=item.id,
        source_hash=source_hash,
        prompt_version=prompt_version,
        extraction_tier=extraction_tier,
        title=paper.title if paper else "",
        year=paper.year if paper else "",
        authors=paper.authors if paper else "",
        venue=paper.venue if paper else "",
        evidence_json=evidence_json,
        source_chunks_json=source_chunks_json,
        warnings_json=warnings_json,
        confidence=confidence,
        hit_count=0,
        created_at=datetime.utcnow(),
    )
    db.add(cache)
    db.flush()
    return cache


def create_review_evidence_from_cache(
    db: Session,
    *,
    review_run: ReviewRun,
    item: ReadingListItem,
    cache: ReviewEvidenceCache,
) -> ReviewEvidence:
    cache.hit_count = int(cache.hit_count or 0) + 1
    cache.last_used_at = datetime.utcnow()
    db.add(cache)

    evidence = ReviewEvidence(
        review_run_id=review_run.id,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        reading_list_item_id=item.id,
        paper_id=item.paper_id,
        prompt_version=cache.prompt_version,
        source_hash=cache.source_hash,
        title=cache.title,
        year=cache.year,
        authors=cache.authors,
        venue=cache.venue,
        evidence_json=cache.evidence_json,
        source_chunks_json=cache.source_chunks_json,
        warnings_json=cache.warnings_json,
        confidence=cache.confidence,
    )
    db.add(evidence)
    db.flush()
    return evidence
