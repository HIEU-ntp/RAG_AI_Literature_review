import json
import os
import sys
import time
from datetime import datetime
from fastapi import Depends, FastAPI, HTTPException, Query, UploadFile, File
from pydantic import ValidationError
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session, joinedload

from .auth import create_access_token, hash_password, verify_password
from .db import Base, get_db, init_engine, get_engine
from .deps import get_current_user, require_admin
from .models import (
    Annotation,
    LLMTrace,
    Paper,
    PaperContext,
    QueryPlanLog,
    QueryVariantTrace,
    ReadingListItem,
    ResearchTopic,
    ReviewEvaluationRun,
    ReviewEvidence,
    ReviewEvidenceCache,
    ReviewExpansionCandidate,
    ReviewExpansionQuery,
    ReviewGap,
    ReviewHumanFeedback,
    ReviewMetric,
    ReviewRun,
    ReviewSectionDraft,
    SearchLog,
    SearchResultLog,
    SearchRun,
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
    LiteratureReviewV2Request,
    LiteratureReviewV2Response,
    LLMTraceResponse,
    LoginRequest,
    MeResponse,
    PaperContextResponse,
    PaperProfile,
    PaperResult,
    QueryPlan,
    QueryPlanRequest,
    QueryPlanResponse,
    QueryVariantTraceResponse,
    ReadingItemResponse,
    RegisterRequest,
    ReviewBudgetConfig,
    ReviewExpansionApprovalRequest,
    ReviewExpansionApprovalResponse,
    ReviewExpansionCandidateResponse,
    ReviewExpansionQueryResponse,
    ReviewExpansionSearchRequest,
    ReviewExpansionSearchResponse,
    ReviewEvaluationRequest,
    ReviewEvaluationResponse,
    ReviewEvaluationSummaryResponse,
    ReviewRunCompareResponse,
    ReviewGapDetectionRequest,
    ReviewHumanFeedbackRequest,
    ReviewHumanFeedbackResponse,
    ReviewMetricResponse,
    ReviewGapDetectionResponse,
    ReviewGapResponse,
    ReviewGenerateFromPlanRequest,
    ReviewLLMTraceResponse,
    ReviewPlanRefreshAfterExpansionRequest,
    ReviewPlanRefreshAfterExpansionResponse,
    ReviewPlanApprovalRequest,
    ReviewPlanApprovalResponse,
    ReviewPlanPrepareRequest,
    ReviewPlanPrepareResponse,
    ReviewRunDetailResponse,
    ReviewRunListResponse,
    ReviewRunSummaryResponse,
    SaveReadingRequest,
    ScoreBreakdown,
    SearchRequest,
    SearchResponse,
    SearchResultLogResponse,
    SearchRunDetailResponse,
    SearchRunSummaryResponse,
    TopicCreateRequest,
    TopicResponse,
    TopicUpdateReviewRequest,
    UserProfileResponse,
)
from .services.citations import to_apa, to_bibtex
from .services.literature_review import build_saved_paper_review
from .services.literature_review_v2 import (
    build_evidence_first_review,
    generate_review_from_approved_plan,
    prepare_evidence_first_review_plan,
)
from .services.review_gap_detection import detect_review_gaps
from .services.review_expansion import generate_expansion_queries
from .services.review_expansion_search import (
    approve_expansion_candidates,
    search_expansion_candidates,
)
from .services.review_evaluation import (
    compare_review_runs,
    evaluate_review_run,
    export_review_evaluation_bundle,
)
from .services.review_feedback import save_review_feedback, serialize_review_feedback
from .services.review_llm_judge import judge_review_quality
from .services.review_plan_workflow import approve_review_plan, refresh_plan_after_expansion
from .services.review_serialization import (
    serialize_llm_trace,
    serialize_review_expansion_candidate,
    serialize_review_expansion_query,
    serialize_review_gap,
    serialize_review_run_detail,
    serialize_review_run_summary,
)
from .services.live_retrieval import live_rag_search
from .services.multi_query_retrieval import planned_multi_query_search, hybrid_planned_search
from .services.paper_context import extract_pdf_text_from_upload, validate_pdf_file
from .services.personalization import (
    block_profile_keyword,
    get_topic_profile,
    load_user_profile,
    log_user_event,
    rebuild_user_profile,
)
from .services.search_scoring import contains_excluded_terms
from .services.query_planning import build_fallback_query_plan, build_query_plan, extract_paper_profile
from .services.search_tracing import (
    create_search_run,
    finish_search_run,
    log_llm_trace,
    log_search_results,
    log_variant_trace,
)
from .services.review_utils import safe_json_loads
from .clients.openai_client import summarize_relevance
from .settings import settings

app = FastAPI(title=settings.app_name)


def _validate_review_budget_payload(budget: ReviewBudgetConfig) -> None:
    if budget.max_papers is not None and budget.max_papers > settings.review_hard_max_papers:
        raise HTTPException(
            status_code=400,
            detail=f"max_papers cannot exceed {settings.review_hard_max_papers}",
        )
    if budget.max_sections is not None and budget.max_sections > settings.review_hard_max_sections:
        raise HTTPException(
            status_code=400,
            detail=f"max_sections cannot exceed {settings.review_hard_max_sections}",
        )
    if (
        budget.chunk_k_per_paper is not None
        and budget.chunk_k_per_paper > settings.review_hard_chunk_k_per_paper
    ):
        raise HTTPException(
            status_code=400,
            detail=f"chunk_k_per_paper cannot exceed {settings.review_hard_chunk_k_per_paper}",
        )
    full_t = budget.full_extraction_threshold
    short_t = budget.short_extraction_threshold
    if full_t is not None and short_t is not None and float(full_t) < float(short_t):
        raise HTTPException(
            status_code=400,
            detail="full_extraction_threshold must be >= short_extraction_threshold",
        )

_allowed_origins = ["*"]
_cors_env = os.environ.get("CORS_ORIGINS", "")
if _cors_env:
    _allowed_origins = [o.strip() for o in _cors_env.split(",") if o.strip()]
    print(f"CORS enabled for origins: {_allowed_origins}")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _fix_user_profiles_table() -> None:
    engine = get_engine()
    inspector = inspect(engine)
    if "user_profiles" not in inspector.get_table_names():
        print("user_profiles table does not exist, skipping fix")
        return
    column_names = {column["name"] for column in inspector.get_columns("user_profiles")}
    print(f"Current user_profiles columns: {column_names}")
    
    with engine.begin() as conn:
        try:
            if "topic_id" not in column_names:
                conn.execute(text("ALTER TABLE user_profiles ADD COLUMN topic_id INTEGER"))
                print("Added topic_id column")
            if "keyword_profile_json" not in column_names:
                conn.execute(text("ALTER TABLE user_profiles ADD COLUMN keyword_profile_json TEXT DEFAULT '{}'"))
                print("Added keyword_profile_json column")
            if "embedding_profile_json" not in column_names:
                conn.execute(text("ALTER TABLE user_profiles ADD COLUMN embedding_profile_json TEXT DEFAULT '[]'"))
                print("Added embedding_profile_json column")
            if "blocked_keywords_json" not in column_names:
                conn.execute(text("ALTER TABLE user_profiles ADD COLUMN blocked_keywords_json TEXT DEFAULT '[]'"))
                print("Added blocked_keywords_json column")
            if "updated_at" not in column_names:
                conn.execute(text("ALTER TABLE user_profiles ADD COLUMN updated_at TIMESTAMP"))
                print("Added updated_at column")
            
            conn.commit()
            print("user_profiles table fixed successfully")
        except Exception as e:
            print(f"user_profiles fix ERROR: {e}")


def _fix_trace_tables() -> None:
    engine = get_engine()
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    if "user_events" not in tables:
        return

    columns = {column["name"] for column in inspector.get_columns("user_events")}

    with engine.begin() as conn:
        if "search_run_id" not in columns:
            conn.execute(text("ALTER TABLE user_events ADD COLUMN search_run_id INTEGER"))
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_user_events_search_run_id "
                "ON user_events (search_run_id)"
            )
        )


def _delete_search_run_children(db: Session, search_run_ids: list[int]) -> None:
    if not search_run_ids:
        return

    db.query(SearchResultLog).filter(SearchResultLog.search_run_id.in_(search_run_ids)).delete(
        synchronize_session=False
    )
    db.query(QueryVariantTrace).filter(QueryVariantTrace.search_run_id.in_(search_run_ids)).delete(
        synchronize_session=False
    )
    db.query(LLMTrace).filter(LLMTrace.search_run_id.in_(search_run_ids)).delete(
        synchronize_session=False
    )


def _serialize_evaluation_response(
    db: Session, evaluation: ReviewEvaluationRun
) -> ReviewEvaluationResponse:
    metric_rows = (
        db.query(ReviewMetric)
        .filter(ReviewMetric.evaluation_run_id == evaluation.id)
        .order_by(ReviewMetric.metric_name.asc())
        .all()
    )

    metric_items = [
        ReviewMetricResponse(
            metric_name=row.metric_name,
            metric_value=row.metric_value,
            metric=safe_json_loads(row.metric_json, {}),
        )
        for row in metric_rows
    ]

    return ReviewEvaluationResponse(
        id=evaluation.id,
        review_run_id=evaluation.review_run_id,
        status=evaluation.status,
        evaluator_version=evaluation.evaluator_version,
        include_llm_judge=evaluation.include_llm_judge,
        summary=safe_json_loads(evaluation.summary_json, {}),
        metrics=safe_json_loads(evaluation.metrics_json, {}),
        judge=safe_json_loads(evaluation.judge_json, {}),
        warnings=safe_json_loads(evaluation.warnings_json, []),
        metric_items=metric_items,
        created_at=evaluation.created_at,
        latency_ms=evaluation.latency_ms,
    )


def _delete_review_run_children(db: Session, review_run_ids: list[int]) -> None:
    if not review_run_ids:
        return
    db.query(ReviewHumanFeedback).filter(
        ReviewHumanFeedback.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)
    db.query(ReviewMetric).filter(ReviewMetric.review_run_id.in_(review_run_ids)).delete(
        synchronize_session=False
    )
    db.query(ReviewEvaluationRun).filter(
        ReviewEvaluationRun.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)
    db.query(ReviewExpansionCandidate).filter(
        ReviewExpansionCandidate.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)
    db.query(ReviewExpansionQuery).filter(
        ReviewExpansionQuery.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)
    db.query(ReviewGap).filter(ReviewGap.review_run_id.in_(review_run_ids)).delete(
        synchronize_session=False
    )
    db.query(LLMTrace).filter(LLMTrace.review_run_id.in_(review_run_ids)).delete(
        synchronize_session=False
    )
    db.query(ReviewSectionDraft).filter(
        ReviewSectionDraft.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)
    db.query(ReviewEvidence).filter(
        ReviewEvidence.review_run_id.in_(review_run_ids)
    ).delete(synchronize_session=False)


def _get_review_run_for_user(
    db: Session, *, review_run_id: int, user_id: int
) -> ReviewRun | None:
    return (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == user_id)
        .first()
    )


def _fix_review_tables() -> None:
    engine = get_engine()
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    if "review_runs" not in tables:
        return

    columns = {column["name"] for column in inspector.get_columns("review_runs")}

    with engine.begin() as conn:
        if "section_count" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN section_count INTEGER DEFAULT 0"))
        if "plan_json" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN plan_json TEXT DEFAULT '{}'"))
        if "plan_status" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN plan_status VARCHAR(32) DEFAULT 'draft'"))
        if "approved_plan_json" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN approved_plan_json TEXT DEFAULT '{}'"))
        if "approval_notes" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN approval_notes TEXT DEFAULT ''"))
        if "approved_at" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN approved_at DATETIME"))
        if "generated_from_approved_plan" not in columns:
            conn.execute(text("ALTER TABLE review_runs ADD COLUMN generated_from_approved_plan INTEGER DEFAULT 0"))


def _fix_review_trace_tables() -> None:
    engine = get_engine()
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    if "llm_traces" not in tables:
        return

    columns = {column["name"] for column in inspector.get_columns("llm_traces")}

    with engine.begin() as conn:
        if "review_run_id" not in columns:
            conn.execute(text("ALTER TABLE llm_traces ADD COLUMN review_run_id INTEGER"))

        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_llm_traces_review_run_id "
                "ON llm_traces (review_run_id)"
            )
        )


@app.on_event("startup")
async def startup_event():
    """Initialize DB schema on first startup"""
    try:
        init_engine()
        Base.metadata.create_all(bind=get_engine())
        _fix_user_profiles_table()
        try:
            _fix_trace_tables()
        except Exception as exc:
            print(f"Warning: trace table schema fixer failed: {exc}")
        try:
            _fix_review_tables()
        except Exception as exc:
            print(f"Warning: review table schema fixer failed: {exc}")
        try:
            _fix_review_trace_tables()
        except Exception as exc:
            print(f"Warning: review trace table schema fixer failed: {exc}")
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
        search_count = db.query(SearchRun).filter(SearchRun.user_id == user.id).count()
        annotation_count = db.query(Annotation).filter(Annotation.item.has(user_id=user.id)).count()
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
                search_count=search_count,
                annotation_count=annotation_count,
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

    review_run_ids = [
        row[0]
        for row in db.query(ReviewRun.id).filter(ReviewRun.user_id == user.id).all()
    ]
    _delete_review_run_children(db, review_run_ids)
    if review_run_ids:
        db.query(ReviewRun).filter(ReviewRun.id.in_(review_run_ids)).delete(
            synchronize_session=False
        )

    db.query(ReviewEvidenceCache).filter(ReviewEvidenceCache.user_id == user.id).delete(
        synchronize_session=False
    )

    topic_ids = [
        tid for (tid,) in db.query(ResearchTopic.id).filter(ResearchTopic.user_id == user.id).all()
    ]

    search_run_ids = [
        row[0] for row in db.query(SearchRun.id).filter(SearchRun.user_id == user.id).all()
    ]
    _delete_search_run_children(db, search_run_ids)

    db.query(LLMTrace).filter(LLMTrace.user_id == user.id).delete(synchronize_session=False)

    db.query(UserEvent).filter(UserEvent.user_id == user.id).delete(
        synchronize_session=False
    )

    if search_run_ids:
        db.query(SearchRun).filter(SearchRun.id.in_(search_run_ids)).delete(
            synchronize_session=False
        )

    if topic_ids:
        db.query(SearchLog).filter(SearchLog.topic_id.in_(topic_ids)).delete(
            synchronize_session=False
        )
        db.query(QueryPlanLog).filter(QueryPlanLog.topic_id.in_(topic_ids)).delete(
            synchronize_session=False
        )
        db.query(PaperContext).filter(PaperContext.topic_id.in_(topic_ids)).delete(
            synchronize_session=False
        )

    db.query(ReadingListItem).filter(ReadingListItem.user_id == user.id).delete(
        synchronize_session=False
    )
    db.query(ResearchTopic).filter(ResearchTopic.user_id == user.id).delete(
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

    params = {"uid": current_user.id}

    db.execute(
        text(
            """
            DELETE FROM search_result_logs
            WHERE search_run_id IN (
                SELECT id FROM search_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM query_variant_traces
            WHERE search_run_id IN (
                SELECT id FROM search_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM llm_traces
            WHERE search_run_id IN (
                SELECT id FROM search_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM llm_traces
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM user_events
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
               OR search_run_id IN (
                    SELECT id FROM search_runs WHERE user_id != :uid
               )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM search_runs
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM user_profiles
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM llm_traces
            WHERE review_run_id IN (
                SELECT id FROM review_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM review_human_feedback
            WHERE review_run_id IN (
                SELECT id FROM review_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM review_metrics
            WHERE review_run_id IN (
                SELECT id FROM review_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM review_evaluation_runs
            WHERE review_run_id IN (
                SELECT id FROM review_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM review_expansion_candidates
            WHERE review_run_id IN (
                SELECT id FROM review_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM review_expansion_queries
            WHERE review_run_id IN (
                SELECT id FROM review_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM review_gaps
            WHERE review_run_id IN (
                SELECT id FROM review_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM review_section_drafts
            WHERE review_run_id IN (
                SELECT id FROM review_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM review_evidence
            WHERE review_run_id IN (
                SELECT id FROM review_runs WHERE user_id != :uid
            )
            """
        ),
        params,
    )

    db.execute(
        text("DELETE FROM review_evidence_cache WHERE user_id != :uid"),
        params,
    )

    db.execute(
        text(
            """
            DELETE FROM review_runs
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )

    db.execute(
        text(
            """
            DELETE FROM annotations
            WHERE reading_list_item_id IN (
                SELECT id FROM reading_list_items WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text("DELETE FROM reading_list_items WHERE user_id != :uid"),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM search_logs
            WHERE topic_id IN (
                SELECT id FROM research_topics WHERE user_id != :uid
            )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM query_plan_logs
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )
    db.execute(
        text(
            """
            DELETE FROM paper_contexts
            WHERE user_id != :uid
               OR topic_id IN (
                    SELECT id FROM research_topics WHERE user_id != :uid
               )
            """
        ),
        params,
    )
    db.execute(
        text("DELETE FROM research_topics WHERE user_id != :uid"),
        params,
    )
    db.execute(
        text("DELETE FROM users WHERE id != :uid"),
        params,
    )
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

    review_run_ids = [
        row[0]
        for row in db.query(ReviewRun.id).filter(ReviewRun.topic_id == topic_id).all()
    ]
    _delete_review_run_children(db, review_run_ids)
    if review_run_ids:
        db.query(ReviewRun).filter(ReviewRun.id.in_(review_run_ids)).delete(
            synchronize_session=False
        )

    db.query(ReviewEvidenceCache).filter(ReviewEvidenceCache.topic_id == topic_id).delete(
        synchronize_session=False
    )

    search_run_ids = [
        row[0]
        for row in db.query(SearchRun.id).filter(SearchRun.topic_id == topic_id).all()
    ]
    _delete_search_run_children(db, search_run_ids)

    db.query(LLMTrace).filter(LLMTrace.topic_id == topic_id).delete(synchronize_session=False)

    db.query(UserEvent).filter(UserEvent.topic_id == topic_id).delete(synchronize_session=False)

    if search_run_ids:
        db.query(SearchRun).filter(SearchRun.id.in_(search_run_ids)).delete(synchronize_session=False)

    db.query(UserProfile).filter(UserProfile.topic_id == topic_id).delete(synchronize_session=False)

    db.query(ReadingListItem).filter(ReadingListItem.topic_id == topic_id).delete(
        synchronize_session=False
    )
    db.query(SearchLog).filter(SearchLog.topic_id == topic_id).delete(
        synchronize_session=False
    )
    db.query(QueryPlanLog).filter(QueryPlanLog.topic_id == topic_id).delete(
        synchronize_session=False
    )
    db.query(PaperContext).filter(PaperContext.topic_id == topic_id).delete(
        synchronize_session=False
    )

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


def _get_paper_context_for_user(
    *,
    db: Session,
    current_user: User,
    topic: ResearchTopic,
    paper_context_id: int,
) -> PaperContext:
    row = (
        db.query(PaperContext)
        .filter(
            PaperContext.id == paper_context_id,
            PaperContext.user_id == current_user.id,
            PaperContext.topic_id == topic.id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Paper context not found for this user and topic.")
    return row


def _load_or_extract_paper_profile(
    *,
    db: Session,
    current_user: User,
    topic: ResearchTopic,
    paper_context_id: int,
) -> PaperProfile:
    paper_context_row = _get_paper_context_for_user(
        db=db,
        current_user=current_user,
        topic=topic,
        paper_context_id=paper_context_id,
    )
    paper_profile: PaperProfile | None = None
    raw_prof = (paper_context_row.paper_profile_json or "").strip()
    if raw_prof and raw_prof != "{}":
        try:
            paper_profile = PaperProfile.model_validate(json.loads(raw_prof))
        except Exception:
            paper_profile = None
    if paper_profile is None:
        try:
            paper_profile = extract_paper_profile(
                topic_title=topic.title,
                topic_description=topic.description,
                filename=paper_context_row.filename,
                pdf_text=paper_context_row.extracted_text,
            )
            paper_context_row.paper_profile_json = paper_profile.model_dump_json()
            db.commit()
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to extract paper profile: {e}") from e
    return paper_profile


def _paper_profile_default_query(paper_profile: PaperProfile) -> str:
    parts: list[str] = []

    suggestions = getattr(paper_profile, "search_intent_suggestions", None) or []
    if isinstance(suggestions, list):
        parts.extend(str(x).strip() for x in suggestions[:2] if str(x).strip())

    for attr in ("problem", "task", "domain"):
        value = getattr(paper_profile, attr, "") or ""
        if str(value).strip():
            parts.append(str(value).strip())

    methods = getattr(paper_profile, "methods", None) or []
    if isinstance(methods, list) and methods:
        parts.append(" ".join(str(x).strip() for x in methods[:3] if str(x).strip()))

    datasets = getattr(paper_profile, "datasets", None) or []
    if isinstance(datasets, list) and datasets:
        parts.append(" ".join(str(x).strip() for x in datasets[:2] if str(x).strip()))

    key_terms = getattr(paper_profile, "key_terms", None) or []
    if isinstance(key_terms, list) and key_terms:
        parts.append(" ".join(str(x).strip() for x in key_terms[:5] if str(x).strip()))

    text = " ".join(p for p in parts if p).strip()

    if text:
        return text[:500]

    if getattr(paper_profile, "title", ""):
        return str(paper_profile.title).strip()[:500]

    return "academic literature search"


def _coerce_pdf_only_original_types(plan: QueryPlan, *, include_original_variant: bool) -> QueryPlan:
    if include_original_variant:
        return plan
    new_vars: list = []
    for v in plan.query_variants:
        if str(v.type).lower() == "original":
            new_vars.append(v.model_copy(update={"type": "paper_profile"}))
        else:
            new_vars.append(v)
    return plan.model_copy(update={"query_variants": new_vars})


def _query_plan_log_payload(
    plan: QueryPlan,
    mode: str,
    paper_context_id: int | None,
    *,
    clarifying_answers: dict | None = None,
    relation_types: list[str] | None = None,
) -> str:
    data = plan.model_dump(mode="json")
    data["mode"] = mode
    data["paper_context_id"] = paper_context_id
    data["clarifying_answers"] = clarifying_answers or {}
    data["relation_types"] = list(relation_types or [])
    return json.dumps(data, ensure_ascii=False)


def _query_plan_from_payload_or_llm(
    *,
    payload: SearchRequest,
    topic: ResearchTopic,
    search_mode: str,
    paper_profile: PaperProfile | None,
    relation_types: list[str],
    response_warnings: list[str],
    effective_query: str | None = None,
    include_original_variant: bool = True,
) -> QueryPlan:
    ov = payload.query_plan_override
    if ov is not None:
        try:
            plan = QueryPlan.model_validate(ov)
        except ValidationError as e:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid query_plan_override: {e}",
            ) from e
        if not include_original_variant:
            if any(str(v.type).lower() == "original" for v in (plan.query_variants or [])):
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "PDF-only paper-aware mode cannot use query variants with type='original'. "
                        "Refresh the query plan after uploading the PDF."
                    ),
                )
        return plan
    eq = effective_query if effective_query is not None else (payload.query or "")
    try:
        plan = build_query_plan(
            topic_title=topic.title,
            topic_description=topic.description,
            original_query=eq,
            search_mode=search_mode,
            paper_profile=paper_profile,
            clarifying_answers=payload.clarifying_answers or {},
            relation_types=relation_types,
            max_query_variants=payload.max_query_variants,
            include_original_variant=include_original_variant,
        )
        return _coerce_pdf_only_original_types(plan, include_original_variant=include_original_variant)
    except Exception as e:
        print(f"Query planning failed ({search_mode}): {e}")
        response_warnings.append("LLM query planning failed; using fallback plan.")
        plan_fb = build_fallback_query_plan(
            original_query=eq,
            topic_description=topic.description,
            paper_profile=paper_profile,
            include_original_variant=include_original_variant,
        )
        return _coerce_pdf_only_original_types(plan_fb, include_original_variant=include_original_variant)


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

    paper_profile_for_search: PaperProfile | None = None
    include_original_variant = True
    effective_query = (payload.query or "").strip()

    if payload.search_mode == "paper_aware":
        if not payload.paper_context_id:
            raise HTTPException(status_code=400, detail="paper_context_id is required for paper_aware mode.")

        paper_profile_for_search = _load_or_extract_paper_profile(
            db=db,
            current_user=current_user,
            topic=topic,
            paper_context_id=payload.paper_context_id,
        )

        if not effective_query:
            effective_query = _paper_profile_default_query(paper_profile_for_search)
            include_original_variant = False

    search_run = create_search_run(
        db,
        user_id=current_user.id,
        topic_id=topic.id,
        query=effective_query,
        search_mode=payload.search_mode,
        request_payload={**payload.model_dump(), "effective_query": effective_query, "include_original_variant": include_original_variant},
        paper_context_id=payload.paper_context_id,
    )

    db.add(SearchLog(topic_id=topic.id, query=effective_query))
    log_user_event(
        db,
        user_id=current_user.id,
        topic_id=topic.id,
        event_type="search",
        query=effective_query,
        search_run_id=search_run.id,
    )

    db.commit()

    # rebuild_user_profile(db, current_user.id, topic.id)  # DISABLED - DB issue
    db.commit()

    topic_profile = get_topic_profile(db, topic.id, current_user.id) if payload.use_personalization else {"keywords": {}, "embedding": []}

    if payload.ai_extracted_keywords:
        topic_profile["ai_extracted_keywords"] = payload.ai_extracted_keywords

    if payload.excluded_keywords:
        excluded = {keyword.strip().lower() for keyword in payload.excluded_keywords if keyword and keyword.strip()}
        if excluded:
            filtered_keywords = {
                keyword: weight
                for keyword, weight in (topic_profile.get("keywords") or {}).items()
                if keyword.strip().lower() not in excluded
            }
            topic_profile = {**topic_profile, "keywords": filtered_keywords}

    results: list = []
    query_plan_out = None
    response_warnings: list[str] = []
    effective_mode = payload.search_mode

    try:
        if payload.search_mode == "simple_live" and not payload.use_query_planning:
            ex_kw = payload.excluded_keywords or []
            fetch_k = payload.top_k
            if ex_kw:
                fetch_k = min(50, max(payload.top_k * 3, payload.top_k))
            start_ms = int(time.time() * 1000)
            try:
                raw_live = live_rag_search(
                    query=effective_query,
                    topic_description=topic.description,
                    top_k=fetch_k,
                    topic_profile=topic_profile,
                    user_id=current_user.id,
                    topic_id=topic.id,
                )
                if ex_kw:
                    filtered_live = [p for p in raw_live if not contains_excluded_terms(p, ex_kw)]
                    results = filtered_live[: payload.top_k]
                else:
                    results = raw_live[: payload.top_k]
                log_variant_trace(
                    db,
                    search_run_id=search_run.id,
                    query_variant=effective_query,
                    variant_type="original",
                    priority=1.0,
                    provider="live_combined",
                    raw_candidate_count=len(raw_live or []),
                    filtered_candidate_count=len(results or []),
                    deduped_candidate_count=len(results or []),
                    latency_ms=int(time.time() * 1000) - start_ms,
                )
            except Exception as exc:
                log_variant_trace(
                    db,
                    search_run_id=search_run.id,
                    query_variant=effective_query,
                    variant_type="original",
                    priority=1.0,
                    provider="live_combined",
                    latency_ms=int(time.time() * 1000) - start_ms,
                    error=str(exc),
                )
                raise

        elif payload.search_mode == "llm_text" or (payload.search_mode == "simple_live" and payload.use_query_planning):
            effective_mode = "llm_text"
            query_plan_out = _query_plan_from_payload_or_llm(
                payload=payload,
                topic=topic,
                search_mode="llm_text",
                paper_profile=None,
                relation_types=[],
                response_warnings=response_warnings,
            )

            query_plan_log = QueryPlanLog(
                user_id=current_user.id,
                topic_id=topic.id,
                plan_json=_query_plan_log_payload(
                    query_plan_out,
                    "llm_text",
                    None,
                    clarifying_answers=payload.clarifying_answers,
                    relation_types=[],
                ),
                original_query=effective_query,
                search_mode="llm_text",
            )
            db.add(query_plan_log)
            db.flush()
            search_run.query_plan_log_id = query_plan_log.id
            db.add(search_run)
            db.commit()

            results = planned_multi_query_search(
                query_plan=query_plan_out,
                topic_description=topic.description,
                original_query=effective_query,
                top_k=payload.top_k,
                topic_id=topic.id,
                user_id=current_user.id,
                use_personalization=payload.use_personalization,
                paper_profile=None,
                search_mode="llm_text",
                max_candidates_per_query=payload.max_candidates_per_query,
                excluded_keywords=payload.excluded_keywords,
                ai_extracted_keywords=payload.ai_extracted_keywords,
                topic_profile=topic_profile,
                relation_types=[],
                db=db,
                search_run_id=search_run.id,
            )
            response_warnings.extend(query_plan_out.warnings or [])

        elif payload.search_mode == "paper_aware":
            if not payload.paper_context_id:
                raise HTTPException(status_code=400, detail="paper_context_id is required for paper_aware mode.")

            paper_profile = paper_profile_for_search
            if paper_profile is None:
                paper_profile = _load_or_extract_paper_profile(
                    db=db,
                    current_user=current_user,
                    topic=topic,
                    paper_context_id=payload.paper_context_id,
                )

            query_plan_out = _query_plan_from_payload_or_llm(
                payload=payload,
                topic=topic,
                search_mode="paper_aware",
                paper_profile=paper_profile,
                relation_types=[str(x) for x in (payload.relation_types or [])],
                response_warnings=response_warnings,
                effective_query=effective_query,
                include_original_variant=include_original_variant,
            )

            query_plan_log = QueryPlanLog(
                user_id=current_user.id,
                topic_id=topic.id,
                plan_json=_query_plan_log_payload(
                    query_plan_out,
                    "paper_aware",
                    payload.paper_context_id,
                    clarifying_answers=payload.clarifying_answers,
                    relation_types=[str(x) for x in (payload.relation_types or [])],
                ),
                original_query=effective_query,
                search_mode="paper_aware",
            )
            db.add(query_plan_log)
            db.flush()
            search_run.query_plan_log_id = query_plan_log.id
            db.add(search_run)
            db.commit()

            results = planned_multi_query_search(
                query_plan=query_plan_out,
                topic_description=topic.description,
                original_query=effective_query,
                top_k=payload.top_k,
                topic_id=topic.id,
                user_id=current_user.id,
                use_personalization=payload.use_personalization,
                paper_profile=paper_profile,
                search_mode="paper_aware",
                max_candidates_per_query=payload.max_candidates_per_query,
                excluded_keywords=payload.excluded_keywords,
                ai_extracted_keywords=payload.ai_extracted_keywords,
                topic_profile=topic_profile,
                relation_types=[str(x) for x in (payload.relation_types or [])],
                db=db,
                search_run_id=search_run.id,
            )
            response_warnings.extend(query_plan_out.warnings or [])

        elif payload.search_mode == "hybrid":
            effective_mode = "hybrid"
            hybrid_paper: PaperProfile | None = None
            hybrid_ctx_id: int | None = None
            hybrid_relations: list[str] = []
            if payload.paper_context_id:
                hybrid_paper = _load_or_extract_paper_profile(
                    db=db,
                    current_user=current_user,
                    topic=topic,
                    paper_context_id=payload.paper_context_id,
                )
                hybrid_ctx_id = payload.paper_context_id
                hybrid_relations = [str(x) for x in (payload.relation_types or [])]
            query_plan_out = _query_plan_from_payload_or_llm(
                payload=payload,
                topic=topic,
                search_mode="hybrid",
                paper_profile=hybrid_paper,
                relation_types=hybrid_relations,
                response_warnings=response_warnings,
            )

            query_plan_log = QueryPlanLog(
                user_id=current_user.id,
                topic_id=topic.id,
                plan_json=_query_plan_log_payload(
                    query_plan_out,
                    "hybrid",
                    hybrid_ctx_id,
                    clarifying_answers=payload.clarifying_answers,
                    relation_types=hybrid_relations,
                ),
                original_query=effective_query,
                search_mode="hybrid",
            )
            db.add(query_plan_log)
            db.flush()
            search_run.query_plan_log_id = query_plan_log.id
            db.add(search_run)
            db.commit()

            results = hybrid_planned_search(
                query_plan=query_plan_out,
                topic_description=topic.description,
                original_query=effective_query,
                top_k=payload.top_k,
                topic_id=topic.id,
                user_id=current_user.id,
                use_personalization=payload.use_personalization,
                paper_profile=hybrid_paper,
                max_candidates_per_query=payload.max_candidates_per_query,
                excluded_keywords=payload.excluded_keywords,
                ai_extracted_keywords=payload.ai_extracted_keywords,
                topic_profile=topic_profile,
                relation_types=hybrid_relations,
                db=db,
                search_run_id=search_run.id,
            )
            response_warnings.extend(query_plan_out.warnings or [])

        else:
            start_ms = int(time.time() * 1000)
            try:
                raw_live = live_rag_search(
                    query=effective_query,
                    topic_description=topic.description,
                    top_k=payload.top_k,
                    topic_profile=topic_profile,
                    user_id=current_user.id,
                    topic_id=topic.id,
                )
                log_variant_trace(
                    db,
                    search_run_id=search_run.id,
                    query_variant=effective_query,
                    variant_type="original",
                    priority=1.0,
                    provider="live_combined",
                    raw_candidate_count=len(raw_live or []),
                    filtered_candidate_count=len(raw_live or []),
                    deduped_candidate_count=len(raw_live or []),
                    latency_ms=int(time.time() * 1000) - start_ms,
                )
                results = raw_live
            except Exception as exc:
                log_variant_trace(
                    db,
                    search_run_id=search_run.id,
                    query_variant=effective_query,
                    variant_type="original",
                    priority=1.0,
                    provider="live_combined",
                    latency_ms=int(time.time() * 1000) - start_ms,
                    error=str(exc),
                )
                raise

    except Exception as exc:
        finish_search_run(
            db,
            search_run,
            status="failed",
            result_count=0,
            warnings=response_warnings if "response_warnings" in locals() else [],
            error=str(exc),
        )
        db.commit()
        raise

    paper_results = []
    for item in results:
        sb = item.get("score_breakdown") or {}
        try:
            score_model = ScoreBreakdown.model_validate(sb) if isinstance(sb, dict) else ScoreBreakdown()
        except Exception:
            score_model = ScoreBreakdown()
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
                relevance_score=float(item.get("relevance_score", 0.0)),
                relevance_summary="",
                citation_bibtex=item.get("citation_bibtex", ""),
                matched_chunk=item.get("matched_chunk", ""),
                matched_chunk_count=int(item.get("matched_chunk_count", 0) or 0),
                score_breakdown=score_model,
                matched_query_variants=list(item.get("matched_query_variants") or []),
            )
        )

    if query_plan_out is not None:
        log_llm_trace(
            db,
            search_run_id=search_run.id,
            user_id=current_user.id,
            topic_id=topic.id,
            stage="query_planning_search",
            model=settings.openai_chat_model,
            input_data={
                "query": effective_query,
                "search_mode": effective_mode,
                "paper_context_id": payload.paper_context_id,
                "relation_types": [str(x) for x in (payload.relation_types or [])],
                "used_override": payload.query_plan_override is not None,
            },
            output_data=query_plan_out.model_dump(),
        )

    result_dicts = [p.model_dump(mode="json") for p in paper_results]
    log_search_results(db, search_run_id=search_run.id, results=result_dicts)
    
    # Finish the search run
    finish_search_run(
        db,
        search_run,
        status="completed",
        result_count=len(paper_results),
        warnings=response_warnings,
    )
    db.commit()

    return SearchResponse(
        query=effective_query,
        results=paper_results,
        search_mode=effective_mode,
        query_plan=query_plan_out,
        warnings=response_warnings,
        search_run_id=search_run.id,
    )


@app.get("/search-history", response_model=list[SearchRunSummaryResponse])
def list_search_history(
    topic_id: int | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[SearchRunSummaryResponse]:
    q = db.query(SearchRun).filter(SearchRun.user_id == current_user.id)
    if topic_id is not None:
        q = q.filter(SearchRun.topic_id == topic_id)
    runs = q.order_by(SearchRun.started_at.desc()).limit(limit).all()
    return [
        SearchRunSummaryResponse(
            id=r.id,
            topic_id=r.topic_id,
            query=r.query,
            search_mode=r.search_mode,
            status=r.status,
            result_count=r.result_count,
            latency_ms=r.latency_ms,
            warnings=safe_json_loads(r.warnings_json, []),
            error=r.error or "",
            started_at=r.started_at,
            finished_at=r.finished_at,
        )
        for r in runs
    ]


@app.get("/search-history/{search_run_id}", response_model=SearchRunDetailResponse)
def get_search_run_detail(
    search_run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SearchRunDetailResponse:
    run = (
        db.query(SearchRun)
        .filter(SearchRun.id == search_run_id, SearchRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Search run not found")
    results = (
        db.query(SearchResultLog)
        .filter(SearchResultLog.search_run_id == run.id)
        .order_by(SearchResultLog.rank.asc())
        .all()
    )
    variant_traces = (
        db.query(QueryVariantTrace)
        .filter(QueryVariantTrace.search_run_id == run.id)
        .order_by(QueryVariantTrace.created_at.asc())
        .all()
    )
    llm_traces = (
        db.query(LLMTrace)
        .filter(LLMTrace.search_run_id == run.id)
        .order_by(LLMTrace.created_at.asc())
        .all()
    )
    query_plan = None
    if run.query_plan_log:
        query_plan = safe_json_loads(run.query_plan_log.plan_json, {})
    return SearchRunDetailResponse(
        id=run.id,
        topic_id=run.topic_id,
        query=run.query,
        search_mode=run.search_mode,
        request_json=safe_json_loads(run.request_json, {}),
        query_plan=query_plan,
        paper_context_id=run.paper_context_id,
        status=run.status,
        warnings=safe_json_loads(run.warnings_json, []),
        error=run.error or "",
        result_count=run.result_count,
        latency_ms=run.latency_ms,
        started_at=run.started_at,
        finished_at=run.finished_at,
        results=[
            SearchResultLogResponse(
                id=x.id,
                rank=x.rank,
                provider=x.provider,
                provider_id=x.provider_id,
                title=x.title,
                abstract=x.abstract or "",
                year=x.year or "",
                authors=x.authors or "",
                url=x.url or "",
                venue=x.venue or "",
                relevance_score=x.relevance_score,
                relevance_summary=x.relevance_summary or "",
                citation_bibtex=x.citation_bibtex or "",
                matched_chunk=x.matched_chunk or "",
                matched_chunk_count=x.matched_chunk_count,
                score_breakdown=safe_json_loads(x.score_breakdown_json, {}),
                matched_query_variants=safe_json_loads(x.matched_query_variants_json, []),
                created_at=x.created_at,
            )
            for x in results
        ],
        variant_traces=[
            QueryVariantTraceResponse(
                id=x.id,
                query_variant=x.query_variant,
                variant_type=x.variant_type,
                priority=x.priority,
                provider=x.provider,
                raw_candidate_count=x.raw_candidate_count,
                filtered_candidate_count=x.filtered_candidate_count,
                deduped_candidate_count=x.deduped_candidate_count,
                latency_ms=x.latency_ms,
                error=x.error or "",
                created_at=x.created_at,
            )
            for x in variant_traces
        ],
        llm_traces=[
            LLMTraceResponse(
                id=x.id,
                stage=x.stage,
                model=x.model,
                input_json=safe_json_loads(x.input_json, {}),
                output_json=safe_json_loads(x.output_json, {}),
                prompt_tokens=x.prompt_tokens,
                completion_tokens=x.completion_tokens,
                total_tokens=x.total_tokens,
                latency_ms=x.latency_ms,
                error=x.error or "",
                created_at=x.created_at,
            )
            for x in llm_traces
        ],
    )


@app.delete("/search-history/{search_run_id}")
def delete_search_run(
    search_run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    run = (
        db.query(SearchRun)
        .filter(SearchRun.id == search_run_id, SearchRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Search run not found")

    _delete_search_run_children(db, [search_run_id])

    db.query(UserEvent).filter(UserEvent.search_run_id == search_run_id).delete(
        synchronize_session=False
    )

    db.delete(run)
    db.commit()
    return {"ok": True}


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
        search_run_id=payload.search_run_id,
    )

    db.commit()
    # rebuild_user_profile(db, current_user.id, payload.topic_id)  # DISABLED - DB issue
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


@app.delete("/reading-list/{item_id}")
def delete_reading_item(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = db.query(ReadingListItem).filter(
        ReadingListItem.id == item_id,
        ReadingListItem.user_id == current_user.id
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    
    db.query(Annotation).filter(Annotation.reading_list_item_id == item_id).delete(synchronize_session=False)
    db.delete(item)
    db.commit()
    return {"status": "deleted", "item_id": item_id}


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
    # rebuild_user_profile(db, current_user.id, item.topic_id)  # DISABLED - DB issue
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


@app.post("/literature-review-v2", response_model=LiteratureReviewV2Response)
def literature_review_v2(
    payload: LiteratureReviewV2Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> LiteratureReviewV2Response:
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

    if payload.mode != "evidence_first":
        raise HTTPException(
            status_code=400,
            detail="Literature review v2 only supports mode='evidence_first'.",
        )

    if payload.max_sections < 1 or payload.max_sections > 6:
        raise HTTPException(
            status_code=400,
            detail="max_sections must be between 1 and 6",
        )

    _validate_review_budget_payload(payload.budget)

    try:
        result = build_evidence_first_review(
            db,
            topic_id=payload.topic_id,
            user_id=current_user.id,
            mode=payload.mode,
            max_papers=payload.max_papers,
            max_sections=payload.max_sections,
            chunk_k_per_paper=payload.retrieval.chunk_k_per_paper,
            use_fulltext=payload.retrieval.use_fulltext,
            use_abstract_fallback=payload.retrieval.use_abstract_fallback,
            save_to_topic=payload.save_to_topic,
            budget_config=payload.budget,
        )
    except ValueError as exc:
        msg = str(exc)
        if "Topic not found" in msg:
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Literature review v2 failed: {str(exc)[:500]}",
        )

    return LiteratureReviewV2Response(**result)


@app.post("/review-plan", response_model=ReviewPlanPrepareResponse)
def prepare_review_plan(
    payload: ReviewPlanPrepareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewPlanPrepareResponse:
    if payload.mode != "evidence_first":
        raise HTTPException(status_code=400, detail="Only mode='evidence_first' is supported in Phase 4")

    if payload.max_sections < 1 or payload.max_sections > 6:
        raise HTTPException(status_code=400, detail="max_sections must be between 1 and 6")

    _validate_review_budget_payload(payload.budget)

    topic = (
        db.query(ResearchTopic)
        .filter(ResearchTopic.id == payload.topic_id, ResearchTopic.user_id == current_user.id)
        .first()
    )
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    try:
        result = prepare_evidence_first_review_plan(
            db,
            topic_id=payload.topic_id,
            user_id=current_user.id,
            mode=payload.mode,
            max_papers=payload.max_papers,
            max_sections=payload.max_sections,
            chunk_k_per_paper=payload.retrieval.chunk_k_per_paper,
            use_fulltext=payload.retrieval.use_fulltext,
            use_abstract_fallback=payload.retrieval.use_abstract_fallback,
            budget_config=payload.budget,
        )
    except ValueError as exc:
        msg = str(exc)
        if "Topic not found" in msg:
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Review plan preparation failed: {str(exc)[:500]}")

    return ReviewPlanPrepareResponse(**result)


@app.patch("/review-runs/{review_run_id}/plan", response_model=ReviewPlanApprovalResponse)
def update_review_run_plan(
    review_run_id: int,
    payload: ReviewPlanApprovalRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewPlanApprovalResponse:
    run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    if run.status == "completed":
        raise HTTPException(status_code=400, detail="Cannot approve plan for a completed review run")

    try:
        run, warnings = approve_review_plan(
            db,
            review_run=run,
            plan=payload.plan,
            approval_notes=payload.approval_notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return ReviewPlanApprovalResponse(
        review_run_id=run.id,
        status=run.status,
        plan_status=run.plan_status,
        approved_plan=safe_json_loads(run.approved_plan_json, {}),
        warnings=warnings,
    )


@app.post("/review-runs/{review_run_id}/generate", response_model=LiteratureReviewV2Response)
def generate_review_from_plan(
    review_run_id: int,
    payload: ReviewGenerateFromPlanRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> LiteratureReviewV2Response:
    run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    approved_plan = safe_json_loads(run.approved_plan_json, {})
    draft_plan = safe_json_loads(run.plan_json, {})

    if not approved_plan.get("sections") and not draft_plan.get("sections"):
        raise HTTPException(status_code=400, detail="Review run has no valid plan")

    if run.plan_status not in {"approved", "completed"} and not approved_plan.get("sections"):
        raise HTTPException(status_code=400, detail="Please approve the review plan before generation")

    try:
        result = generate_review_from_approved_plan(
            db,
            review_run_id=review_run_id,
            user_id=current_user.id,
            save_to_topic=payload.save_to_topic,
            force=payload.force,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Review generation failed: {str(exc)[:500]}")

    return LiteratureReviewV2Response(**result)


@app.post("/review-runs/{review_run_id}/detect-gaps", response_model=ReviewGapDetectionResponse)
def detect_review_run_gaps(
    review_run_id: int,
    payload: ReviewGapDetectionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewGapDetectionResponse:
    if not settings.review_enable_gap_detection:
        raise HTTPException(status_code=400, detail="Gap detection is disabled")

    run = _get_review_run_for_user(db, review_run_id=review_run_id, user_id=current_user.id)
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    if payload.max_gaps > settings.review_hard_max_gaps:
        raise HTTPException(
            status_code=400,
            detail=f"max_gaps cannot exceed {settings.review_hard_max_gaps}",
        )

    try:
        gaps, warnings = detect_review_gaps(
            db,
            review_run=run,
            max_gaps=payload.max_gaps,
            min_severity=payload.min_severity,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Gap detection failed: {str(exc)[:500]}")

    return ReviewGapDetectionResponse(
        review_run_id=run.id,
        gaps=[ReviewGapResponse(**serialize_review_gap(g)) for g in gaps],
        warnings=warnings,
    )


@app.post("/review-runs/{review_run_id}/expansion-search", response_model=ReviewExpansionSearchResponse)
def expansion_search_review_run(
    review_run_id: int,
    payload: ReviewExpansionSearchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewExpansionSearchResponse:
    run = _get_review_run_for_user(db, review_run_id=review_run_id, user_id=current_user.id)
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    if payload.max_queries > settings.review_hard_max_expansion_queries:
        raise HTTPException(
            status_code=400,
            detail=f"max_queries cannot exceed {settings.review_hard_max_expansion_queries}",
        )
    if payload.max_candidates_per_query > settings.review_hard_max_candidates_per_query:
        raise HTTPException(
            status_code=400,
            detail=f"max_candidates_per_query cannot exceed {settings.review_hard_max_candidates_per_query}",
        )

    if settings.review_max_refinement_rounds <= 1:
        prior_search = (
            db.query(ReviewExpansionQuery)
            .filter(
                ReviewExpansionQuery.review_run_id == run.id,
                ReviewExpansionQuery.status.in_(["searched", "failed"]),
            )
            .count()
        )
        if prior_search > 0:
            raise HTTPException(
                status_code=400,
                detail="Expansion search already completed for this review run (one round only).",
            )

    warnings: list[str] = []
    try:
        queries = generate_expansion_queries(
            db,
            review_run=run,
            max_queries=payload.max_queries,
            min_gap_severity=payload.min_gap_severity,
        )
        if not queries:
            warnings.append("No expansion queries were generated. Run gap detection first.")

        all_queries = (
            db.query(ReviewExpansionQuery)
            .filter(ReviewExpansionQuery.review_run_id == run.id)
            .order_by(ReviewExpansionQuery.priority.asc(), ReviewExpansionQuery.id.asc())
            .all()
        )

        search_expansion_candidates(
            db,
            review_run=run,
            queries=[q for q in all_queries if q.status in {"pending", "searched"}],
            max_candidates_per_query=payload.max_candidates_per_query,
        )

        all_queries = (
            db.query(ReviewExpansionQuery)
            .filter(ReviewExpansionQuery.review_run_id == run.id)
            .order_by(ReviewExpansionQuery.priority.asc(), ReviewExpansionQuery.id.asc())
            .all()
        )
        candidates = (
            db.query(ReviewExpansionCandidate)
            .filter(ReviewExpansionCandidate.review_run_id == run.id)
            .order_by(ReviewExpansionCandidate.relevance_score.desc())
            .all()
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Expansion search failed: {str(exc)[:500]}")

    return ReviewExpansionSearchResponse(
        review_run_id=run.id,
        queries=[ReviewExpansionQueryResponse(**serialize_review_expansion_query(q)) for q in all_queries],
        candidates=[
            ReviewExpansionCandidateResponse(**serialize_review_expansion_candidate(c))
            for c in candidates
        ],
        warnings=warnings,
    )


@app.post("/review-runs/{review_run_id}/expansion-approve", response_model=ReviewExpansionApprovalResponse)
def expansion_approve_review_run(
    review_run_id: int,
    payload: ReviewExpansionApprovalRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewExpansionApprovalResponse:
    run = (
        db.query(ReviewRun)
        .options(joinedload(ReviewRun.topic))
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    max_approved = (
        payload.max_approved_extra_papers
        if payload.max_approved_extra_papers is not None
        else settings.review_default_max_approved_extra_papers
    )
    if max_approved > settings.review_hard_max_approved_extra_papers:
        raise HTTPException(
            status_code=400,
            detail=f"max_approved_extra_papers cannot exceed {settings.review_hard_max_approved_extra_papers}",
        )

    if not payload.candidate_ids:
        raise HTTPException(status_code=400, detail="candidate_ids must not be empty")

    try:
        approved, warnings = approve_expansion_candidates(
            db,
            review_run=run,
            candidate_ids=payload.candidate_ids,
            max_approved_extra_papers=max_approved,
            add_to_reading_list=payload.add_to_reading_list,
            extract_evidence=payload.extract_evidence,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Expansion approval failed: {str(exc)[:500]}")

    added_rl = sum(1 for c in approved if c.reading_list_item_id)
    evidence_created = sum(1 for c in approved if c.review_evidence_id)

    return ReviewExpansionApprovalResponse(
        review_run_id=run.id,
        approved_count=len(approved),
        added_to_reading_list_count=added_rl,
        evidence_created_count=evidence_created,
        candidates=[
            ReviewExpansionCandidateResponse(**serialize_review_expansion_candidate(c))
            for c in approved
        ],
        warnings=warnings,
    )


@app.post(
    "/review-runs/{review_run_id}/refresh-plan",
    response_model=ReviewPlanRefreshAfterExpansionResponse,
)
def refresh_review_run_plan(
    review_run_id: int,
    payload: ReviewPlanRefreshAfterExpansionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewPlanRefreshAfterExpansionResponse:
    run = (
        db.query(ReviewRun)
        .options(joinedload(ReviewRun.topic))
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    if payload.max_sections < 1 or payload.max_sections > settings.review_hard_max_sections:
        raise HTTPException(
            status_code=400,
            detail=f"max_sections must be between 1 and {settings.review_hard_max_sections}",
        )

    try:
        plan = refresh_plan_after_expansion(
            db,
            review_run=run,
            max_sections=payload.max_sections,
            replace_existing_plan=payload.replace_existing_plan,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Plan refresh failed: {str(exc)[:500]}")

    db.refresh(run)

    gaps = (
        db.query(ReviewGap)
        .filter(ReviewGap.review_run_id == run.id)
        .order_by(ReviewGap.severity.desc())
        .all()
    )

    return ReviewPlanRefreshAfterExpansionResponse(
        review_run_id=run.id,
        plan=plan if isinstance(plan, dict) else {},
        gaps=[ReviewGapResponse(**serialize_review_gap(g)) for g in gaps],
        evidence_count=run.evidence_count,
        warnings=[],
    )


@app.post("/review-runs/{review_run_id}/evaluate", response_model=ReviewEvaluationResponse)
def evaluate_review_run_endpoint(
    review_run_id: int,
    payload: ReviewEvaluationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewEvaluationResponse:
    run = _get_review_run_for_user(db, review_run_id=review_run_id, user_id=current_user.id)
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    if run.status != "completed" or not (run.final_review or "").strip():
        raise HTTPException(status_code=400, detail="Only completed review runs can be evaluated")

    include_judge = bool(payload.include_llm_judge and settings.review_enable_llm_judge)

    if not payload.force:
        existing = (
            db.query(ReviewEvaluationRun)
            .filter(ReviewEvaluationRun.review_run_id == run.id)
            .order_by(ReviewEvaluationRun.created_at.desc())
            .first()
        )
        if existing:
            needs_judge_upgrade = include_judge and not existing.include_llm_judge
            if not needs_judge_upgrade:
                return _serialize_evaluation_response(db, existing)

    judge_result = None
    if include_judge:
        try:
            judge_result = judge_review_quality(db, review_run=run)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"LLM judge failed: {str(exc)[:500]}")

    try:
        evaluation = evaluate_review_run(
            db,
            review_run=run,
            include_llm_judge=include_judge,
            judge_result=judge_result,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Evaluation failed: {str(exc)[:500]}")

    return _serialize_evaluation_response(db, evaluation)


@app.get("/review-runs/compare", response_model=ReviewRunCompareResponse)
def compare_review_runs_endpoint(
    run_a: int = Query(..., ge=1),
    run_b: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewRunCompareResponse:
    if run_a == run_b:
        raise HTTPException(status_code=400, detail="run_a and run_b must differ")

    row_a = _get_review_run_for_user(db, review_run_id=run_a, user_id=current_user.id)
    row_b = _get_review_run_for_user(db, review_run_id=run_b, user_id=current_user.id)
    if not row_a or not row_b:
        raise HTTPException(status_code=404, detail="Review run not found")

    result = compare_review_runs(db, run_a=row_a, run_b=row_b)
    if result.get("error"):
        return ReviewRunCompareResponse(
            run_a=run_a,
            run_b=run_b,
            error=str(result["error"]),
        )
    return ReviewRunCompareResponse(
        run_a=run_a,
        run_b=run_b,
        overall_quality_score_delta=result.get("overall_quality_score_delta"),
        evidence_coverage_delta=result.get("evidence_coverage_delta"),
        supported_paragraph_ratio_delta=result.get("supported_paragraph_ratio_delta"),
    )


@app.get("/review-runs/{review_run_id}/evaluation/export")
def export_review_run_evaluation(
    review_run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    run = _get_review_run_for_user(db, review_run_id=review_run_id, user_id=current_user.id)
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    payload = export_review_evaluation_bundle(db, review_run=run)
    if payload.get("error"):
        raise HTTPException(status_code=404, detail=str(payload["error"]))
    return payload


@app.get("/review-runs/{review_run_id}/evaluation", response_model=ReviewEvaluationResponse)
def get_review_run_evaluation(
    review_run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewEvaluationResponse:
    run = _get_review_run_for_user(db, review_run_id=review_run_id, user_id=current_user.id)
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    evaluation = (
        db.query(ReviewEvaluationRun)
        .filter(ReviewEvaluationRun.review_run_id == run.id)
        .order_by(ReviewEvaluationRun.created_at.desc())
        .first()
    )
    if not evaluation:
        raise HTTPException(status_code=404, detail="Evaluation not found")

    return _serialize_evaluation_response(db, evaluation)


@app.post("/review-runs/{review_run_id}/feedback", response_model=ReviewHumanFeedbackResponse)
def save_review_feedback_endpoint(
    review_run_id: int,
    payload: ReviewHumanFeedbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewHumanFeedbackResponse:
    run = _get_review_run_for_user(db, review_run_id=review_run_id, user_id=current_user.id)
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    if payload.evaluation_run_id:
        evaluation = (
            db.query(ReviewEvaluationRun)
            .filter(
                ReviewEvaluationRun.id == payload.evaluation_run_id,
                ReviewEvaluationRun.review_run_id == run.id,
                ReviewEvaluationRun.user_id == current_user.id,
            )
            .first()
        )
        if not evaluation:
            raise HTTPException(status_code=404, detail="Evaluation not found")

    try:
        feedback = save_review_feedback(
            db,
            review_run=run,
            user_id=current_user.id,
            evaluation_run_id=payload.evaluation_run_id,
            rating_overall=payload.rating_overall,
            rating_structure=payload.rating_structure,
            rating_evidence=payload.rating_evidence,
            rating_writing=payload.rating_writing,
            rating_citation_quality=payload.rating_citation_quality,
            accepted=payload.accepted,
            edited=payload.edited,
            feedback_text=payload.feedback_text,
            edited_review=payload.edited_review,
            issue_tags=payload.issue_tags,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return ReviewHumanFeedbackResponse(**serialize_review_feedback(feedback))


@app.get("/review-runs", response_model=ReviewRunListResponse)
def list_review_runs(
    topic_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewRunListResponse:
    q = db.query(ReviewRun).filter(ReviewRun.user_id == current_user.id)

    if topic_id is not None:
        q = q.filter(ReviewRun.topic_id == topic_id)
    if status:
        q = q.filter(ReviewRun.status == status)

    total = q.count()
    runs = (
        q.options(joinedload(ReviewRun.topic))
        .order_by(ReviewRun.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    items = [ReviewRunSummaryResponse(**serialize_review_run_summary(r)) for r in runs]
    return ReviewRunListResponse(items=items, total=total, limit=limit, offset=offset)


@app.get("/review-runs/{review_run_id}", response_model=ReviewRunDetailResponse)
def get_review_run(
    review_run_id: int,
    include_traces: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReviewRunDetailResponse:
    run = (
        db.query(ReviewRun)
        .options(
            joinedload(ReviewRun.evidence_items),
            joinedload(ReviewRun.section_drafts),
            joinedload(ReviewRun.topic),
        )
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    trace_rows: list[LLMTrace] = []
    if include_traces:
        trace_rows = (
            db.query(LLMTrace)
            .filter(
                LLMTrace.review_run_id == run.id,
                LLMTrace.user_id == current_user.id,
            )
            .order_by(LLMTrace.created_at.asc(), LLMTrace.id.asc())
            .all()
        )

    latest_evaluation = (
        db.query(ReviewEvaluationRun)
        .filter(ReviewEvaluationRun.review_run_id == run.id)
        .order_by(ReviewEvaluationRun.created_at.desc())
        .first()
    )

    return ReviewRunDetailResponse(
        **serialize_review_run_detail(
            run, traces=trace_rows, latest_evaluation=latest_evaluation
        )
    )


@app.get("/review-runs/{review_run_id}/traces", response_model=list[ReviewLLMTraceResponse])
def get_review_run_traces(
    review_run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ReviewLLMTraceResponse]:
    run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    rows = (
        db.query(LLMTrace)
        .filter(
            LLMTrace.review_run_id == review_run_id,
            LLMTrace.user_id == current_user.id,
        )
        .order_by(LLMTrace.created_at.asc(), LLMTrace.id.asc())
        .all()
    )

    return [ReviewLLMTraceResponse(**serialize_llm_trace(t)) for t in rows]


@app.delete("/review-runs/{review_run_id}")
def delete_review_run(
    review_run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == current_user.id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="Review run not found")

    db.query(LLMTrace).filter(
        LLMTrace.review_run_id == review_run_id,
        LLMTrace.user_id == current_user.id,
    ).delete(synchronize_session=False)

    db.query(ReviewSectionDraft).filter(
        ReviewSectionDraft.review_run_id == review_run_id
    ).delete(synchronize_session=False)

    db.query(ReviewEvidence).filter(
        ReviewEvidence.review_run_id == review_run_id
    ).delete(synchronize_session=False)

    db.delete(run)
    db.commit()

    return {"status": "deleted", "review_run_id": review_run_id}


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


# Query Planning Endpoints

@app.post("/query-plan", response_model=QueryPlanResponse)
def create_query_plan(
    payload: QueryPlanRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> QueryPlanResponse:
    """Create a query plan preview before search."""
    topic = db.query(ResearchTopic).filter(
        ResearchTopic.id == payload.topic_id,
        ResearchTopic.user_id == current_user.id,
    ).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    if payload.search_mode == "paper_aware" and not payload.paper_context_id:
        raise HTTPException(status_code=400, detail="paper_context_id is required for paper_aware mode.")

    preview_paper: PaperProfile | None = None
    preview_ctx: int | None = None
    if payload.search_mode == "paper_aware" and payload.paper_context_id:
        preview_paper = _load_or_extract_paper_profile(
            db=db,
            current_user=current_user,
            topic=topic,
            paper_context_id=payload.paper_context_id,
        )
        preview_ctx = payload.paper_context_id
    elif payload.search_mode == "hybrid" and payload.paper_context_id:
        preview_paper = _load_or_extract_paper_profile(
            db=db,
            current_user=current_user,
            topic=topic,
            paper_context_id=payload.paper_context_id,
        )
        preview_ctx = payload.paper_context_id

    relation_types = [str(x) for x in (payload.relation_types or [])]

    effective_query = (payload.original_query or "").strip()
    include_original_variant = True

    if payload.search_mode == "paper_aware" and preview_paper is not None and not effective_query:
        effective_query = _paper_profile_default_query(preview_paper)
        include_original_variant = False

    start_ms = int(time.time() * 1000)
    try:
        plan = build_query_plan(
            topic_title=topic.title,
            topic_description=topic.description,
            original_query=effective_query,
            search_mode=payload.search_mode,
            paper_profile=preview_paper,
            clarifying_answers=payload.clarifying_answers or {},
            relation_types=relation_types,
            max_query_variants=payload.max_query_variants,
            include_original_variant=include_original_variant,
        )
        plan = _coerce_pdf_only_original_types(plan, include_original_variant=include_original_variant)
        log_llm_trace(
            db,
            search_run_id=None,
            user_id=current_user.id,
            topic_id=topic.id,
            stage="query_planning_preview",
            model=settings.openai_chat_model,
            input_data={
                "original_query": effective_query,
                "search_mode": payload.search_mode,
                "topic_title": topic.title,
                "relation_types": relation_types,
                "paper_context_id": preview_ctx,
                "include_original_variant": include_original_variant,
            },
            output_data=plan.model_dump(),
            latency_ms=int(time.time() * 1000) - start_ms,
        )
    except Exception as e:
        plan = build_fallback_query_plan(
            original_query=effective_query,
            topic_description=topic.description,
            paper_profile=preview_paper,
            include_original_variant=include_original_variant,
        )
        plan.warnings.append(f"Query planning error: {e}")
        plan = _coerce_pdf_only_original_types(plan, include_original_variant=include_original_variant)
        log_llm_trace(
            db,
            search_run_id=None,
            user_id=current_user.id,
            topic_id=topic.id,
            stage="query_planning_preview",
            model=settings.openai_chat_model,
            input_data={
                "original_query": effective_query,
                "search_mode": payload.search_mode,
                "topic_title": topic.title,
                "relation_types": relation_types,
                "paper_context_id": preview_ctx,
                "include_original_variant": include_original_variant,
            },
            output_data=plan.model_dump(),
            latency_ms=int(time.time() * 1000) - start_ms,
            error=str(e),
        )

    db.add(
        QueryPlanLog(
            user_id=current_user.id,
            topic_id=topic.id,
            plan_json=_query_plan_log_payload(
                plan,
                payload.search_mode,
                preview_ctx,
                clarifying_answers=payload.clarifying_answers,
                relation_types=relation_types,
            ),
            original_query=effective_query,
            search_mode=payload.search_mode,
        )
    )
    db.commit()

    return QueryPlanResponse(plan=plan)


@app.post("/paper-context/upload", response_model=PaperContextResponse)
def upload_paper_context(
    topic_id: int = Query(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaperContextResponse:
    """Upload a PDF paper for context-aware search."""
    topic = db.query(ResearchTopic).filter(
        ResearchTopic.id == topic_id,
        ResearchTopic.user_id == current_user.id,
    ).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename provided")
    
    try:
        # Read file content
        file_content = file.file.read()
        file.file.seek(0)  # Reset for potential retry
        
        # Validate PDF
        is_valid, error_msg = validate_pdf_file(file_content, file.filename or "")
        if not is_valid:
            raise HTTPException(status_code=400, detail=error_msg)
        
        # Extract text
        extracted_text = extract_pdf_text_from_upload(file_content, file.filename or "")
        
        if not extracted_text or len(extracted_text.strip()) < 500:
            raise HTTPException(
                status_code=400,
                detail="The uploaded PDF does not contain enough extractable text (minimum ~500 characters).",
            )

        paper_profile = extract_paper_profile(
            topic_title=topic.title,
            topic_description=topic.description,
            filename=file.filename or "unknown.pdf",
            pdf_text=extracted_text,
        )

        paper_ctx = PaperContext(
            user_id=current_user.id,
            topic_id=topic.id,
            filename=file.filename or "unknown.pdf",
            extracted_text=extracted_text,
            paper_profile_json=paper_profile.model_dump_json(),
        )
        
        db.add(paper_ctx)
        db.commit()
        db.refresh(paper_ctx)
        
        return PaperContextResponse(
            id=paper_ctx.id,
            topic_id=paper_ctx.topic_id,
            filename=paper_ctx.filename,
            extracted_text_length=len(paper_ctx.extracted_text),
            created_at=paper_ctx.created_at,
            paper_profile=paper_profile,
        )
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"PDF upload failed: {str(e)}")
