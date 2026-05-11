import json
import sys
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from .auth import create_access_token, hash_password, verify_password
from .db import Base, get_db, init_engine, get_engine
from .deps import get_current_user, require_admin
from .models import (
    Annotation,
    Paper,
    ReadingListItem,
    ResearchTopic,
    SearchLog,
    User,
    UserEvent,
    UserProfile,
)
from .clients.openai_client import extract_keywords
from .schemas import (
    AdminUserResponse,
    AdminUserUpdateRequest,
    AnnotationKeywordsResponse,
    AnnotationRequest,
    AnnotationResponse,
    AuthResponse,
    KeywordExtractRequest,
    KeywordExtractResponse,
    LiteratureReviewRequest,
    LiteratureReviewResponse,
    LoginRequest,
    MeResponse,
    PaperResult,
    ReadingItemResponse,
    RegisterRequest,
    SaveReadingRequest,
    ScoreBreakdown,
    SearchRequest,
    SearchResponse,
    TopicCreateRequest,
    TopicResponse,
    TopicUpdateReviewRequest,
    UserProfileResponse,
)
from .services.citations import to_apa, to_bibtex
from .services.literature_review import build_saved_paper_review
from .services.live_retrieval import live_rag_search
from .services.personalization import get_topic_profile
from .services.personalization import block_profile_keyword, load_user_profile, log_user_event, rebuild_user_profile
from .clients.openai_client import summarize_relevance
from .settings import settings

app = FastAPI(title=settings.app_name)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _ensure_user_profile_blocked_keywords_column() -> None:
    engine = get_engine()
    inspector = inspect(engine)
    if "user_profiles" not in inspector.get_table_names():
        return
    column_names = {column["name"] for column in inspector.get_columns("user_profiles")}
    if "blocked_keywords_json" in column_names:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE user_profiles ADD COLUMN blocked_keywords_json TEXT NOT NULL DEFAULT '[]'"))


@app.on_event("startup")
async def startup_event():
    """Initialize DB schema on first startup"""
    try:
        init_engine()
        Base.metadata.create_all(bind=get_engine())
        _ensure_user_profile_blocked_keywords_column()
    except Exception as e:
        print(f"Warning: DB initialization during startup: {e}")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/")
def root():
    """Root endpoint: redirect to API docs for quick access."""
    return RedirectResponse(url="/docs")


@app.get("/debug/python")
def debug_python() -> dict:
    return {"executable": sys.executable, "sys_path": sys.path}


@app.post("/auth/register", response_model=AuthResponse)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing:
        raise HTTPException(status_code=409, detail="Email already exists")

    is_first_user = db.query(User).count() == 0
    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        is_admin=is_first_user,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return AuthResponse(access_token=create_access_token(user.id))


@app.post("/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User is deactivated")

    return AuthResponse(access_token=create_access_token(user.id))


@app.get("/auth/me", response_model=MeResponse)
def auth_me(current_user: User = Depends(get_current_user)) -> MeResponse:
    return MeResponse(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        is_admin=current_user.is_admin,
        is_active=current_user.is_active,
    )


@app.get("/user-profile", response_model=UserProfileResponse)
def get_user_profile(
    topic_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> UserProfileResponse:
    try:
        user_profile = load_user_profile(db, current_user.id, topic_id)
    except Exception as e:
        print(f"Error loading user profile: {e}")
        user_profile = {"keywords": {}, "embedding": []}
    return UserProfileResponse(
        keywords=user_profile.get("keywords", {}),
        embedding=user_profile.get("embedding", []),
    )


@app.delete("/user-profile/keywords/{keyword}", response_model=UserProfileResponse)
def delete_user_profile_keyword(
    keyword: str,
    topic_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> UserProfileResponse:
    user_profile = block_profile_keyword(db, current_user.id, topic_id, keyword)
    db.commit()
    return UserProfileResponse(
        keywords=user_profile.get("keywords", {}),
        embedding=user_profile.get("embedding", []),
    )


@app.get("/admin/users", response_model=list[AdminUserResponse])
def admin_list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[AdminUserResponse]:
    users = db.query(User).order_by(User.created_at.desc()).all()
    out: list[AdminUserResponse] = []
    for user in users:
        topic_count = db.query(ResearchTopic).filter(ResearchTopic.user_id == user.id).count()
        reading_item_count = db.query(ReadingListItem).filter(ReadingListItem.user_id == user.id).count()
        out.append(
            AdminUserResponse(
                id=user.id,
                email=user.email,
                full_name=user.full_name,
                is_admin=user.is_admin,
                is_active=user.is_active,
                created_at=user.created_at,
                topic_count=topic_count,
                reading_item_count=reading_item_count,
            )
        )
    return out


@app.patch("/admin/users/{user_id}", response_model=AdminUserResponse)
def admin_update_user(
    user_id: int,
    payload: AdminUserUpdateRequest,
    db: Session = Depends(get_db),
    current_admin: User = Depends(require_admin),
) -> AdminUserResponse:
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if payload.full_name is not None:
        user.full_name = payload.full_name

    if payload.is_admin is not None and payload.is_admin != user.is_admin:
        if user.id == current_admin.id and not payload.is_admin:
            admin_count = db.query(User).filter(User.is_admin.is_(True), User.is_active.is_(True)).count()
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="Cannot remove the last active admin")
        user.is_admin = payload.is_admin

    if payload.is_active is not None and payload.is_active != user.is_active:
        if user.id == current_admin.id and not payload.is_active:
            raise HTTPException(status_code=400, detail="Admin cannot deactivate own account")
        if user.is_admin and not payload.is_active:
            admin_count = db.query(User).filter(User.is_admin.is_(True), User.is_active.is_(True)).count()
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="Cannot deactivate the last active admin")
        user.is_active = payload.is_active

    db.commit()
    db.refresh(user)

    topic_count = db.query(ResearchTopic).filter(ResearchTopic.user_id == user.id).count()
    reading_item_count = db.query(ReadingListItem).filter(ReadingListItem.user_id == user.id).count()
    return AdminUserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_admin=user.is_admin,
        is_active=user.is_active,
        created_at=user.created_at,
        topic_count=topic_count,
        reading_item_count=reading_item_count,
    )


@app.delete("/admin/users/{user_id}")
def admin_delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_admin: User = Depends(require_admin),
) -> dict:
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.id == current_admin.id:
        raise HTTPException(status_code=400, detail="Admin cannot delete own account")

    if user.is_admin and user.is_active:
        active_admin_count = (
            db.query(User)
            .filter(User.is_admin.is_(True), User.is_active.is_(True))
            .count()
        )
        if active_admin_count <= 1:
            raise HTTPException(status_code=400, detail="Cannot delete the last active admin")

    reading_item_ids = [
        rid
        for (rid,) in db.query(ReadingListItem.id)
        .filter(ReadingListItem.user_id == user.id)
        .all()
    ]
    if reading_item_ids:
        db.query(Annotation).filter(
            Annotation.reading_list_item_id.in_(reading_item_ids)
        ).delete(synchronize_session=False)

    topic_ids = [
        tid for (tid,) in db.query(ResearchTopic.id).filter(ResearchTopic.user_id == user.id).all()
    ]
    if topic_ids:
        db.query(SearchLog).filter(SearchLog.topic_id.in_(topic_ids)).delete(
            synchronize_session=False
        )

    db.query(ReadingListItem).filter(ReadingListItem.user_id == user.id).delete(
        synchronize_session=False
    )
    db.query(ResearchTopic).filter(ResearchTopic.user_id == user.id).delete(
        synchronize_session=False
    )
    db.query(UserEvent).filter(UserEvent.user_id == user.id).delete(
        synchronize_session=False
    )
    db.query(UserProfile).filter(UserProfile.user_id == user.id).delete(
        synchronize_session=False
    )

    removed_email = user.email
    db.delete(user)
    db.commit()

    return {"status": "deleted", "user_id": user_id, "email": removed_email}


@app.post("/topics", response_model=TopicResponse)
def create_topic(
    payload: TopicCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TopicResponse:
    topic = ResearchTopic(
        user_id=current_user.id,
        title=payload.title,
        description=payload.description,
    )
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return TopicResponse(id=topic.id, title=topic.title, description=topic.description, review=topic.review or "")

@app.get("/public/debug/db")
def public_debug(db: Session = Depends(get_db)):
    return {"status": "ok"}


@app.post("/admin/cleanup")
def cleanup_old_data(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    from sqlalchemy import text
    
    # Delete all data except current user
    db.execute(text("DELETE FROM user_events WHERE topic_id IN (SELECT id FROM research_topics WHERE user_id != :uid)"), {"uid": current_user.id})
    db.execute(text("DELETE FROM user_profiles WHERE topic_id IN (SELECT id FROM research_topics WHERE user_id != :uid)"), {"uid": current_user.id})
    db.execute(text("DELETE FROM annotations WHERE reading_list_item_id IN (SELECT id FROM reading_list_items WHERE user_id != :uid)"), {"uid": current_user.id})
    db.execute(text("DELETE FROM reading_list_items WHERE user_id != :uid"), {"uid": current_user.id})
    db.execute(text("DELETE FROM search_logs WHERE topic_id IN (SELECT id FROM research_topics WHERE user_id != :uid)"), {"uid": current_user.id})
    db.execute(text("DELETE FROM research_topics WHERE user_id != :uid"), {"uid": current_user.id})
    db.execute(text("DELETE FROM users WHERE id != :uid"), {"uid": current_user.id})
    db.commit()
    
    return {"status": "cleaned"}


@app.get("/debug/topics")
def debug_topics(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    import logging
    logging.info(f"DEBUG: user_id={current_user.id}, email={current_user.email}")
    all_topics = db.query(ResearchTopic).all()
    logging.info(f"DEBUG: all topics count={len(all_topics)}")
    user_topics = db.query(ResearchTopic).filter(ResearchTopic.user_id == current_user.id).all()
    logging.info(f"DEBUG: user topics count={len(user_topics)}")
    return {
        "all_topics_count": len(all_topics),
        "all_topics": [{"id": t.id, "user_id": t.user_id, "title": t.title} for t in all_topics],
        "user_topics_count": len(user_topics),
        "current_user_id": current_user.id,
        "current_user_email": current_user.email,
    }


@app.get("/topics", response_model=list[TopicResponse])
def list_topics(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[TopicResponse]:
    import logging
    logging.info(f"list_topics: user_id={current_user.id}, email={current_user.email}")
    topics = (
        db.query(ResearchTopic)
        .filter(ResearchTopic.user_id == current_user.id)
        .order_by(ResearchTopic.created_at.desc())
        .all()
    )
    logging.info(f"Found {len(topics)} topics for user {current_user.id}")
    return [
        TopicResponse(id=t.id, title=t.title, description=t.description, review=t.review or "") for t in topics
    ]


@app.put("/topics/{topic_id}", response_model=TopicResponse)
def update_topic(
    topic_id: int,
    payload: TopicCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TopicResponse:
    topic = (
        db.query(ResearchTopic)
        .filter(
            ResearchTopic.id == topic_id,
            ResearchTopic.user_id == current_user.id,
        )
        .first()
    )
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    
    topic.title = payload.title
    topic.description = payload.description
    db.commit()
    db.refresh(topic)
    return TopicResponse(id=topic.id, title=topic.title, description=topic.description, review=topic.review or "")


@app.delete("/topics/{topic_id}")
def delete_topic(
    topic_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    topic = (
        db.query(ResearchTopic)
        .filter(
            ResearchTopic.id == topic_id,
            ResearchTopic.user_id == current_user.id,
        )
        .first()
    )
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    
    # Delete related records first
    reading_item_ids = [
        rid
        for (rid,) in db.query(ReadingListItem.id)
        .filter(ReadingListItem.topic_id == topic_id)
        .all()
    ]
    if reading_item_ids:
        db.query(Annotation).filter(
            Annotation.reading_list_item_id.in_(reading_item_ids)
        ).delete(synchronize_session=False)
    
    db.query(ReadingListItem).filter(ReadingListItem.topic_id == topic_id).delete(
        synchronize_session=False
    )
    db.query(SearchLog).filter(SearchLog.topic_id == topic_id).delete(
        synchronize_session=False
    )
    db.query(UserEvent).filter(UserEvent.topic_id == topic_id).delete(
        synchronize_session=False
    )
    # Skip user_profiles deletion - table might not have topic_id column
    # The records will remain but won't block topic deletion
    
    # Then delete the topic
    db.delete(topic)
    db.commit()
    return {"status": "deleted", "topic_id": topic_id}


@app.post("/extract-keywords", response_model=KeywordExtractResponse)
def extract_keywords_endpoint(
    payload: KeywordExtractRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> KeywordExtractResponse:
    keywords = extract_keywords(payload.query)
    return KeywordExtractResponse(keywords=keywords)


@app.post("/search", response_model=SearchResponse)
def search_topic(
    payload: SearchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SearchResponse:
    topic = (
        db.query(ResearchTopic)
        .filter(
            ResearchTopic.id == payload.topic_id,
            ResearchTopic.user_id == current_user.id,
        )
        .first()
    )
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    db.add(SearchLog(topic_id=topic.id, query=payload.query))
    log_user_event(
        db,
        user_id=current_user.id,
        topic_id=topic.id,
        event_type="search",
        query=payload.query,
    )

    db.commit()

    # Only rebuild user profile from user's saved papers and annotations, NOT from AI extracted keywords
    rebuild_user_profile(db, current_user.id, topic.id)
    db.commit()
    
    # Get topic profile for scoring (includes annotation keywords from saved papers)
    topic_profile = get_topic_profile(db, topic.id, current_user.id) if payload.use_personalization else {"keywords": {}, "embedding": []}
    
    # Add AI extracted keywords to topic profile for scoring (35% weight)
    if payload.ai_extracted_keywords:
        topic_profile["ai_extracted_keywords"] = payload.ai_extracted_keywords
    
    # Apply excluded keywords to topic profile
    if payload.excluded_keywords:
        excluded = {keyword.strip().lower() for keyword in payload.excluded_keywords if keyword and keyword.strip()}
        if excluded:
            topic_profile = {
                "keywords": {
                    keyword: weight
                    for keyword, weight in (topic_profile.get("keywords") or {}).items()
                    if keyword.strip().lower() not in excluded
                },
                "embedding": topic_profile.get("embedding") or [],
            }

    results = live_rag_search(
        query=payload.query,
        topic_description=topic.description,
        top_k=payload.top_k,
        topic_profile=topic_profile,
        user_id=current_user.id,
        topic_id=topic.id,
    )

    # Build response with safe defaults for optional fields
    paper_results = []
    for item in results:
        paper_results.append(
            PaperResult(
                provider=item.get("provider", ""),
                provider_id=item.get("provider_id", ""),
                title=item.get("title", ""),
                abstract=item.get("abstract", ""),
                year=item.get("year", ""),
                authors=item.get("authors", ""),
                url=item.get("url", ""),
                venue=item.get("venue", ""),
                relevance_score=item.get("relevance_score", 0.0),
                relevance_summary="",  # Removed from search, only computed on save
                citation_bibtex=item.get("citation_bibtex", ""),
                matched_chunk=item.get("matched_chunk", ""),
                matched_chunk_count=int(item.get("matched_chunk_count", 0) or 0),
                score_breakdown=item.get("score_breakdown", {}),
            )
        )
    return SearchResponse(query=payload.query, results=paper_results)


@app.post("/reading-list/save", response_model=ReadingItemResponse)
def save_to_reading_list(
    payload: SaveReadingRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReadingItemResponse:
    topic = (
        db.query(ResearchTopic)
        .filter(
            ResearchTopic.id == payload.topic_id,
            ResearchTopic.user_id == current_user.id,
        )
        .first()
    )
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    paper = (
        db.query(Paper)
        .filter(
            Paper.provider == payload.provider,
            Paper.provider_id == payload.provider_id,
        )
        .first()
    )
    if not paper:
        bib = payload.citation_bibtex or to_bibtex(
            title=payload.title,
            authors=payload.authors,
            year=payload.year,
            url=payload.url,
            key=f"{payload.provider}_{payload.provider_id}",
        )
        paper = Paper(
            provider=payload.provider,
            provider_id=payload.provider_id,
            title=payload.title,
            abstract=payload.abstract,
            year=payload.year,
            authors=payload.authors,
            url=payload.url,
            venue=payload.venue,
            citation_bibtex=bib,
        )
        db.add(paper)
        db.flush()

    # Compute relevance summary if not provided
    relevance_summary = payload.relevance_summary
    if not relevance_summary:
        try:
            relevance_summary = summarize_relevance(
                topic_description=topic.description,
                paper_title=payload.title,
                paper_abstract=payload.abstract,
            )
        except Exception:
            relevance_summary = ""

    existing = (
        db.query(ReadingListItem)
        .filter(
            ReadingListItem.user_id == current_user.id,
            ReadingListItem.topic_id == payload.topic_id,
            ReadingListItem.paper_id == paper.id,
        )
        .first()
    )
    if existing:
        item = existing
    else:
        item = ReadingListItem(
            user_id=current_user.id,
            topic_id=payload.topic_id,
            paper_id=paper.id,
            relevance_score=payload.relevance_score,
            relevance_summary=relevance_summary,
        )
        db.add(item)

    log_user_event(
        db,
        user_id=current_user.id,
        topic_id=payload.topic_id,
        provider=payload.provider,
        provider_id=payload.provider_id,
        event_type="save",
    )

    db.commit()
    rebuild_user_profile(db, current_user.id, payload.topic_id)
    db.commit()
    db.refresh(item)
    db.refresh(paper)

    return ReadingItemResponse(
        id=item.id,
        topic_id=item.topic_id,
        relevance_score=item.relevance_score,
        relevance_summary=item.relevance_summary,
        title=paper.title,
        authors=paper.authors,
        year=paper.year,
        venue=paper.venue,
        url=paper.url,
        citation_bibtex=paper.citation_bibtex,
        annotations=[],
    )


@app.get("/reading-list", response_model=list[ReadingItemResponse])
def list_reading_items(
    topic_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ReadingItemResponse]:
    items = (
        db.query(ReadingListItem)
        .filter(
            ReadingListItem.user_id == current_user.id,
            ReadingListItem.topic_id == topic_id,
        )
        .order_by(ReadingListItem.created_at.desc())
        .all()
    )

    out = []
    for item in items:
        paper = item.paper
        annotations = [
            AnnotationResponse(id=a.id, note=a.note, created_at=a.created_at)
            for a in item.annotations
        ]
        out.append(
            ReadingItemResponse(
                id=item.id,
                topic_id=item.topic_id,
                relevance_score=item.relevance_score,
                relevance_summary=item.relevance_summary,
                title=paper.title,
                abstract=paper.abstract or "",
                authors=paper.authors,
                year=paper.year,
                venue=paper.venue,
                url=paper.url,
                citation_bibtex=paper.citation_bibtex,
                annotations=annotations,
            )
        )
    return out


@app.post("/reading-list/{item_id}/annotations", response_model=AnnotationResponse)
def add_annotation(
    item_id: int,
    payload: AnnotationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnnotationResponse:
    item = (
        db.query(ReadingListItem)
        .filter(
            ReadingListItem.id == item_id,
            ReadingListItem.user_id == current_user.id,
        )
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Reading item not found")

    ann = Annotation(reading_list_item_id=item.id, note=payload.note)
    db.add(ann)
    log_user_event(
        db,
        user_id=current_user.id,
        topic_id=item.topic_id,
        provider=item.paper.provider,
        provider_id=item.paper.provider_id,
        event_type="annotation",
    )
    db.commit()
    rebuild_user_profile(db, current_user.id, item.topic_id)
    db.commit()
    db.refresh(ann)
    return AnnotationResponse(id=ann.id, note=ann.note, created_at=ann.created_at)


@app.get("/annotation-keywords", response_model=AnnotationKeywordsResponse)
def get_annotation_keywords(
    topic_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnnotationKeywordsResponse:
    annotations = (
        db.query(Annotation)
        .join(ReadingListItem)
        .filter(
            ReadingListItem.user_id == current_user.id,
            ReadingListItem.topic_id == topic_id,
        )
        .all()
    )
    
    annotation_texts = [ann.note for ann in annotations if ann.note]
    if not annotation_texts:
        return AnnotationKeywordsResponse(keywords=[])
    
    keywords = extract_keywords(" ".join(annotation_texts), top_k=10)
    return AnnotationKeywordsResponse(keywords=keywords)


@app.get("/reading-list/export")
def export_citations(
    topic_id: int = Query(...),
    format: str = Query("bibtex", pattern="^(bibtex|apa)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    items = (
        db.query(ReadingListItem)
        .filter(
            ReadingListItem.user_id == current_user.id,
            ReadingListItem.topic_id == topic_id,
        )
        .all()
    )

    lines: list[str] = []
    for item in items:
        paper = item.paper
        if format == "bibtex":
            lines.append(paper.citation_bibtex)
        else:
            lines.append(
                to_apa(
                    title=paper.title,
                    authors=paper.authors,
                    year=paper.year,
                    venue=paper.venue,
                    url=paper.url,
                )
            )
    log_user_event(
        db,
        user_id=current_user.id,
        topic_id=topic_id,
        event_type="export",
    )
    db.commit()
    return {"format": format, "content": "\n\n".join(lines)}


@app.post("/literature-review", response_model=LiteratureReviewResponse)
def literature_review(
    payload: LiteratureReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> LiteratureReviewResponse:
    topic = db.query(ResearchTopic).filter(
        ResearchTopic.id == payload.topic_id,
        ResearchTopic.user_id == current_user.id
    ).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    
    try:
        result = build_saved_paper_review(db, payload.topic_id, current_user.id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No saved papers for this topic")

    # Save review to topic
    topic.review = result["review"]
    db.commit()
    
    return LiteratureReviewResponse(
        topic_id=result["topic_id"],
        topic_title=result["topic_title"],
        paper_count=result["paper_count"],
        review=result["review"],
        cached=result.get("cached", False),
    )


@app.put("/topics/{topic_id}/review", response_model=TopicResponse)
def update_topic_review(
    topic_id: int,
    payload: TopicUpdateReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TopicResponse:
    topic = db.query(ResearchTopic).filter(
        ResearchTopic.id == topic_id,
        ResearchTopic.user_id == current_user.id
    ).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    
    # AI enhances the user's review
    if payload.review:
        from .clients.openai_client import enhance_review
        try:
            enhanced = enhance_review(topic.title, topic.description, payload.review)
            if enhanced:
                topic.review = enhanced
            else:
                topic.review = payload.review
        except Exception:
            topic.review = payload.review
    else:
        topic.review = ""
    
    db.commit()
    db.refresh(topic)
    return TopicResponse(id=topic.id, title=topic.title, description=topic.description, review=topic.review or "")
