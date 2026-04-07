from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from .auth import create_access_token, hash_password, verify_password
from .db import Base, engine, get_db
from .deps import get_current_user
from .models import Annotation, Paper, ReadingListItem, ResearchTopic, SearchLog, User
from .schemas import (
    AnnotationRequest,
    AnnotationResponse,
    AuthResponse,
    LoginRequest,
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

    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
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

    return AuthResponse(access_token=create_access_token(user.id))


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
    db.commit()

    results = rag_search(
        query=payload.query,
        topic_description=topic.description,
        top_k=payload.top_k,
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
    return {"format": format, "content": "\n\n".join(lines)}
