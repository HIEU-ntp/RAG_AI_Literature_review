from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


SearchMode = Literal["simple_live", "llm_text", "paper_aware", "hybrid"]
RelationType = Literal[
    "same_problem",
    "same_method",
    "same_dataset",
    "improve_limitation",
    "compare_baseline",
    "survey_background",
    "recent_extensions",
    "opposite_or_contrastive",
]


class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=255)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MeResponse(BaseModel):
    id: int
    email: EmailStr
    full_name: str
    is_admin: bool
    is_active: bool


class TopicCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str = Field(min_length=5)


class TopicResponse(BaseModel):
    id: int
    title: str
    description: str
    review: str = ""


class TopicUpdateReviewRequest(BaseModel):
    review: str = ""


class KeywordExtractRequest(BaseModel):
    query: str = Field(min_length=1)


class KeywordExtractResponse(BaseModel):
    keywords: list[str]


class AnnotationKeywordsResponse(BaseModel):
    keywords: list[str]


class SearchRequest(BaseModel):
    topic_id: int
    query: str | None = Field(default=None)
    top_k: int = Field(default=10, ge=1, le=50)
    search_mode: SearchMode = Field(default="simple_live")
    use_personalization: bool = Field(default=True, description="Whether to apply user profile personalization")
    use_query_planning: bool = Field(default=False, description="Enable LLM query planning for expanded search")
    excluded_keywords: list[str] = Field(default_factory=list, description="Keyword filters to ignore for this search")
    ai_extracted_keywords: list[str] = Field(default_factory=list, description="AI extracted keywords from the query")
    paper_context_id: int | None = Field(default=None, description="Paper context ID for paper_aware mode")
    relation_types: list[RelationType] = Field(default_factory=list, description="Requested relation types for paper_aware mode")
    clarifying_answers: dict[str, Any] = Field(default_factory=dict, description="Answers to clarifying questions")
    max_candidates_per_query: int = Field(default=20, ge=5, le=50, description="Max candidates per query variant")
    max_query_variants: int = Field(default=8, ge=1, le=15, description="Max LLM-generated query variants")
    query_plan_override: dict[str, Any] | None = Field(
        default=None,
        description="Client-approved QueryPlan JSON; skips LLM replanning when set",
    )

    @model_validator(mode="after")
    def validate_query_by_search_mode(self):
        q = (self.query or "").strip()

        if self.search_mode == "paper_aware":
            if not self.paper_context_id:
                raise ValueError("paper_context_id is required for paper_aware mode.")
            self.query = q or None
            return self

        if not q:
            raise ValueError("Query cannot be blank unless search_mode='paper_aware'.")

        self.query = q
        return self

    @field_validator("search_mode", mode="before")
    @classmethod
    def coerce_legacy_search_mode(cls, v):
        if v == "live":
            return "simple_live"
        return v


class UserProfileResponse(BaseModel):
    keywords: dict[str, float]
    embedding: list[float]


class ScoreBreakdown(BaseModel):
    mode: str = ""
    base_score: float = 0.0
    embedding_score: float = 0.0
    topic_profile_score: float = 0.0
    keyword_score: float = 0.0
    ai_keyword_score: float = 0.0
    original_query_score: float = 0.0
    expanded_query_score: float = 0.0
    facet_coverage_score: float = 0.0
    paper_profile_score: float = 0.0
    relation_score: float = 0.0
    recency_score: float = 0.0
    final_score: float = 0.0
    weights: dict[str, float] = {}
    matched_facets: list[str] = Field(default_factory=list)


class PaperResult(BaseModel):
    provider: str
    provider_id: str
    title: str
    abstract: str
    year: str
    authors: str
    url: str
    venue: str
    relevance_score: float
    relevance_summary: str = ""
    citation_bibtex: str = ""
    matched_chunk: str = ""
    matched_chunk_count: int = 0
    score_breakdown: ScoreBreakdown = ScoreBreakdown()
    matched_query_variants: list[dict] = Field(default_factory=list)


class SearchResponse(BaseModel):
    query: str
    results: list[PaperResult]
    search_mode: str = "simple_live"
    query_plan: QueryPlan | None = None
    warnings: list[str] = Field(default_factory=list)
    search_run_id: int | None = None


class SaveReadingRequest(BaseModel):
    topic_id: int
    provider: str
    provider_id: str
    title: str
    abstract: str = ""
    year: str = ""
    authors: str = ""
    url: str = ""
    venue: str = ""
    relevance_score: float = 0.0
    relevance_summary: str = ""
    citation_bibtex: str = ""
    search_run_id: int | None = None


class AnnotationRequest(BaseModel):
    note: str = Field(min_length=1)


class AnnotationResponse(BaseModel):
    id: int
    note: str
    created_at: datetime


class ReadingItemResponse(BaseModel):
    id: int
    topic_id: int
    relevance_score: float
    relevance_summary: str
    title: str
    abstract: str = ""
    authors: str
    year: str
    venue: str
    url: str
    citation_bibtex: str
    annotations: list[AnnotationResponse]


class LiteratureReviewRequest(BaseModel):
    topic_id: int


class LiteratureReviewResponse(BaseModel):
    topic_id: int
    topic_title: str
    paper_count: int
    review: str
    cached: bool = False


class ReviewRetrievalConfig(BaseModel):
    chunk_k_per_paper: int = 3
    use_fulltext: bool = True
    use_abstract_fallback: bool = True


class ReviewBudgetConfig(BaseModel):
    max_papers: int | None = None
    max_sections: int | None = None
    chunk_k_per_paper: int | None = None
    full_extraction_threshold: float | None = None
    short_extraction_threshold: float | None = None
    enable_cache: bool = True
    force_refresh_evidence: bool = False
    include_metadata_only: bool = True
    enforce_cost_limit: bool = True
    max_estimated_cost_usd: float | None = None


class ReviewPlanSection(BaseModel):
    title: str
    purpose: str = ""
    questions: list[str] = Field(default_factory=list)
    evidence_ids: list[int] = Field(default_factory=list)


class ReviewPlanPrepareRequest(BaseModel):
    topic_id: int
    mode: str = "evidence_first"
    max_papers: int | None = None
    max_sections: int = Field(default=5)
    retrieval: ReviewRetrievalConfig = Field(default_factory=ReviewRetrievalConfig)
    budget: ReviewBudgetConfig = Field(default_factory=ReviewBudgetConfig)


class ReviewPlanPrepareResponse(BaseModel):
    review_run_id: int
    topic_id: int
    topic_title: str
    status: str
    plan_status: str
    paper_count: int
    evidence_count: int
    plan: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    evidence: list[ReviewEvidenceResponse] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    cached_evidence_count: int = 0
    budget: dict[str, Any] = Field(default_factory=dict)
    cache: dict[str, Any] = Field(default_factory=dict)
    cost: dict[str, Any] = Field(default_factory=dict)


class ReviewPlanApprovalRequest(BaseModel):
    plan: dict[str, Any]
    approval_notes: str = ""


class ReviewPlanApprovalResponse(BaseModel):
    review_run_id: int
    status: str
    plan_status: str
    approved_plan: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class ReviewGenerateFromPlanRequest(BaseModel):
    save_to_topic: bool = True
    force: bool = False


class ReviewGapResponse(BaseModel):
    id: int
    gap_type: str
    section_title: str = ""
    description: str
    rationale: str = ""
    severity: float = 0.0
    suggested_queries: list[str] = Field(default_factory=list)
    related_evidence_ids: list[int] = Field(default_factory=list)
    status: str = "open"


class ReviewExpansionQueryResponse(BaseModel):
    id: int
    gap_id: int | None = None
    query_text: str
    rationale: str = ""
    priority: int = 1
    provider: str = "multi"
    status: str = "pending"
    candidate_count: int = 0
    selected_count: int = 0


class ReviewExpansionCandidateResponse(BaseModel):
    id: int
    expansion_query_id: int
    provider: str = ""
    provider_id: str = ""
    title: str
    abstract: str = ""
    authors: str = ""
    year: str = ""
    venue: str = ""
    url: str = ""
    relevance_score: float = 0.0
    rationale: str = ""
    status: str = "suggested"
    reading_list_item_id: int | None = None
    review_evidence_id: int | None = None


class ReviewGapDetectionRequest(BaseModel):
    max_gaps: int = 5
    min_severity: float | None = None


class ReviewGapDetectionResponse(BaseModel):
    review_run_id: int
    gaps: list[ReviewGapResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ReviewExpansionSearchRequest(BaseModel):
    max_queries: int = 3
    max_candidates_per_query: int = 5
    min_gap_severity: float | None = None


class ReviewExpansionSearchResponse(BaseModel):
    review_run_id: int
    queries: list[ReviewExpansionQueryResponse] = Field(default_factory=list)
    candidates: list[ReviewExpansionCandidateResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ReviewExpansionApprovalRequest(BaseModel):
    candidate_ids: list[int]
    max_approved_extra_papers: int | None = None
    add_to_reading_list: bool = True
    extract_evidence: bool = True


class ReviewExpansionApprovalResponse(BaseModel):
    review_run_id: int
    approved_count: int
    added_to_reading_list_count: int
    evidence_created_count: int
    candidates: list[ReviewExpansionCandidateResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ReviewPlanRefreshAfterExpansionRequest(BaseModel):
    max_sections: int = 5
    replace_existing_plan: bool = True


class ReviewPlanRefreshAfterExpansionResponse(BaseModel):
    review_run_id: int
    plan: dict[str, Any] = Field(default_factory=dict)
    gaps: list[ReviewGapResponse] = Field(default_factory=list)
    evidence_count: int
    warnings: list[str] = Field(default_factory=list)


class ReviewEvaluationRequest(BaseModel):
    include_llm_judge: bool = False
    force: bool = False


class ReviewMetricResponse(BaseModel):
    metric_name: str
    metric_value: float
    metric: dict[str, Any] = Field(default_factory=dict)


class ReviewEvaluationResponse(BaseModel):
    id: int
    review_run_id: int
    status: str
    evaluator_version: str
    include_llm_judge: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    judge: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    metric_items: list[ReviewMetricResponse] = Field(default_factory=list)
    created_at: datetime | None = None
    latency_ms: int = 0


class ReviewEvaluationSummaryResponse(BaseModel):
    id: int
    status: str = "completed"
    evaluator_version: str = "review_eval_v1"
    include_llm_judge: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime | None = None


class ReviewHumanFeedbackRequest(BaseModel):
    evaluation_run_id: int | None = None
    rating_overall: int | None = None
    rating_structure: int | None = None
    rating_evidence: int | None = None
    rating_writing: int | None = None
    rating_citation_quality: int | None = None
    accepted: bool | None = None
    edited: bool = False
    feedback_text: str = ""
    edited_review: str = ""
    issue_tags: list[str] = Field(default_factory=list)


class ReviewRunCompareResponse(BaseModel):
    run_a: int
    run_b: int
    overall_quality_score_delta: float | None = None
    evidence_coverage_delta: float | None = None
    supported_paragraph_ratio_delta: float | None = None
    error: str | None = None


class ReviewHumanFeedbackResponse(BaseModel):
    id: int
    review_run_id: int
    evaluation_run_id: int | None = None
    rating_overall: int | None = None
    rating_structure: int | None = None
    rating_evidence: int | None = None
    rating_writing: int | None = None
    rating_citation_quality: int | None = None
    accepted: bool | None = None
    edited: bool = False
    feedback_text: str = ""
    edited_review: str = ""
    issue_tags: list[str] = Field(default_factory=list)
    created_at: datetime | None = None


class LiteratureReviewV2Request(BaseModel):
    topic_id: int
    mode: str = "evidence_first"
    max_papers: int | None = None
    max_sections: int = Field(default=5)
    save_to_topic: bool = True
    retrieval: ReviewRetrievalConfig = Field(default_factory=ReviewRetrievalConfig)
    budget: ReviewBudgetConfig = Field(default_factory=ReviewBudgetConfig)


class ReviewEvidenceResponse(BaseModel):
    id: int
    paper_id: int | None = None
    reading_list_item_id: int | None = None
    title: str
    year: str = ""
    confidence: float = 0.0
    evidence: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class ReviewSectionDraftResponse(BaseModel):
    id: int
    section_order: int
    title: str
    purpose: str = ""
    questions: list[str] = Field(default_factory=list)
    evidence_ids: list[int] = Field(default_factory=list)
    section_text: str = ""
    citations: list[dict[str, Any]] = Field(default_factory=list)
    verification: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    status: str = "drafted"


class ReviewLLMTraceResponse(BaseModel):
    id: int
    stage: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    error: str = ""
    input: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class ReviewRunSummaryResponse(BaseModel):
    id: int
    topic_id: int
    topic_title: str = ""
    mode: str
    model: str
    status: str
    plan_status: str = ""
    generated_from_approved_plan: bool = False
    paper_count: int = 0
    evidence_count: int = 0
    section_count: int = 0
    created_at: datetime | None = None
    finished_at: datetime | None = None
    latency_ms: int = 0
    metrics: dict[str, Any] = Field(default_factory=dict)
    cost: dict[str, Any] = Field(default_factory=dict)
    budget: dict[str, Any] = Field(default_factory=dict)
    cache: dict[str, Any] = Field(default_factory=dict)
    review_preview: str = ""


class ReviewRunListResponse(BaseModel):
    items: list[ReviewRunSummaryResponse]
    total: int
    limit: int
    offset: int


class LiteratureReviewV2Response(BaseModel):
    review_run_id: int
    topic_id: int
    topic_title: str
    paper_count: int
    evidence_count: int
    section_count: int = 0
    mode: str
    status: str
    review: str
    plan: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    cached_evidence_count: int = 0
    sections: list[ReviewSectionDraftResponse] = Field(default_factory=list)
    budget: dict[str, Any] = Field(default_factory=dict)
    cache: dict[str, Any] = Field(default_factory=dict)
    cost: dict[str, Any] = Field(default_factory=dict)


class ReviewRunDetailResponse(BaseModel):
    id: int
    topic_id: int
    topic_title: str
    mode: str
    model: str
    status: str
    error: str = ""
    plan_status: str = ""
    approved_plan: dict[str, Any] = Field(default_factory=dict)
    approval_notes: str = ""
    approved_at: datetime | None = None
    generated_from_approved_plan: bool = False
    paper_count: int
    evidence_count: int
    section_count: int = 0
    final_review: str
    plan: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    cost: dict[str, Any] = Field(default_factory=dict)
    budget: dict[str, Any] = Field(default_factory=dict)
    cache: dict[str, Any] = Field(default_factory=dict)
    request: dict[str, Any] = Field(default_factory=dict)
    evidence: list[ReviewEvidenceResponse] = Field(default_factory=list)
    sections: list[ReviewSectionDraftResponse] = Field(default_factory=list)
    traces: list[ReviewLLMTraceResponse] = Field(default_factory=list)
    latest_evaluation: ReviewEvaluationSummaryResponse | None = None
    created_at: datetime | None = None
    finished_at: datetime | None = None
    latency_ms: int = 0


class AdminUserResponse(BaseModel):
    id: int
    email: EmailStr
    full_name: str
    is_admin: bool
    is_active: bool
    created_at: datetime
    topic_count: int
    reading_item_count: int


class AdminUserUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=255)
    is_admin: bool | None = None
    is_active: bool | None = None


ClarifyingAnswerType = Literal["single_choice", "multi_choice", "free_text"]


class ClarifyingQuestion(BaseModel):
    id: str = Field(min_length=1)
    question: str = Field(min_length=3)
    reason: str = ""
    options: list[str] = Field(default_factory=list)
    required: bool = Field(default=False)
    expected_answer_type: ClarifyingAnswerType = "free_text"


class QueryFacet(BaseModel):
    name: str = Field(min_length=1)
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    keywords: list[str] = Field(default_factory=list)


class QueryVariant(BaseModel):
    query: str = Field(min_length=1)
    type: str = Field(default="expanded")
    priority: float = Field(default=0.5, ge=0.0, le=1.0)
    rationale: str = Field(default="")
    avoid: list[str] = Field(default_factory=list)


class ResearchIntent(BaseModel):
    primary_goal: str = Field(min_length=5)
    problem_scope: str = Field(default="")
    key_terms: list[str] = Field(default_factory=list)
    facets: list[QueryFacet] = Field(default_factory=list)


class QueryPlan(BaseModel):
    plan_id: str = Field(min_length=1)
    research_intent: ResearchIntent
    clarifying_questions: list[ClarifyingQuestion] = Field(default_factory=list)
    query_variants: list[QueryVariant] = Field(default_factory=list)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def query_variants_nonempty(self) -> QueryPlan:
        if not self.query_variants:
            raise ValueError("QueryPlan must contain at least one query variant.")
        return self


class QueryPlanRequest(BaseModel):
    topic_id: int
    original_query: str | None = Field(default=None)
    search_mode: SearchMode = Field(default="llm_text")
    paper_context_id: int | None = None
    clarifying_answers: dict[str, Any] = Field(default_factory=dict)
    relation_types: list[RelationType] = Field(default_factory=list)
    max_query_variants: int = Field(default=8, ge=1, le=15)

    @model_validator(mode="after")
    def validate_original_query_by_search_mode(self):
        q = (self.original_query or "").strip()

        if self.search_mode == "paper_aware":
            if not self.paper_context_id:
                raise ValueError("paper_context_id is required for paper_aware mode.")
            self.original_query = q or None
            return self

        if not q:
            raise ValueError("original_query cannot be blank unless search_mode='paper_aware'.")

        self.original_query = q
        return self


class QueryPlanResponse(BaseModel):
    plan: QueryPlan


class PaperProfile(BaseModel):
    title: str = ""
    abstract: str = ""
    abstract_summary: str = ""
    problem: str = ""
    task: str = ""
    domain: str = ""
    methods: list[str] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    baselines: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    key_terms: list[str] = Field(default_factory=list)
    contributions: list[str] = Field(default_factory=list)
    future_work: list[str] = Field(default_factory=list)
    related_work_seeds: list[str] = Field(default_factory=list)
    search_intent_suggestions: list[str] = Field(default_factory=list)
    confidence: float = 0.0


class PaperContextResponse(BaseModel):
    id: int
    topic_id: int
    filename: str
    extracted_text_length: int
    created_at: datetime
    paper_profile: PaperProfile | None = None


class SearchRunSummaryResponse(BaseModel):
    id: int
    topic_id: int
    query: str
    search_mode: str
    status: str
    result_count: int
    latency_ms: int
    warnings: list[str] = Field(default_factory=list)
    error: str = ""
    started_at: datetime
    finished_at: datetime | None = None


class SearchResultLogResponse(BaseModel):
    id: int
    rank: int
    provider: str
    provider_id: str
    title: str
    abstract: str = ""
    year: str = ""
    authors: str = ""
    url: str = ""
    venue: str = ""
    relevance_score: float = 0.0
    relevance_summary: str = ""
    citation_bibtex: str = ""
    matched_chunk: str = ""
    matched_chunk_count: int = 0
    score_breakdown: dict[str, Any] = Field(default_factory=dict)
    matched_query_variants: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime


class QueryVariantTraceResponse(BaseModel):
    id: int
    query_variant: str
    variant_type: str
    priority: float
    provider: str
    raw_candidate_count: int
    filtered_candidate_count: int
    deduped_candidate_count: int
    latency_ms: int
    error: str = ""
    created_at: datetime


class LLMTraceResponse(BaseModel):
    id: int
    stage: str
    model: str
    input_json: dict[str, Any] = Field(default_factory=dict)
    output_json: dict[str, Any] = Field(default_factory=dict)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    error: str = ""
    created_at: datetime


class SearchRunDetailResponse(BaseModel):
    id: int
    topic_id: int
    query: str
    search_mode: str
    request_json: dict[str, Any] = Field(default_factory=dict)
    query_plan: dict[str, Any] | None = None
    paper_context_id: int | None = None
    status: str
    warnings: list[str] = Field(default_factory=list)
    error: str = ""
    result_count: int
    latency_ms: int
    started_at: datetime
    finished_at: datetime | None = None
    results: list[SearchResultLogResponse] = Field(default_factory=list)
    variant_traces: list[QueryVariantTraceResponse] = Field(default_factory=list)
    llm_traces: list[LLMTraceResponse] = Field(default_factory=list)
