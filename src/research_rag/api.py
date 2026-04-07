from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from .auth import create_access_token, hash_password, verify_password
from .db import Base, engine, get_db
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
from .schemas import (
    AdminUserResponse,
    AdminUserUpdateRequest,
    AnnotationRequest,
    AnnotationResponse,
    AuthResponse,
    LoginRequest,
    MeResponse,
    PaperResult,
    ReadingItemResponse,
    RegisterRequest,
    SaveReadingRequest,
    SearchRequest,
    SearchResponse,
    TopicCreateRequest,
    TopicResponse,
)
from .services.citations import to_apa, to_bibtex
from .services.personalization import load_user_profile, log_user_event, rebuild_user_profile
from .services.retrieval import rag_search
from .settings import settings

Base.metadata.create_all(bind=engine)

app = FastAPI(title=settings.app_name)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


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
    return TopicResponse(id=topic.id, title=topic.title, description=topic.description)


@app.get("/topics", response_model=list[TopicResponse])
def list_topics(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[TopicResponse]:
    topics = (
        db.query(ResearchTopic)
        .filter(ResearchTopic.user_id == current_user.id)
        .order_by(ResearchTopic.created_at.desc())
        .all()
    )
    return [
        TopicResponse(id=t.id, title=t.title, description=t.description) for t in topics
    ]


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

    rebuild_user_profile(db, current_user.id)
    db.commit()
    user_profile = load_user_profile(db, current_user.id)

    results = rag_search(
        query=payload.query,
        topic_description=topic.description,
        top_k=payload.top_k,
        user_profile=user_profile,
    )

    paper_results = [PaperResult(**item) for item in results]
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
            relevance_summary=payload.relevance_summary,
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
    rebuild_user_profile(db, current_user.id)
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
    rebuild_user_profile(db, current_user.id)
    db.commit()
    db.refresh(ann)
    return AnnotationResponse(id=ann.id, note=ann.note, created_at=ann.created_at)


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
