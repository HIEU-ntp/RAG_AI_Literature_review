from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import LLMTrace

MODEL_PRICING_USD_PER_1M = {
    "gpt-4o-mini": {
        "input": 0.15,
        "output": 0.60,
    }
}


def estimate_trace_cost_usd(
    *,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    pricing = MODEL_PRICING_USD_PER_1M.get(model)
    if not pricing:
        return 0.0

    input_cost = (prompt_tokens / 1_000_000.0) * pricing["input"]
    output_cost = (completion_tokens / 1_000_000.0) * pricing["output"]
    return input_cost + output_cost


def aggregate_review_run_cost(db: Session, *, review_run_id: int) -> dict:
    traces = (
        db.query(LLMTrace)
        .filter(LLMTrace.review_run_id == review_run_id)
        .all()
    )

    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_tokens = 0
    total_latency_ms = 0
    estimated_cost_usd = 0.0
    stages: dict[str, dict] = {}

    for trace in traces:
        prompt_tokens = int(getattr(trace, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(trace, "completion_tokens", 0) or 0)
        trace_total_tokens = int(getattr(trace, "total_tokens", 0) or 0)
        latency_ms = int(getattr(trace, "latency_ms", 0) or 0)
        model = getattr(trace, "model", "") or ""
        stage = getattr(trace, "stage", "unknown") or "unknown"

        total_prompt_tokens += prompt_tokens
        total_completion_tokens += completion_tokens
        total_tokens += trace_total_tokens
        total_latency_ms += latency_ms

        cost = estimate_trace_cost_usd(
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        estimated_cost_usd += cost

        if stage not in stages:
            stages[stage] = {
                "call_count": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "latency_ms": 0,
                "estimated_cost_usd": 0.0,
            }

        stages[stage]["call_count"] += 1
        stages[stage]["prompt_tokens"] += prompt_tokens
        stages[stage]["completion_tokens"] += completion_tokens
        stages[stage]["total_tokens"] += trace_total_tokens
        stages[stage]["latency_ms"] += latency_ms
        stages[stage]["estimated_cost_usd"] += cost

    return {
        "trace_count": len(traces),
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "total_tokens": total_tokens,
        "total_latency_ms": total_latency_ms,
        "estimated_cost_usd": round(estimated_cost_usd, 6),
        "stages": stages,
        "pricing_note": "Estimated from configured per-1M-token prices; actual billing may differ.",
    }


def build_cache_summary(
    *,
    evidence_count: int,
    cached_evidence_count: int,
    metadata_only_count: int = 0,
    short_count: int = 0,
    full_count: int = 0,
) -> dict:
    return {
        "evidence_count": evidence_count,
        "cached_evidence_count": cached_evidence_count,
        "new_evidence_count": max(0, evidence_count - cached_evidence_count),
        "cache_hit_rate": cached_evidence_count / evidence_count if evidence_count else 0.0,
        "tier_counts": {
            "full": full_count,
            "short": short_count,
            "metadata_only": metadata_only_count,
        },
    }
