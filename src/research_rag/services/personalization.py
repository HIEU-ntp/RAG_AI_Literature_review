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
    search_run_id: int | None = None,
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
            search_run_id=search_run_id,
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


def get_topic_profile(db: Session, topic_id: int, user_id: int = None) -> dict:
    """Get topic profile from topic description + user's saved paper annotations.
    
    Annotation keywords are extracted from user's saved papers' notes/annotations
    to help improve next search accuracy.
    """
    topic = db.query(ResearchTopic).filter(ResearchTopic.id == topic_id).first()
    if not topic:
        return {"keywords": {}, "embedding": []}
    
    # Extract keywords from topic description using AI
    topic_keywords = extract_keywords_from_text(topic.description or "")
    
    # Extract keywords from user's annotations on saved papers (for better next search)
    if user_id:
        from ..models import ReadingListItem, Annotation
        annotations = (
            db.query(Annotation)
            .join(ReadingListItem)
            .filter(
                ReadingListItem.user_id == user_id,
                ReadingListItem.topic_id == topic_id,
                Annotation.note.isnot(None),
            )
            .all()
        )
        annotation_texts = [ann.note for ann in annotations if ann.note]
        if annotation_texts:
            annotation_keywords = extract_keywords_from_text(" ".join(annotation_texts))
            # Merge annotation keywords into topic keywords (with high weight)
            for kw, score in annotation_keywords.items():
                if kw in topic_keywords:
                    topic_keywords[kw] = max(topic_keywords[kw], score * 1.5)
                else:
                    topic_keywords[kw] = score * 1.5
    
    # Generate embedding from topic description
    topic_embedding = []
    try:
        topic_embedding = embed_text(topic.description or "")
    except Exception:
        pass
    
    return {
        "keywords": topic_keywords,
        "embedding": topic_embedding,
        "description": topic.description or ""
    }


def extract_keywords_from_text(text: str) -> dict[str, float]:
    """Extract keywords from text using AI."""
    if not text:
        return {}
    
    from ..clients.openai_client import get_openai_client, settings
    if not settings.openai_api_key:
        return {}
    
    try:
        client = get_openai_client()
        prompt = (
            "You are a keyword extraction assistant. "
            "Extract 10-15 important research keywords from the text. "
            "Return ONLY a JSON object with keyword as key and importance score (0-1) as value. "
            "Focus on: research topics, methods, technologies, concepts."
        )
        
        resp = client.chat.completions.create(
            model=settings.openai_chat_model,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": f"Text:\n{text}"},
            ],
            temperature=0.2,
        )
        
        content = (resp.choices[0].message.content or "").strip()
        # Remove markdown formatting
        if content.startswith("```"):
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
            content = content.strip()
            if content.endswith("```"):
                content = content[:-3].strip()
        
        import json
        keywords = json.loads(content)
        if isinstance(keywords, dict):
            return {k: float(v) for k, v in keywords.items() if isinstance(v, (int, float))}
    except Exception:
        pass
    
    return {}


def personalize_ranked_results(ranked: list[dict], topic_profile: dict, base_weight: float = 0.40, emb_weight: float = 0.15, kw_weight: float = 0.10, ai_kw_weight: float = 0.35, ai_extracted_keywords: list[str] = None) -> list[dict]:
    """Personalize ranked results using topic profile.
    
    Score calculation (scale 0-100):
    - base_score: from semantic search (normalized to 0-100) - 40%
    - embedding_score: cosine similarity between topic embedding and paper embedding (0-1) * 100 - 15%
    - keyword_score: matching keywords from topic description + annotation keywords (0-1) * 100 - 10%
    - AI extracted keywords boost: 35%
    
    final_score = base_weight * base_score + emb_weight * embedding_score + kw_weight * keyword_score + ai_kw_weight * ai_match_score
    
    Annotation keywords are added to topic_profile["keywords"] in get_topic_profile, 
    so they contribute to keyword_score (10%) and improve embedding similarity.
    """
    if not ranked:
        return ranked

    topic_keywords = topic_profile.get("keywords", {})
    topic_embedding = topic_profile.get("embedding", [])
    max_kw = max(topic_keywords.values(), default=1.0) if topic_keywords else 1.0

    # AI extracted keywords for boost (35% weight)
    ai_keywords_set = set()
    if ai_extracted_keywords:
        ai_keywords_set = {kw.strip().lower() for kw in ai_extracted_keywords if kw and kw.strip()}

    for item in ranked:
        # Base score from semantic search (normalize to 0-100)
        raw_base = float(item.get("relevance_score", 0.0))
        base_score = raw_base * 100  # Convert to 0-100 scale

        # Keyword matching score (includes topic description + annotation keywords)
        paper_text = f"{item.get('title', '')} {item.get('abstract', '')}".lower()
        tokens = _tokenize(paper_text)
        
        # Match individual tokens and multi-word phrases
        kw_hit = 0.0
        for kw, score in topic_keywords.items():
            kw_lower = kw.lower()
            if kw_lower in paper_text:
                kw_hit += score
            else:
                kw_tokens = kw_lower.split()
                if any(t in tokens for t in kw_tokens):
                    kw_hit += score * 0.5
        kw_score = (kw_hit / (max_kw * max(1, len(tokens)))) * 100 if tokens else 0.0

        # Embedding similarity score
        emb_score = 0.0
        if topic_embedding:
            try:
                doc_vec = embed_text(paper_text)
                emb_score = max(0.0, _cosine(topic_embedding, doc_vec)) * 100
            except Exception:
                emb_score = 0.0

        # AI extracted keywords boost score (35%)
        ai_match_score = 0.0
        if ai_keywords_set and paper_text:
            matched_count = 0
            for kw in ai_keywords_set:
                if kw in paper_text:
                    matched_count += 1
                else:
                    kw_parts = kw.split()
                    if any(t in tokens for t in kw_parts):
                        matched_count += 0.5
            ai_match_score = (matched_count / max(1, len(ai_keywords_set))) * 100

        # Calculate final score
        final_score = base_weight * base_score + emb_weight * emb_score + kw_weight * kw_score + ai_kw_weight * ai_match_score
        
        # Normalize to 0-100 (cap at 100)
        final_score = min(100.0, max(0.0, final_score))

        item["relevance_score"] = round(final_score, 2)
        item["score_breakdown"] = {
            "mode": "simple_live",
            "base_score": round(base_score, 2),
            "embedding_score": round(emb_score, 2),
            "keyword_score": round(kw_score, 2),
            "ai_keyword_score": round(ai_match_score, 2),
            "weights": {
                "base": base_weight,
                "embedding": emb_weight,
                "keyword": kw_weight,
                "ai_keyword": ai_kw_weight,
            },
        }

    ranked.sort(key=lambda x: float(x.get("relevance_score", 0.0)), reverse=True)
    return ranked