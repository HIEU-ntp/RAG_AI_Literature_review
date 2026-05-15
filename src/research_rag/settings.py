from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        extra="ignore",
    )

    app_name: str = "Research RAG"
    app_secret: str = "please-change-this-dev-secret-to-a-long-random-value"
    jwt_exp_minutes: int = 60 * 24

    database_url: str = "sqlite:///./research_rag.db"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""
    qdrant_collection: str = "papers"
    qdrant_fulltext_collection: str = "paper_chunks"

    openai_api_key: str = ""
    openai_chat_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    openai_review_model: str = "gpt-4o-mini"
    openai_review_temperature: float = 0.2

    review_default_max_papers: int = 20
    review_hard_max_papers: int = 50
    review_default_max_sections: int = 5
    review_hard_max_sections: int = 6
    review_default_chunk_k_per_paper: int = 3
    review_hard_chunk_k_per_paper: int = 5
    review_full_extraction_threshold: float = 0.75
    review_short_extraction_threshold: float = 0.45
    review_enable_evidence_cache: bool = True
    review_cache_prompt_version: str = "evidence_card_v2"
    review_max_estimated_cost_usd: float = 0.10
    review_warn_estimated_cost_usd: float = 0.03

    review_enable_gap_detection: bool = True
    review_default_max_gaps: int = 5
    review_hard_max_gaps: int = 8
    review_default_max_expansion_queries: int = 3
    review_hard_max_expansion_queries: int = 5
    review_default_max_candidates_per_query: int = 5
    review_hard_max_candidates_per_query: int = 10
    review_default_max_approved_extra_papers: int = 5
    review_hard_max_approved_extra_papers: int = 10
    review_max_refinement_rounds: int = 1
    review_expansion_min_gap_severity: float = 0.45
    review_expansion_default_search_mode: str = "llm_text"
    review_expansion_auto_save_approved_papers: bool = True

    review_enable_llm_judge: bool = False
    review_judge_model: str = "gpt-4o-mini"
    review_judge_temperature: float = 0.1
    review_min_citation_coverage: float = 0.60
    review_min_evidence_coverage: float = 0.50
    review_max_unsupported_issue_rate: float = 0.20
    review_evaluation_default_include_llm_judge: bool = False
    review_evaluation_max_review_chars: int = 20000

    semantic_scholar_api_key: str = ""
    semantic_scholar_url: str = "https://api.semanticscholar.org/graph/v1"
    arxiv_url: str = "https://export.arxiv.org/api/query"
    library_catalog_api_url: str = ""
    enable_semantic_scholar: bool = True
    enable_arxiv: bool = True
    enable_library_catalog: bool = True
    use_local_seed_catalog: bool = True

    auth_dev_firebase_unverified_bypass: bool = False

    @field_validator(
        "openai_api_key",
        "qdrant_api_key",
        "semantic_scholar_api_key",
        mode="before",
    )
    @classmethod
    def strip_api_keys(cls, value: str) -> str:
        """Strip whitespace and newlines from API keys to avoid header encoding issues."""
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        if not isinstance(value, str):
            return value
        prefix = "sqlite:///./"
        if value.startswith(prefix):
            db_rel = value[len(prefix):]
            db_abs = (PROJECT_ROOT / db_rel).resolve()
            return f"sqlite:///{db_abs.as_posix()}"
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
