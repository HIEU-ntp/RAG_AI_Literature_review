from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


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
    query: str = Field(min_length=5)
    top_k: int = Field(default=10, ge=1, le=50)
    search_mode: SearchMode = Field(default="simple_live")
    use_personalization: bool = Field(default=True, description="Whether to apply user profile personalization")
    use_query_planning: bool = Field(default=False, description="Enable LLM query planning for expanded search")
    excluded_keywords: list[str] = Field(default_factory=list, description="Keyword filters to ignore for this search")
    ai_extracted_keywords: list[str] = Field(default_factory=list, description="AI extracted keywords from the query")
    paper_context_id: int | None = Field(default=None, description="Paper context ID for paper_aware mode")
    relation_types: list[RelationType] = Field(default_factory=list, description="Requested relation types for paper_aware mode")
    clarifying_answers: dict[str, str] = Field(default_factory=dict, description="Answers to clarifying questions")
    max_candidates_per_query: int = Field(default=20, ge=5, le=50, description="Max candidates per query variant")


class UserProfileResponse(BaseModel):
    keywords: dict[str, float]
    embedding: list[float]


class ScoreBreakdown(BaseModel):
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
    relevance_summary: str = ""  # Optional, computed on-demand in save endpoint
    citation_bibtex: str = ""  # Optional, computed in save endpoint
    matched_chunk: str = ""
    matched_chunk_count: int = 0
    score_breakdown: ScoreBreakdown = ScoreBreakdown()


class SearchResponse(BaseModel):
    query: str
    results: list[PaperResult]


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


# Query Planning Schemas
class ClarifyingQuestion(BaseModel):
    id: str = Field(min_length=1)
    question: str = Field(min_length=10)
    required: bool = Field(default=False)


class QueryFacet(BaseModel):
    name: str = Field(min_length=1)
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    keywords: list[str] = Field(default_factory=list)


class QueryVariant(BaseModel):
    query: str = Field(min_length=2)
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
    query_variants: list[QueryVariant]
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    warnings: list[str] = Field(default_factory=list)


class QueryPlanRequest(BaseModel):
    topic_id: int
    original_query: str = Field(min_length=5)
    clarifying_answers: dict[str, str] = Field(default_factory=dict)
    relation_types: list[RelationType] = Field(default_factory=list)
    max_query_variants: int = Field(default=8, ge=1, le=15)


class QueryPlanResponse(BaseModel):
    plan: QueryPlan


class PaperProfile(BaseModel):
    title: str = ""
    abstract: str = ""
    problem: str = ""
    task: str = ""
    methods: list[str] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    baselines: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    key_terms: list[str] = Field(default_factory=list)
    search_intent_suggestions: list[str] = Field(default_factory=list)


class PaperContextResponse(BaseModel):
    id: int
    topic_id: int
    filename: str
    extracted_text_length: int
    created_at: datetime
