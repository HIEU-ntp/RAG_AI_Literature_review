from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, String, Text, UniqueConstraint, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(default=False, index=True)
    is_active: Mapped[bool] = mapped_column(default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    topics: Mapped[list["ResearchTopic"]] = relationship(back_populates="user")
    events: Mapped[list["UserEvent"]] = relationship(back_populates="user")
    profile: Mapped["UserProfile | None"] = relationship(back_populates="user")
    paper_contexts: Mapped[list["PaperContext"]] = relationship(back_populates="user")
    query_plan_logs: Mapped[list["QueryPlanLog"]] = relationship(back_populates="user")
    search_runs: Mapped[list["SearchRun"]] = relationship(back_populates="user")
    review_runs: Mapped[list["ReviewRun"]] = relationship(back_populates="user")


class ResearchTopic(Base):
    __tablename__ = "research_topics"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text)
    review: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped[User] = relationship(back_populates="topics")
    searches: Mapped[list["SearchLog"]] = relationship(back_populates="topic")
    reading_items: Mapped[list["ReadingListItem"]] = relationship(back_populates="topic")
    search_runs: Mapped[list["SearchRun"]] = relationship(back_populates="topic")
    review_runs: Mapped[list["ReviewRun"]] = relationship(back_populates="topic")


class SearchLog(Base):
    __tablename__ = "search_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)
    query: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    topic: Mapped[ResearchTopic] = relationship(back_populates="searches")


class Paper(Base):
    __tablename__ = "papers"
    __table_args__ = (
        UniqueConstraint("provider", "provider_id", name="uq_provider_paper"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), index=True)
    provider_id: Mapped[str] = mapped_column(String(255), index=True)
    title: Mapped[str] = mapped_column(Text)
    abstract: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[str] = mapped_column(String(32), default="")
    authors: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, default="")
    venue: Mapped[str] = mapped_column(String(255), default="")
    citation_bibtex: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ReadingListItem(Base):
    __tablename__ = "reading_list_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), index=True)
    relevance_summary: Mapped[str] = mapped_column(Text, default="")
    relevance_score: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    topic: Mapped[ResearchTopic] = relationship(back_populates="reading_items")
    paper: Mapped[Paper] = relationship()
    annotations: Mapped[list["Annotation"]] = relationship(back_populates="item")


class UserEvent(Base):
    __tablename__ = "user_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("research_topics.id"), index=True, nullable=True)
    provider: Mapped[str] = mapped_column(String(64), default="")
    provider_id: Mapped[str] = mapped_column(String(255), default="")
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    weight: Mapped[float] = mapped_column(Float, default=0.0)
    query: Mapped[str] = mapped_column(Text, default="")
    search_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_runs.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    user: Mapped[User] = relationship(back_populates="events")


class UserProfile(Base):
    __tablename__ = "user_profiles"
    __table_args__ = (
        UniqueConstraint("user_id", "topic_id", name="uq_user_topic_profile"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)
    keyword_profile_json: Mapped[str] = mapped_column(Text, default="{}")
    embedding_profile_json: Mapped[str] = mapped_column(Text, default="[]")
    blocked_keywords_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped[User] = relationship(back_populates="profile")


class Annotation(Base):
    __tablename__ = "annotations"

    id: Mapped[int] = mapped_column(primary_key=True)
    reading_list_item_id: Mapped[int] = mapped_column(
        ForeignKey("reading_list_items.id"), index=True
    )
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    item: Mapped[ReadingListItem] = relationship(back_populates="annotations")


class PaperContext(Base):
    __tablename__ = "paper_contexts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    extracted_text: Mapped[str] = mapped_column(Text)
    paper_profile_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped[User] = relationship(back_populates="paper_contexts")
    topic: Mapped[ResearchTopic] = relationship()


class QueryPlanLog(Base):
    __tablename__ = "query_plan_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)
    plan_json: Mapped[str] = mapped_column(Text)
    original_query: Mapped[str] = mapped_column(Text)
    search_mode: Mapped[str] = mapped_column(String(64), default="llm_text")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped[User] = relationship(back_populates="query_plan_logs")
    topic: Mapped[ResearchTopic] = relationship()
    search_runs: Mapped[list["SearchRun"]] = relationship(back_populates="query_plan_log")


class SearchRun(Base):
    __tablename__ = "search_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    query: Mapped[str] = mapped_column(Text)
    search_mode: Mapped[str] = mapped_column(String(64), default="simple_live", index=True)

    # Full request payload, serialized as JSON text.
    request_json: Mapped[str] = mapped_column(Text, default="{}")

    # Optional links.
    query_plan_log_id: Mapped[int | None] = mapped_column(
        ForeignKey("query_plan_logs.id"), nullable=True, index=True
    )
    paper_context_id: Mapped[int | None] = mapped_column(
        ForeignKey("paper_contexts.id"), nullable=True, index=True
    )

    status: Mapped[str] = mapped_column(String(32), default="running", index=True)
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    error: Mapped[str] = mapped_column(Text, default="")

    result_count: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)

    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped[User] = relationship(back_populates="search_runs")
    topic: Mapped[ResearchTopic] = relationship(back_populates="search_runs")
    query_plan_log: Mapped[QueryPlanLog | None] = relationship(back_populates="search_runs")
    results: Mapped[list["SearchResultLog"]] = relationship(
        back_populates="search_run", cascade="all, delete-orphan"
    )
    variant_traces: Mapped[list["QueryVariantTrace"]] = relationship(
        back_populates="search_run", cascade="all, delete-orphan"
    )
    llm_traces: Mapped[list["LLMTrace"]] = relationship(
        back_populates="search_run",
        cascade="all, delete-orphan",
        foreign_keys="LLMTrace.search_run_id",
    )


class SearchResultLog(Base):
    __tablename__ = "search_result_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    search_run_id: Mapped[int] = mapped_column(ForeignKey("search_runs.id"), index=True)

    rank: Mapped[int] = mapped_column(Integer, default=0, index=True)
    provider: Mapped[str] = mapped_column(String(64), default="", index=True)
    provider_id: Mapped[str] = mapped_column(String(255), default="", index=True)

    title: Mapped[str] = mapped_column(Text, default="")
    abstract: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[str] = mapped_column(String(32), default="")
    authors: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, default="")
    venue: Mapped[str] = mapped_column(String(255), default="")
    citation_bibtex: Mapped[str] = mapped_column(Text, default="")

    relevance_score: Mapped[float] = mapped_column(Float, default=0.0)
    relevance_summary: Mapped[str] = mapped_column(Text, default="")

    matched_chunk: Mapped[str] = mapped_column(Text, default="")
    matched_chunk_count: Mapped[int] = mapped_column(Integer, default=0)

    # Serialized JSON text.
    score_breakdown_json: Mapped[str] = mapped_column(Text, default="{}")
    matched_query_variants_json: Mapped[str] = mapped_column(Text, default="[]")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    search_run: Mapped[SearchRun] = relationship(back_populates="results")


class QueryVariantTrace(Base):
    __tablename__ = "query_variant_traces"

    id: Mapped[int] = mapped_column(primary_key=True)
    search_run_id: Mapped[int] = mapped_column(ForeignKey("search_runs.id"), index=True)

    query_variant: Mapped[str] = mapped_column(Text)
    variant_type: Mapped[str] = mapped_column(String(64), default="expanded", index=True)
    priority: Mapped[float] = mapped_column(Float, default=0.0)

    # Examples: semantic_scholar, arxiv, live_combined, qdrant, paper_profile_seed, fallback.
    provider: Mapped[str] = mapped_column(String(64), default="live_combined", index=True)

    raw_candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    filtered_candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    deduped_candidate_count: Mapped[int] = mapped_column(Integer, default=0)

    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    search_run: Mapped[SearchRun] = relationship(back_populates="variant_traces")


class LLMTrace(Base):
    __tablename__ = "llm_traces"

    id: Mapped[int] = mapped_column(primary_key=True)

    # search_run_id is nullable because /query-plan preview may happen before /search.
    search_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_runs.id"), nullable=True, index=True
    )
    review_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("review_runs.id"), nullable=True, index=True
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("research_topics.id"), nullable=True, index=True)

    # Examples: query_planning, paper_profile_extraction, relevance_summary, literature_review.
    stage: Mapped[str] = mapped_column(String(64), default="", index=True)
    model: Mapped[str] = mapped_column(String(128), default="")

    input_json: Mapped[str] = mapped_column(Text, default="{}")
    output_json: Mapped[str] = mapped_column(Text, default="{}")

    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)

    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    search_run: Mapped[SearchRun | None] = relationship(
        back_populates="llm_traces",
        foreign_keys="LLMTrace.search_run_id",
    )
    review_run: Mapped["ReviewRun | None"] = relationship(
        back_populates="llm_traces",
        foreign_keys="LLMTrace.review_run_id",
    )


class ReviewRun(Base):
    __tablename__ = "review_runs"

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    mode: Mapped[str] = mapped_column(String(64), default="evidence_first", index=True)
    model: Mapped[str] = mapped_column(String(128), default="gpt-4o-mini")

    status: Mapped[str] = mapped_column(String(32), default="running", index=True)
    error: Mapped[str] = mapped_column(Text, default="")

    paper_count: Mapped[int] = mapped_column(Integer, default=0)
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    section_count: Mapped[int] = mapped_column(Integer, default=0)

    request_json: Mapped[str] = mapped_column(Text, default="{}")
    plan_json: Mapped[str] = mapped_column(Text, default="{}")
    plan_status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    approved_plan_json: Mapped[str] = mapped_column(Text, default="{}")
    approval_notes: Mapped[str] = mapped_column(Text, default="")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    generated_from_approved_plan: Mapped[bool] = mapped_column(default=False)
    evidence_summary_json: Mapped[str] = mapped_column(Text, default="[]")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    cost_json: Mapped[str] = mapped_column(Text, default="{}")

    final_review: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)

    user: Mapped["User"] = relationship(back_populates="review_runs")
    topic: Mapped["ResearchTopic"] = relationship(back_populates="review_runs")

    evidence_items: Mapped[list["ReviewEvidence"]] = relationship(
        back_populates="review_run",
        cascade="all, delete-orphan",
    )

    section_drafts: Mapped[list["ReviewSectionDraft"]] = relationship(
        back_populates="review_run",
        cascade="all, delete-orphan",
    )

    llm_traces: Mapped[list["LLMTrace"]] = relationship(
        back_populates="review_run",
        foreign_keys="LLMTrace.review_run_id",
    )


class ReviewEvidence(Base):
    __tablename__ = "review_evidence"

    id: Mapped[int] = mapped_column(primary_key=True)

    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    reading_list_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("reading_list_items.id"), nullable=True, index=True
    )
    paper_id: Mapped[int | None] = mapped_column(ForeignKey("papers.id"), nullable=True, index=True)

    prompt_version: Mapped[str] = mapped_column(String(64), default="evidence_card_v1")
    source_hash: Mapped[str] = mapped_column(String(64), default="", index=True)

    title: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[str] = mapped_column(String(32), default="")
    authors: Mapped[str] = mapped_column(Text, default="")
    venue: Mapped[str] = mapped_column(String(255), default="")

    evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    source_chunks_json: Mapped[str] = mapped_column(Text, default="[]")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")

    confidence: Mapped[float] = mapped_column(Float, default=0.0)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    review_run: Mapped["ReviewRun"] = relationship(back_populates="evidence_items")
    reading_list_item: Mapped["ReadingListItem | None"] = relationship()
    paper: Mapped["Paper | None"] = relationship()


class ReviewEvidenceCache(Base):
    __tablename__ = "review_evidence_cache"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "paper_id",
            "source_hash",
            "prompt_version",
            "extraction_tier",
            name="uq_review_evidence_cache_user_paper_hash_version_tier",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int | None] = mapped_column(
        ForeignKey("research_topics.id"), nullable=True, index=True
    )

    paper_id: Mapped[int | None] = mapped_column(ForeignKey("papers.id"), nullable=True, index=True)
    reading_list_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("reading_list_items.id"),
        nullable=True,
        index=True,
    )

    source_hash: Mapped[str] = mapped_column(String(64), index=True)
    prompt_version: Mapped[str] = mapped_column(String(64), index=True)
    extraction_tier: Mapped[str] = mapped_column(String(32), default="full", index=True)

    title: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[str] = mapped_column(String(32), default="")
    authors: Mapped[str] = mapped_column(Text, default="")
    venue: Mapped[str] = mapped_column(String(255), default="")

    evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    source_chunks_json: Mapped[str] = mapped_column(Text, default="[]")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")

    confidence: Mapped[float] = mapped_column(Float, default=0.0)

    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReviewGap(Base):
    __tablename__ = "review_gaps"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    gap_type: Mapped[str] = mapped_column(String(64), default="coverage", index=True)
    section_title: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    rationale: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[float] = mapped_column(Float, default=0.0)

    suggested_queries_json: Mapped[str] = mapped_column(Text, default="[]")
    related_evidence_ids_json: Mapped[str] = mapped_column(Text, default="[]")

    status: Mapped[str] = mapped_column(String(32), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ReviewExpansionQuery(Base):
    __tablename__ = "review_expansion_queries"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)
    gap_id: Mapped[int | None] = mapped_column(ForeignKey("review_gaps.id"), nullable=True, index=True)

    query_text: Mapped[str] = mapped_column(Text, default="")
    rationale: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[int] = mapped_column(Integer, default=1, index=True)
    provider: Mapped[str] = mapped_column(String(64), default="multi")
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)

    candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    selected_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ReviewExpansionCandidate(Base):
    __tablename__ = "review_expansion_candidates"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    expansion_query_id: Mapped[int] = mapped_column(
        ForeignKey("review_expansion_queries.id"), index=True
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    provider: Mapped[str] = mapped_column(String(64), default="")
    provider_id: Mapped[str] = mapped_column(String(255), default="", index=True)

    title: Mapped[str] = mapped_column(Text, default="")
    abstract: Mapped[str] = mapped_column(Text, default="")
    authors: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[str] = mapped_column(String(32), default="")
    venue: Mapped[str] = mapped_column(String(255), default="")
    url: Mapped[str] = mapped_column(Text, default="")

    relevance_score: Mapped[float] = mapped_column(Float, default=0.0)
    rationale: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="suggested", index=True)

    reading_list_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("reading_list_items.id"), nullable=True, index=True
    )
    review_evidence_id: Mapped[int | None] = mapped_column(
        ForeignKey("review_evidence.id"), nullable=True, index=True
    )

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ReviewEvaluationRun(Base):
    __tablename__ = "review_evaluation_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    evaluator_version: Mapped[str] = mapped_column(String(64), default="review_eval_v1")
    include_llm_judge: Mapped[bool] = mapped_column(default=False)

    status: Mapped[str] = mapped_column(String(32), default="completed", index=True)
    error: Mapped[str] = mapped_column(Text, default="")

    summary_json: Mapped[str] = mapped_column(Text, default="{}")
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    judge_json: Mapped[str] = mapped_column(Text, default="{}")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)


class ReviewMetric(Base):
    __tablename__ = "review_metrics"

    id: Mapped[int] = mapped_column(primary_key=True)
    evaluation_run_id: Mapped[int] = mapped_column(
        ForeignKey("review_evaluation_runs.id"), index=True
    )
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    metric_name: Mapped[str] = mapped_column(String(128), index=True)
    metric_value: Mapped[float] = mapped_column(Float, default=0.0)
    metric_json: Mapped[str] = mapped_column(Text, default="{}")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ReviewHumanFeedback(Base):
    __tablename__ = "review_human_feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)
    evaluation_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("review_evaluation_runs.id"),
        nullable=True,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("research_topics.id"), index=True)

    rating_overall: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating_structure: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating_evidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating_writing: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating_citation_quality: Mapped[int | None] = mapped_column(Integer, nullable=True)

    accepted: Mapped[bool | None] = mapped_column(nullable=True)
    edited: Mapped[bool] = mapped_column(default=False)

    feedback_text: Mapped[str] = mapped_column(Text, default="")
    edited_review: Mapped[str] = mapped_column(Text, default="")

    issue_tags_json: Mapped[str] = mapped_column(Text, default="[]")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ReviewSectionDraft(Base):
    __tablename__ = "review_section_drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_run_id: Mapped[int] = mapped_column(ForeignKey("review_runs.id"), index=True)

    section_order: Mapped[int] = mapped_column(Integer, default=0, index=True)
    title: Mapped[str] = mapped_column(Text, default="")
    purpose: Mapped[str] = mapped_column(Text, default="")

    questions_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    citations_json: Mapped[str] = mapped_column(Text, default="[]")
    verification_json: Mapped[str] = mapped_column(Text, default="{}")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")

    section_text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="drafted", index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    review_run: Mapped["ReviewRun"] = relationship(back_populates="section_drafts")
