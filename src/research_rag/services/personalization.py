from __future__ import annotations

import json
import math
import re
from collections import defaultdict

from sqlalchemy.orm import Session

from ..clients.openai_client import embed_text
from ..models import Paper, ReadingListItem, ResearchTopic, SearchLog, UserEvent, UserProfile

TOKEN_RE = re.compile(r"[a-zA-Z0-9]{3,}")

EVENT_WEIGHT = {
    "search": 1.0,
    "save": 3.0,
    "annotation": 4.0,
    "export": 2.0,
}


def _tokenize(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text or "")]


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _normalize_keyword(keyword: str) -> str:
    return keyword.strip().lower()


def _load_json_list(raw_value: str | None) -> list[str]:
    try:
        value = json.loads(raw_value or "[]")
    except Exception:
        return []
    if not isinstance(value, list):
        return []
    return [str(item).strip().lower() for item in value if str(item).strip()]


def _blocked_keywords(profile: UserProfile | None) -> set[str]:
    if not profile:
        return set()
    return set(_load_json_list(profile.blocked_keywords_json))


def log_user_event(
    db: Session,
    *,
    user_id: int,
    topic_id: int | None,
    event_type: str,
    provider: str = "",
    provider_id: str = "",
    query: str = "",
) -> None:
    weight = EVENT_WEIGHT.get(event_type, 1.0)
    db.add(
        UserEvent(
            user_id=user_id,
            topic_id=topic_id,
            provider=provider,
            provider_id=provider_id,
            event_type=event_type,
            weight=weight,
            query=query,
        )
    )


def rebuild_user_profile(db: Session, user_id: int, topic_id: int) -> dict:
    """Rebuild user profile for a specific topic from search history, saves, and annotations."""
    keyword_scores = defaultdict(float)
    profile = db.query(UserProfile).filter(
        UserProfile.user_id == user_id,
        UserProfile.topic_id == topic_id
    ).first()
    blocked_keywords = _blocked_keywords(profile)

    # Get searches for this specific topic only
    searches = (
        db.query(SearchLog)
        .filter(SearchLog.topic_id == topic_id)
        .order_by(SearchLog.created_at.desc())
        .limit(200)
        .all()
    )
    for s in searches:
        for tok in _tokenize(s.query):
            keyword_scores[tok] += EVENT_WEIGHT["search"]

    # Get reading list items for this specific topic only
    items = (
        db.query(ReadingListItem, Paper)
        .join(Paper, ReadingListItem.paper_id == Paper.id)
        .filter(ReadingListItem.user_id == user_id, ReadingListItem.topic_id == topic_id)
        .order_by(ReadingListItem.created_at.desc())
        .limit(100)
        .all()
    )

    weighted_vectors: list[tuple[list[float], float]] = []
    for item, paper in items:
        weight = EVENT_WEIGHT["save"] + max(item.relevance_score, 0.0)
        text = f"{paper.title}\n\n{paper.abstract}"
        for tok in _tokenize(f"{paper.title} {paper.abstract}"):
            keyword_scores[tok] += weight
        try:
            vec = embed_text(text)
            weighted_vectors.append((vec, weight))
        except Exception:
            continue

    profile_embedding: list[float] = []
    if weighted_vectors:
        total_w = sum(w for _, w in weighted_vectors)
        if total_w > 0:
            dim = len(weighted_vectors[0][0])
            agg = [0.0] * dim
            for vec, w in weighted_vectors:
                if len(vec) != dim:
                    continue
                for i in range(dim):
                    agg[i] += vec[i] * w
            profile_embedding = [v / total_w for v in agg]

    for keyword in blocked_keywords:
        keyword_scores.pop(keyword, None)

    top_keywords = sorted(keyword_scores.items(), key=lambda x: x[1], reverse=True)[:50]
    keyword_profile = {k: float(v) for k, v in top_keywords}

    if not profile:
        profile = UserProfile(user_id=user_id, topic_id=topic_id)
        db.add(profile)

    profile.keyword_profile_json = json.dumps(keyword_profile)
    profile.embedding_profile_json = json.dumps(profile_embedding)
    db.flush()

    return {
        "keywords": keyword_profile,
        "embedding": profile_embedding,
    }


def load_user_profile(db: Session, user_id: int, topic_id: int) -> dict:
    profile = db.query(UserProfile).filter(
        UserProfile.user_id == user_id,
        UserProfile.topic_id == topic_id
    ).first()
    if not profile:
        return {"keywords": {}, "embedding": []}
    try:
        keywords = json.loads(profile.keyword_profile_json or "{}")
    except Exception:
        keywords = {}
    blocked_keywords = _blocked_keywords(profile)
    try:
        embedding = json.loads(profile.embedding_profile_json or "[]")
    except Exception:
        embedding = []
    return {
        "keywords": {
            keyword: weight
            for keyword, weight in keywords.items()
            if isinstance(keywords, dict) and _normalize_keyword(keyword) not in blocked_keywords
        } if isinstance(keywords, dict) else {},
        "embedding": embedding if isinstance(embedding, list) else [],
    }


def block_profile_keyword(db: Session, user_id: int, topic_id: int, keyword: str) -> dict:
    profile = db.query(UserProfile).filter(
        UserProfile.user_id == user_id,
        UserProfile.topic_id == topic_id
    ).first()
    if not profile:
        profile = UserProfile(user_id=user_id, topic_id=topic_id)
        db.add(profile)
        db.flush()

    blocked_keywords = _blocked_keywords(profile)
    normalized = _normalize_keyword(keyword)
    if normalized:
        blocked_keywords.add(normalized)
    profile.blocked_keywords_json = json.dumps(sorted(blocked_keywords))
    db.flush()
    return rebuild_user_profile(db, user_id, topic_id)


def personalize_ranked_results(ranked: list[dict], profile: dict) -> list[dict]:
    if not ranked:
        return ranked

    keyword_profile = profile.get("keywords") or {}
    profile_embedding = profile.get("embedding") or []
    max_kw = max(keyword_profile.values(), default=1.0)

    for item in ranked:
        base_score = float(item.get("relevance_score", 0.0))

        tokens = _tokenize(f"{item.get('title', '')} {item.get('abstract', '')}")
        kw_hit = sum(float(keyword_profile.get(t, 0.0)) for t in tokens)
        kw_score = (kw_hit / (max_kw * max(1, len(tokens)))) if tokens else 0.0

        emb_score = 0.0
        if profile_embedding:
            try:
                doc_vec = embed_text(f"{item.get('title', '')}\n\n{item.get('abstract', '')}")
                emb_score = max(0.0, _cosine(profile_embedding, doc_vec))
            except Exception:
                emb_score = 0.0

        final_score = 0.65 * base_score + 0.2 * emb_score + 0.15 * kw_score
        item["relevance_score"] = float(final_score)

    ranked.sort(key=lambda x: float(x.get("relevance_score", 0.0)), reverse=True)
    return ranked