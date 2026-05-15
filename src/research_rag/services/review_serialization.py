from __future__ import annotations

from typing import Any

from ..models import (
    LLMTrace,
    ReviewEvaluationRun,
    ReviewEvidence,
    ReviewExpansionCandidate,
    ReviewExpansionQuery,
    ReviewGap,
    ReviewRun,
    ReviewSectionDraft,
)
from .review_utils import safe_json_loads


def serialize_review_gap(gap: ReviewGap) -> dict[str, Any]:
    sq = safe_json_loads(gap.suggested_queries_json, [])
    if not isinstance(sq, list):
        sq = []
    reids = safe_json_loads(gap.related_evidence_ids_json, [])
    if not isinstance(reids, list):
        reids = []
    reids_int: list[int] = []
    for x in reids:
        try:
            reids_int.append(int(x))
        except (TypeError, ValueError):
            continue
    return {
        "id": gap.id,
        "gap_type": gap.gap_type,
        "section_title": gap.section_title or "",
        "description": gap.description or "",
        "rationale": gap.rationale or "",
        "severity": float(gap.severity or 0.0),
        "suggested_queries": [str(x) for x in sq],
        "related_evidence_ids": reids_int,
        "status": gap.status,
    }


def serialize_review_expansion_query(query: ReviewExpansionQuery) -> dict[str, Any]:
    return {
        "id": query.id,
        "gap_id": query.gap_id,
        "query_text": query.query_text or "",
        "rationale": query.rationale or "",
        "priority": int(query.priority or 1),
        "provider": query.provider or "multi",
        "status": query.status,
        "candidate_count": int(query.candidate_count or 0),
        "selected_count": int(query.selected_count or 0),
    }


def serialize_review_expansion_candidate(candidate: ReviewExpansionCandidate) -> dict[str, Any]:
    return {
        "id": candidate.id,
        "expansion_query_id": candidate.expansion_query_id,
        "provider": candidate.provider or "",
        "provider_id": candidate.provider_id or "",
        "title": candidate.title or "",
        "abstract": candidate.abstract or "",
        "authors": candidate.authors or "",
        "year": candidate.year or "",
        "venue": candidate.venue or "",
        "url": candidate.url or "",
        "relevance_score": float(candidate.relevance_score or 0.0),
        "rationale": candidate.rationale or "",
        "status": candidate.status,
        "reading_list_item_id": candidate.reading_list_item_id,
        "review_evidence_id": candidate.review_evidence_id,
    }


def serialize_review_evidence(ev: ReviewEvidence) -> dict[str, Any]:
    w = safe_json_loads(ev.warnings_json, [])
    if not isinstance(w, list):
        w = []
    ev_data = safe_json_loads(ev.evidence_json, {})
    if not isinstance(ev_data, dict):
        ev_data = {}
    return {
        "id": ev.id,
        "paper_id": ev.paper_id,
        "reading_list_item_id": ev.reading_list_item_id,
        "title": ev.title,
        "year": str(ev.year or ""),
        "confidence": float(ev.confidence or 0.0),
        "evidence": ev_data,
        "warnings": [str(x) for x in w],
    }


def serialize_review_section(section: ReviewSectionDraft) -> dict[str, Any]:
    qj = safe_json_loads(section.questions_json, [])
    if not isinstance(qj, list):
        qj = []
    ej = safe_json_loads(section.evidence_ids_json, [])
    if not isinstance(ej, list):
        ej = []
    eids: list[int] = []
    for x in ej:
        try:
            eids.append(int(x))
        except (TypeError, ValueError):
            continue
    cj = safe_json_loads(section.citations_json, [])
    if not isinstance(cj, list):
        cj = []
    cj = [x for x in cj if isinstance(x, dict)]
    vj = safe_json_loads(section.verification_json, {})
    if not isinstance(vj, dict):
        vj = {}
    wj = safe_json_loads(section.warnings_json, [])
    if not isinstance(wj, list):
        wj = []
    return {
        "id": section.id,
        "section_order": section.section_order,
        "title": section.title,
        "purpose": section.purpose,
        "questions": [str(x) for x in qj],
        "evidence_ids": eids,
        "section_text": section.section_text,
        "citations": cj,
        "verification": vj,
        "warnings": [str(x) for x in wj],
        "status": section.status,
    }


def serialize_llm_trace(trace: LLMTrace) -> dict[str, Any]:
    return {
        "id": trace.id,
        "stage": trace.stage,
        "model": trace.model,
        "prompt_tokens": int(getattr(trace, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(trace, "completion_tokens", 0) or 0),
        "total_tokens": int(getattr(trace, "total_tokens", 0) or 0),
        "latency_ms": int(getattr(trace, "latency_ms", 0) or 0),
        "error": getattr(trace, "error", "") or "",
        "input": safe_json_loads(getattr(trace, "input_json", None), {}),
        "output": safe_json_loads(getattr(trace, "output_json", None), {}),
        "created_at": trace.created_at,
    }


def serialize_review_run_summary(run: ReviewRun) -> dict[str, Any]:
    topic = run.topic
    request = safe_json_loads(run.request_json, {})
    if not isinstance(request, dict):
        request = {}
    m = safe_json_loads(run.metrics_json, {})
    if not isinstance(m, dict):
        m = {}
    c = safe_json_loads(run.cost_json, {})
    if not isinstance(c, dict):
        c = {}
    cache_payload = m.get("cache", {})
    if not isinstance(cache_payload, dict):
        cache_payload = {}
    return {
        "id": run.id,
        "topic_id": run.topic_id,
        "topic_title": topic.title if topic else "",
        "mode": run.mode,
        "model": run.model,
        "status": run.status,
        "plan_status": getattr(run, "plan_status", "") or "",
        "generated_from_approved_plan": bool(getattr(run, "generated_from_approved_plan", False)),
        "paper_count": run.paper_count,
        "evidence_count": run.evidence_count,
        "section_count": getattr(run, "section_count", 0) or 0,
        "created_at": run.created_at,
        "finished_at": run.finished_at,
        "latency_ms": run.latency_ms,
        "metrics": m,
        "cost": c,
        "budget": request.get("budget", {}) if isinstance(request.get("budget"), dict) else {},
        "cache": cache_payload,
        "review_preview": (run.final_review or "")[:500],
    }


def serialize_evaluation_summary(evaluation: ReviewEvaluationRun | None) -> dict[str, Any] | None:
    if not evaluation:
        return None
    summary = safe_json_loads(evaluation.summary_json, {})
    if not isinstance(summary, dict):
        summary = {}
    warnings = safe_json_loads(evaluation.warnings_json, [])
    if not isinstance(warnings, list):
        warnings = []
    return {
        "id": evaluation.id,
        "status": evaluation.status,
        "evaluator_version": evaluation.evaluator_version,
        "include_llm_judge": evaluation.include_llm_judge,
        "summary": summary,
        "warnings": [str(w) for w in warnings],
        "created_at": evaluation.created_at,
    }


def serialize_review_run_detail(
    run: ReviewRun,
    traces: list[LLMTrace] | None = None,
    latest_evaluation: ReviewEvaluationRun | None = None,
) -> dict[str, Any]:
    topic = run.topic
    trace_payload = [serialize_llm_trace(t) for t in traces] if traces is not None else []

    m = safe_json_loads(run.metrics_json, {})
    if not isinstance(m, dict):
        m = {}
    rw = safe_json_loads(run.warnings_json, [])
    if not isinstance(rw, list):
        rw = []
    plan = safe_json_loads(run.plan_json, {})
    if not isinstance(plan, dict):
        plan = {}
    cost = safe_json_loads(run.cost_json, {})
    if not isinstance(cost, dict):
        cost = {}
    approved_plan = safe_json_loads(getattr(run, "approved_plan_json", None), {})
    if not isinstance(approved_plan, dict):
        approved_plan = {}
    request = safe_json_loads(run.request_json, {})
    if not isinstance(request, dict):
        request = {}
    cache_payload = m.get("cache", {})
    if not isinstance(cache_payload, dict):
        cache_payload = {}
    budget_payload = request.get("budget", {})
    if not isinstance(budget_payload, dict):
        budget_payload = {}

    evidence_items = sorted(run.evidence_items, key=lambda item: item.id)
    section_items = sorted(run.section_drafts, key=lambda item: item.section_order)

    return {
        "id": run.id,
        "topic_id": run.topic_id,
        "topic_title": topic.title if topic else "",
        "mode": run.mode,
        "model": run.model,
        "status": run.status,
        "error": run.error or "",
        "plan_status": getattr(run, "plan_status", "") or "",
        "approved_plan": approved_plan,
        "approval_notes": getattr(run, "approval_notes", "") or "",
        "approved_at": getattr(run, "approved_at", None),
        "generated_from_approved_plan": bool(getattr(run, "generated_from_approved_plan", False)),
        "paper_count": run.paper_count,
        "evidence_count": run.evidence_count,
        "section_count": getattr(run, "section_count", 0) or 0,
        "final_review": run.final_review,
        "plan": plan,
        "metrics": m,
        "warnings": [str(x) for x in rw],
        "cost": cost,
        "budget": budget_payload,
        "cache": cache_payload,
        "request": request,
        "evidence": [serialize_review_evidence(ev) for ev in evidence_items],
        "sections": [serialize_review_section(s) for s in section_items],
        "traces": trace_payload,
        "latest_evaluation": serialize_evaluation_summary(latest_evaluation),
        "created_at": run.created_at,
        "finished_at": run.finished_at,
        "latency_ms": run.latency_ms,
    }
