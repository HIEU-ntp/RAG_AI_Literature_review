from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session, joinedload

from ..models import ReadingListItem, ResearchTopic, ReviewEvidence, ReviewRun, ReviewSectionDraft
from ..settings import settings
from .review_budgeting import (
    budget_to_dict,
    estimate_review_cost_before_generation,
    normalize_review_budget,
    select_items_for_review,
)
from .review_costing import aggregate_review_run_cost, build_cache_summary
from .review_extraction import extract_evidence_card
from .review_plan_workflow import get_effective_plan
from .review_planning import build_review_plan
from .review_serialization import serialize_review_evidence
from .review_synthesis import synthesize_section
from .review_utils import safe_json_dumps, safe_json_loads
from .review_verification import verify_section


def _phase5_cost_payload(
    *,
    budget_dict: dict,
    cost_estimate: dict,
    actual_cost: dict,
) -> dict:
    return {
        "pre_run_estimate": cost_estimate,
        "actual": actual_cost,
    }


def prepare_evidence_first_review_plan(
    db: Session,
    *,
    topic_id: int,
    user_id: int,
    mode: str = "evidence_first",
    max_papers: int | None = None,
    max_sections: int = 5,
    chunk_k_per_paper: int = 3,
    use_fulltext: bool = True,
    use_abstract_fallback: bool = True,
    budget_config=None,
) -> dict:
    budget = normalize_review_budget(
        request_budget=budget_config,
        max_papers=max_papers,
        max_sections=max_sections,
        chunk_k_per_paper=chunk_k_per_paper,
    )
    budget_dict = budget_to_dict(budget)

    topic = (
        db.query(ResearchTopic)
        .filter(ResearchTopic.id == topic_id, ResearchTopic.user_id == user_id)
        .first()
    )
    if not topic:
        raise ValueError("Topic not found")

    items = (
        db.query(ReadingListItem)
        .options(joinedload(ReadingListItem.paper))
        .filter(
            ReadingListItem.user_id == user_id,
            ReadingListItem.topic_id == topic_id,
        )
        .all()
    )

    if not items:
        return {
            "review_run_id": 0,
            "topic_id": topic_id,
            "topic_title": topic.title,
            "status": "empty",
            "plan_status": "empty",
            "paper_count": 0,
            "evidence_count": 0,
            "plan": {},
            "warnings": ["No saved papers for this topic."],
            "evidence": [],
            "metrics": {},
            "cached_evidence_count": 0,
            "budget": budget_dict,
            "cache": {},
            "cost": {"pre_run_estimate": {}, "actual": {}},
        }

    selected_items = select_items_for_review(items=items, budget=budget)

    if not selected_items:
        return {
            "review_run_id": 0,
            "topic_id": topic_id,
            "topic_title": topic.title,
            "status": "empty",
            "plan_status": "empty",
            "paper_count": 0,
            "evidence_count": 0,
            "plan": {},
            "warnings": [
                "No papers qualified for review after applying budget tier filters. "
                "Lower extraction thresholds or enable metadata-only inclusion."
            ],
            "evidence": [],
            "metrics": {},
            "cached_evidence_count": 0,
            "budget": budget_dict,
            "cache": {},
            "cost": {"pre_run_estimate": {}, "actual": {}},
        }

    cost_estimate = estimate_review_cost_before_generation(
        selected_items=selected_items,
        max_sections=budget.max_sections,
    )

    if (
        budget.enforce_cost_limit
        and cost_estimate["estimated_cost_usd"] > budget.max_estimated_cost_usd
    ):
        raise ValueError(
            f"Estimated review cost ${cost_estimate['estimated_cost_usd']} exceeds limit "
            f"${budget.max_estimated_cost_usd}. Reduce max_papers/max_sections or disable enforce_cost_limit."
        )

    review_run = ReviewRun(
        user_id=user_id,
        topic_id=topic_id,
        mode=mode,
        model=settings.openai_review_model,
        status="planned",
        plan_status="needs_user_review",
        paper_count=len(selected_items),
        request_json=safe_json_dumps(
            {
                "topic_id": topic_id,
                "mode": mode,
                "max_papers": budget.max_papers,
                "max_sections": budget.max_sections,
                "chunk_k_per_paper": budget.chunk_k_per_paper,
                "use_fulltext": use_fulltext,
                "use_abstract_fallback": use_abstract_fallback,
                "phase": "prepare_plan",
                "budget": budget_dict,
                "cost_estimate": cost_estimate,
            }
        ),
        created_at=datetime.utcnow(),
    )
    db.add(review_run)
    db.flush()

    cached_evidence_count = 0
    warnings: list[str] = []
    evidence_items: list[ReviewEvidence] = []
    tier_counts: dict[str, int] = {"full": 0, "short": 0, "metadata_only": 0}

    for item, extraction_tier in selected_items:
        tier_counts[extraction_tier] = tier_counts.get(extraction_tier, 0) + 1

        evidence, cached = extract_evidence_card(
            db,
            review_run=review_run,
            topic=topic,
            item=item,
            chunk_k=budget.chunk_k_per_paper,
            use_fulltext=use_fulltext,
            use_abstract_fallback=use_abstract_fallback,
            extraction_tier=extraction_tier,
            enable_cache=budget.enable_cache,
            force_refresh_evidence=budget.force_refresh_evidence,
        )
        if cached:
            cached_evidence_count += 1
        evidence_warnings = safe_json_loads(evidence.warnings_json, [])
        if isinstance(evidence_warnings, list):
            warnings.extend(str(w) for w in evidence_warnings)
        evidence_items.append(evidence)

    if cost_estimate["estimated_cost_usd"] > settings.review_warn_estimated_cost_usd:
        warnings.append(
            f"Estimated review cost ${cost_estimate['estimated_cost_usd']} exceeds warning threshold "
            f"${settings.review_warn_estimated_cost_usd}."
        )

    plan = build_review_plan(
        db,
        review_run=review_run,
        topic=topic,
        evidence_items=evidence_items,
        max_sections=budget.max_sections,
    )

    evidence_summary = build_evidence_summary(evidence_items)

    combined_plan_warnings = plan.get("warnings") or []
    if not isinstance(combined_plan_warnings, list):
        combined_plan_warnings = []
    combined_warnings = [str(w) for w in combined_plan_warnings] + warnings

    cache_summary = build_cache_summary(
        evidence_count=len(evidence_items),
        cached_evidence_count=cached_evidence_count,
        metadata_only_count=tier_counts.get("metadata_only", 0),
        short_count=tier_counts.get("short", 0),
        full_count=tier_counts.get("full", 0),
    )

    metrics = {"cache": cache_summary}
    review_run.evidence_count = len(evidence_items)
    review_run.evidence_summary_json = safe_json_dumps(evidence_summary)
    review_run.warnings_json = safe_json_dumps(combined_warnings)
    review_run.plan_json = safe_json_dumps(plan)
    review_run.section_count = len(plan.get("sections", []))
    review_run.metrics_json = safe_json_dumps(metrics)

    req_payload = safe_json_loads(review_run.request_json, {})
    if not isinstance(req_payload, dict):
        req_payload = {}
    req_payload["cached_evidence_count"] = cached_evidence_count
    review_run.request_json = safe_json_dumps(req_payload)

    review_run.finished_at = datetime.utcnow()
    review_run.latency_ms = int(
        (review_run.finished_at - review_run.created_at).total_seconds() * 1000
    )

    db.flush()
    actual_cost = aggregate_review_run_cost(db, review_run_id=review_run.id)
    review_run.cost_json = safe_json_dumps(actual_cost)

    db.add(review_run)
    db.commit()
    db.refresh(review_run)

    cache_response = {
        "cached_evidence_count": cached_evidence_count,
        "new_evidence_count": max(0, len(evidence_items) - cached_evidence_count),
        "cache_hit_rate": cache_summary["cache_hit_rate"],
        "tier_counts": tier_counts,
    }

    return {
        "review_run_id": review_run.id,
        "topic_id": topic.id,
        "topic_title": topic.title,
        "status": review_run.status,
        "plan_status": review_run.plan_status,
        "paper_count": len(selected_items),
        "evidence_count": len(evidence_items),
        "plan": plan,
        "warnings": safe_json_loads(review_run.warnings_json, []),
        "evidence": [serialize_review_evidence(ev) for ev in evidence_items],
        "metrics": metrics,
        "cached_evidence_count": cached_evidence_count,
        "budget": budget_dict,
        "cache": cache_response,
        "cost": _phase5_cost_payload(
            budget_dict=budget_dict,
            cost_estimate=cost_estimate,
            actual_cost=actual_cost,
        ),
    }


def generate_review_from_approved_plan(
    db: Session,
    *,
    review_run_id: int,
    user_id: int,
    save_to_topic: bool = True,
    force: bool = False,
) -> dict:
    review_run = (
        db.query(ReviewRun)
        .filter(ReviewRun.id == review_run_id, ReviewRun.user_id == user_id)
        .first()
    )
    if not review_run:
        raise ValueError("Review run not found")

    if review_run.status == "completed" and not force:
        raise ValueError("Review run is already completed. Use force=true to regenerate.")

    topic = review_run.topic
    if not topic:
        raise ValueError("Topic not found")

    evidence_items = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .order_by(ReviewEvidence.id.asc())
        .all()
    )
    if not evidence_items:
        raise ValueError("No evidence cards found for this review run.")

    plan = get_effective_plan(review_run)
    if not plan.get("sections"):
        raise ValueError("No approved or draft plan found for this review run.")

    if force:
        db.query(ReviewSectionDraft).filter(
            ReviewSectionDraft.review_run_id == review_run.id
        ).delete(synchronize_session=False)

    existing_sections = (
        db.query(ReviewSectionDraft)
        .filter(ReviewSectionDraft.review_run_id == review_run.id)
        .count()
    )
    if existing_sections and not force:
        raise ValueError("Review run already has generated sections. Use force=true to regenerate.")

    review_run.status = "running"
    review_run.plan_status = "generation_started"
    db.add(review_run)
    db.flush()

    evidence_by_id = {ev.id: ev for ev in evidence_items}
    must_not_claim = plan.get("must_not_claim", [])
    if not isinstance(must_not_claim, list):
        must_not_claim = []
    must_not_claim = [str(x) for x in must_not_claim]

    req_payload = safe_json_loads(review_run.request_json, {})
    if not isinstance(req_payload, dict):
        req_payload = {}
    cached_from_prepare = int(req_payload.get("cached_evidence_count", 0) or 0)

    try:
        section_drafts: list[ReviewSectionDraft] = []
        for idx, section in enumerate(plan.get("sections", []), start=1):
            draft = synthesize_section(
                db,
                review_run=review_run,
                section=section,
                evidence_by_id=evidence_by_id,
                must_not_claim=must_not_claim,
                section_order=idx,
            )
            verify_section(
                db,
                review_run=review_run,
                draft=draft,
                evidence_by_id=evidence_by_id,
            )
            section_drafts.append(draft)

        final_review = assemble_final_review(topic.title, section_drafts, plan)

        existing_metrics = safe_json_loads(review_run.metrics_json, {})
        if not isinstance(existing_metrics, dict):
            existing_metrics = {}

        metrics = build_review_metrics(
            evidence_items=evidence_items,
            section_drafts=section_drafts,
            cached_evidence_count=cached_from_prepare,
            final_review=final_review,
        )
        if isinstance(existing_metrics.get("cache"), dict):
            metrics["cache"] = existing_metrics["cache"]

        plan_warnings = plan.get("warnings") or []
        if not isinstance(plan_warnings, list):
            plan_warnings = []
        plan_warnings_str = [str(w) for w in plan_warnings]
        combined_warnings = plan_warnings_str + collect_section_warnings(section_drafts)

        review_run.final_review = final_review
        review_run.status = "completed"
        review_run.plan_status = "completed"
        approved_payload = safe_json_loads(review_run.approved_plan_json, {})
        review_run.generated_from_approved_plan = bool(
            isinstance(approved_payload, dict) and approved_payload.get("sections")
        )
        review_run.section_count = len(section_drafts)
        review_run.metrics_json = safe_json_dumps(metrics)
        review_run.warnings_json = safe_json_dumps(combined_warnings)
        review_run.finished_at = datetime.utcnow()
        review_run.latency_ms = int(
            (review_run.finished_at - review_run.created_at).total_seconds() * 1000
        )

        if save_to_topic:
            topic.review = final_review
            db.add(topic)

        db.flush()
        review_run.cost_json = safe_json_dumps(
            aggregate_review_run_cost(db, review_run_id=review_run.id)
        )

        db.add(review_run)
        db.commit()
        db.refresh(review_run)

        req_payload = safe_json_loads(review_run.request_json, {})
        if not isinstance(req_payload, dict):
            req_payload = {}
        budget_dict = req_payload.get("budget", {})
        if not isinstance(budget_dict, dict):
            budget_dict = {}
        cost_estimate = req_payload.get("cost_estimate", {})
        if not isinstance(cost_estimate, dict):
            cost_estimate = {}
        actual_cost = safe_json_loads(review_run.cost_json, {})
        if not isinstance(actual_cost, dict):
            actual_cost = {}
        cache_payload = metrics.get("cache", {}) if isinstance(metrics.get("cache"), dict) else {}

        return {
            "review_run_id": review_run.id,
            "topic_id": topic.id,
            "topic_title": topic.title,
            "paper_count": review_run.paper_count,
            "evidence_count": review_run.evidence_count,
            "section_count": review_run.section_count,
            "mode": review_run.mode,
            "status": review_run.status,
            "review": final_review,
            "plan": plan,
            "metrics": metrics,
            "warnings": combined_warnings,
            "cached_evidence_count": cached_from_prepare,
            "sections": build_section_responses(section_drafts),
            "budget": budget_dict,
            "cache": cache_payload,
            "cost": _phase5_cost_payload(
                budget_dict=budget_dict,
                cost_estimate=cost_estimate,
                actual_cost=actual_cost,
            ),
        }
    except Exception as exc:
        review_run.status = "failed"
        review_run.error = str(exc)[:4000]
        review_run.finished_at = datetime.utcnow()
        review_run.latency_ms = int(
            (review_run.finished_at - review_run.created_at).total_seconds() * 1000
        )
        db.add(review_run)
        db.commit()
        raise


def build_evidence_first_review(
    db: Session,
    *,
    topic_id: int,
    user_id: int,
    mode: str = "evidence_first",
    max_papers: int | None = None,
    max_sections: int = 5,
    chunk_k_per_paper: int = 3,
    use_fulltext: bool = True,
    use_abstract_fallback: bool = True,
    save_to_topic: bool = True,
    budget_config=None,
) -> dict:
    prepared = prepare_evidence_first_review_plan(
        db,
        topic_id=topic_id,
        user_id=user_id,
        mode=mode,
        max_papers=max_papers,
        max_sections=max_sections,
        chunk_k_per_paper=chunk_k_per_paper,
        use_fulltext=use_fulltext,
        use_abstract_fallback=use_abstract_fallback,
        budget_config=budget_config,
    )

    review_run_id = prepared.get("review_run_id", 0)
    if not review_run_id:
        return {
            "review_run_id": 0,
            "topic_id": topic_id,
            "topic_title": prepared.get("topic_title", ""),
            "paper_count": 0,
            "evidence_count": 0,
            "section_count": 0,
            "mode": mode,
            "status": prepared.get("status", "empty"),
            "review": "No saved papers yet. Save papers to the reading list before generating a literature review.",
            "plan": {},
            "metrics": {},
            "warnings": prepared.get("warnings", []),
            "cached_evidence_count": 0,
            "sections": [],
            "budget": prepared.get("budget", {}),
            "cache": prepared.get("cache", {}),
            "cost": prepared.get("cost", {}),
        }

    run = db.query(ReviewRun).filter(ReviewRun.id == review_run_id, ReviewRun.user_id == user_id).first()
    if run:
        run.approved_plan_json = run.plan_json
        run.plan_status = "approved"
        run.status = "plan_approved"
        run.approved_at = datetime.utcnow()
        db.add(run)
        db.commit()

    return generate_review_from_approved_plan(
        db,
        review_run_id=review_run_id,
        user_id=user_id,
        save_to_topic=save_to_topic,
        force=False,
    )


def assemble_final_review(topic_title: str, section_drafts: list, plan: dict) -> str:
    parts = [f"# Literature Review: {topic_title}".strip(), ""]

    for draft in sorted(section_drafts, key=lambda item: item.section_order):
        parts.append(f"## {draft.title}")
        parts.append("")
        parts.append((draft.section_text or "").strip())
        parts.append("")

    warnings = plan.get("warnings") or []
    if isinstance(warnings, list) and warnings:
        parts.append("## Coverage Notes")
        parts.append("")
        for warning in warnings:
            parts.append(f"- {warning}")
        parts.append("")

    return "\n".join(parts).strip()


def collect_section_warnings(section_drafts: list) -> list[str]:
    warnings: list[str] = []
    for draft in section_drafts:
        for warning in safe_json_loads(draft.warnings_json, []):
            warnings.append(f"{draft.title}: {str(warning)}")
    return warnings


def build_section_responses(section_drafts: list) -> list[dict]:
    sections = []
    for draft in sorted(section_drafts, key=lambda item: item.section_order):
        q = safe_json_loads(draft.questions_json, [])
        if not isinstance(q, list):
            q = []
        eids = safe_json_loads(draft.evidence_ids_json, [])
        if not isinstance(eids, list):
            eids = []
        eids_int = []
        for x in eids:
            try:
                eids_int.append(int(x))
            except (TypeError, ValueError):
                continue
        cit = safe_json_loads(draft.citations_json, [])
        if not isinstance(cit, list):
            cit = []
        cit = [x for x in cit if isinstance(x, dict)]
        ver = safe_json_loads(draft.verification_json, {})
        if not isinstance(ver, dict):
            ver = {}
        w = safe_json_loads(draft.warnings_json, [])
        if not isinstance(w, list):
            w = []
        sections.append(
            {
                "id": draft.id,
                "section_order": draft.section_order,
                "title": draft.title,
                "purpose": draft.purpose,
                "questions": [str(x) for x in q],
                "evidence_ids": eids_int,
                "section_text": draft.section_text,
                "citations": cit,
                "verification": ver,
                "warnings": [str(x) for x in w],
                "status": draft.status,
            }
        )
    return sections


def build_evidence_summary(evidence_items: list[ReviewEvidence]) -> list[dict]:
    summary = []
    for ev in evidence_items:
        data = safe_json_loads(ev.evidence_json, {})
        summary.append(
            {
                "evidence_id": ev.id,
                "paper_id": ev.paper_id,
                "title": ev.title,
                "year": ev.year,
                "confidence": ev.confidence,
                "key_terms": data.get("key_terms", []),
                "main_findings_count": len(data.get("main_findings", []) or []),
                "limitations_count": len(data.get("limitations", []) or []),
            }
        )
    return summary


def build_review_metrics(
    *,
    evidence_items: list[ReviewEvidence],
    section_drafts: list[ReviewSectionDraft],
    cached_evidence_count: int,
    final_review: str,
) -> dict:
    papers_used = 0
    for ev in evidence_items:
        if ev.paper_id and f"[{ev.paper_id}" in final_review:
            papers_used += 1

    avg_confidence = (
        sum(float(ev.confidence or 0.0) for ev in evidence_items) / len(evidence_items)
        if evidence_items
        else 0.0
    )

    verification_outputs = [safe_json_loads(d.verification_json, {}) for d in section_drafts]
    ratios = [
        float(v.get("supported_paragraph_ratio", 0.0) or 0.0)
        for v in verification_outputs
        if isinstance(v, dict)
    ]
    avg_supported_ratio = sum(ratios) / len(ratios) if ratios else 0.0

    unsupported_issue_count = 0
    weak_issue_count = 0
    for v in verification_outputs:
        if not isinstance(v, dict):
            continue
        for issue in v.get("issues", []) or []:
            if not isinstance(issue, dict):
                continue
            if issue.get("status") == "UNSUPPORTED":
                unsupported_issue_count += 1
            elif issue.get("status") == "WEAKLY_SUPPORTED":
                weak_issue_count += 1

    return {
        "evidence_count": len(evidence_items),
        "section_count": len(section_drafts),
        "cached_evidence_count": cached_evidence_count,
        "average_evidence_confidence": avg_confidence,
        "average_supported_paragraph_ratio": avg_supported_ratio,
        "unsupported_issue_count": unsupported_issue_count,
        "weakly_supported_issue_count": weak_issue_count,
        "papers_cited_in_review_estimate": papers_used,
        "review_char_count": len(final_review or ""),
    }
