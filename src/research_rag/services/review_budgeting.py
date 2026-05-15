from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..models import ReadingListItem
from ..settings import settings


@dataclass
class NormalizedReviewBudget:
    max_papers: int
    max_sections: int
    chunk_k_per_paper: int
    full_extraction_threshold: float
    short_extraction_threshold: float
    enable_cache: bool
    force_refresh_evidence: bool
    include_metadata_only: bool
    enforce_cost_limit: bool
    max_estimated_cost_usd: float


def _budget_get(request_budget: Any | None, key: str, default: Any = None) -> Any:
    if request_budget is None:
        return default
    if isinstance(request_budget, dict):
        return request_budget.get(key, default)
    return getattr(request_budget, key, default)


def normalize_review_budget(
    *,
    request_budget: Any | None = None,
    max_papers: int | None = None,
    max_sections: int | None = None,
    chunk_k_per_paper: int | None = None,
) -> NormalizedReviewBudget:
    resolved_max_papers = (
        _budget_get(request_budget, "max_papers")
        or max_papers
        or settings.review_default_max_papers
    )
    resolved_max_papers = max(1, min(int(resolved_max_papers), settings.review_hard_max_papers))

    resolved_max_sections = (
        _budget_get(request_budget, "max_sections")
        or max_sections
        or settings.review_default_max_sections
    )
    resolved_max_sections = max(1, min(int(resolved_max_sections), settings.review_hard_max_sections))

    resolved_chunk_k = (
        _budget_get(request_budget, "chunk_k_per_paper")
        or chunk_k_per_paper
        or settings.review_default_chunk_k_per_paper
    )
    resolved_chunk_k = max(1, min(int(resolved_chunk_k), settings.review_hard_chunk_k_per_paper))

    full_threshold = float(
        _budget_get(request_budget, "full_extraction_threshold")
        or settings.review_full_extraction_threshold
    )
    short_threshold = float(
        _budget_get(request_budget, "short_extraction_threshold")
        or settings.review_short_extraction_threshold
    )
    if full_threshold < short_threshold:
        full_threshold, short_threshold = short_threshold, full_threshold

    return NormalizedReviewBudget(
        max_papers=resolved_max_papers,
        max_sections=resolved_max_sections,
        chunk_k_per_paper=resolved_chunk_k,
        full_extraction_threshold=full_threshold,
        short_extraction_threshold=short_threshold,
        enable_cache=bool(
            _budget_get(request_budget, "enable_cache", settings.review_enable_evidence_cache)
        ),
        force_refresh_evidence=bool(_budget_get(request_budget, "force_refresh_evidence", False)),
        include_metadata_only=bool(_budget_get(request_budget, "include_metadata_only", True)),
        enforce_cost_limit=bool(_budget_get(request_budget, "enforce_cost_limit", True)),
        max_estimated_cost_usd=float(
            _budget_get(request_budget, "max_estimated_cost_usd")
            or settings.review_max_estimated_cost_usd
        ),
    )


def budget_to_dict(budget: NormalizedReviewBudget) -> dict:
    return {
        "max_papers": budget.max_papers,
        "max_sections": budget.max_sections,
        "chunk_k_per_paper": budget.chunk_k_per_paper,
        "full_extraction_threshold": budget.full_extraction_threshold,
        "short_extraction_threshold": budget.short_extraction_threshold,
        "enable_cache": budget.enable_cache,
        "force_refresh_evidence": budget.force_refresh_evidence,
        "include_metadata_only": budget.include_metadata_only,
        "enforce_cost_limit": budget.enforce_cost_limit,
        "max_estimated_cost_usd": budget.max_estimated_cost_usd,
    }


def rank_reading_list_items(items: list[ReadingListItem]) -> list[ReadingListItem]:
    def sort_key(item: ReadingListItem):
        relevance = float(item.relevance_score or 0.0)
        created = item.created_at or 0
        return (relevance, created)

    return sorted(items, key=sort_key, reverse=True)


def assign_extraction_tier(
    *,
    item: ReadingListItem,
    budget: NormalizedReviewBudget,
) -> str:
    relevance = float(item.relevance_score or 0.0)

    if relevance >= budget.full_extraction_threshold:
        return "full"

    if relevance >= budget.short_extraction_threshold:
        return "short"

    if budget.include_metadata_only:
        return "metadata_only"

    return "skipped"


def select_items_for_review(
    *,
    items: list[ReadingListItem],
    budget: NormalizedReviewBudget,
) -> list[tuple[ReadingListItem, str]]:
    ranked = rank_reading_list_items(items)[: budget.max_papers]

    selected: list[tuple[ReadingListItem, str]] = []
    for item in ranked:
        tier = assign_extraction_tier(item=item, budget=budget)
        if tier != "skipped":
            selected.append((item, tier))

    return selected


def estimate_review_cost_before_generation(
    *,
    selected_items: list[tuple[ReadingListItem, str]],
    max_sections: int,
) -> dict:
    tier_input_tokens = {
        "full": 2500,
        "short": 1200,
        "metadata_only": 300,
    }
    tier_output_tokens = {
        "full": 450,
        "short": 180,
        "metadata_only": 80,
    }

    prompt_tokens = 0
    completion_tokens = 0

    for _, tier in selected_items:
        prompt_tokens += tier_input_tokens.get(tier, 1000)
        completion_tokens += tier_output_tokens.get(tier, 200)

    prompt_tokens += 2500
    completion_tokens += 800

    prompt_tokens += max_sections * 2500
    completion_tokens += max_sections * 700

    prompt_tokens += max_sections * 1800
    completion_tokens += max_sections * 300

    estimated_cost_usd = (prompt_tokens / 1_000_000) * 0.15 + (completion_tokens / 1_000_000) * 0.60

    return {
        "estimated_prompt_tokens": prompt_tokens,
        "estimated_completion_tokens": completion_tokens,
        "estimated_total_tokens": prompt_tokens + completion_tokens,
        "estimated_cost_usd": round(estimated_cost_usd, 6),
        "pricing_note": "Rough pre-run estimate for GPT-4o-mini. Actual cost is computed from traces.",
    }
