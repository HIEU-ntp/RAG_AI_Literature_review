from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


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
    search_mode: str = Field(default="live")
    use_personalization: bool = Field(default=True, description="Whether to apply user profile personalization")
    excluded_keywords: list[str] = Field(default_factory=list, description="Keyword filters to ignore for this search")
    ai_extracted_keywords: list[str] = Field(default_factory=list, description="AI extracted keywords from the query")


class UserProfileResponse(BaseModel):
    keywords: dict[str, float]
    embedding: list[float]


class ScoreBreakdown(BaseModel):
    base_score: float = 0.0
    embedding_score: float = 0.0
    keyword_score: float = 0.0
    ai_keyword_score: float = 0.0
    weights: dict[str, float] = {}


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
