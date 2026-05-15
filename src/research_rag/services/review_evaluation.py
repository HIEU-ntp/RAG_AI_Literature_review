from __future__ import annotations

import re
import time
from datetime import datetime

from sqlalchemy.orm import Session

from ..models import (
    ReviewEvaluationRun,
    ReviewEvidence,
    ReviewHumanFeedback,
    ReviewMetric,
    ReviewRun,
    ReviewSectionDraft,
)
from ..settings import settings
from .review_utils import safe_json_dumps, safe_json_loads


def extract_paper_citations(text: str) -> list[dict]:
    citations = []
    for match in re.finditer(r"\[([0-9;\s,]+)\]", text or ""):
        raw = match.group(1)
        paper_ids = []
        for part in re.split(r"[;,]", raw):
            part = part.strip()
            if part.isdigit():
                paper_ids.append(int(part))
        if paper_ids:
            citations.append(
                {
                    "marker": match.group(0),
                    "paper_ids": paper_ids,
                    "start": match.start(),
                    "end": match.end(),
                }
            )
    return citations


def compute_citation_metrics(review_run: ReviewRun, evidence_items: list[ReviewEvidence]) -> dict:
    review_text = review_run.final_review or ""
    citations = extract_paper_citations(review_text)

    evidence_paper_ids = {
        int(ev.paper_id) for ev in evidence_items if ev.paper_id is not None
    }

    cited_paper_ids: set[int] = set()
    invalid_paper_ids: set[int] = set()

    for citation in citations:
        for pid in citation["paper_ids"]:
            cited_paper_ids.add(pid)
            if pid not in evidence_paper_ids:
                invalid_paper_ids.add(pid)

    citation_count = len(citations)
    valid_citation_count = sum(
        1
        for citation in citations
        if all(pid in evidence_paper_ids for pid in citation["paper_ids"])
    )

    citation_validity = valid_citation_count / citation_count if citation_count else 0.0
    evidence_coverage = (
        len(cited_paper_ids & evidence_paper_ids) / len(evidence_paper_ids)
        if evidence_paper_ids
        else 0.0
    )

    return {
        "citation_count": citation_count,
        "valid_citation_count": valid_citation_count,
        "invalid_citation_count": citation_count - valid_citation_count,
        "citation_validity": citation_validity,
        "evidence_paper_count": len(evidence_paper_ids),
        "cited_paper_count": len(cited_paper_ids & evidence_paper_ids),
        "evidence_coverage": evidence_coverage,
        "invalid_paper_ids": sorted(invalid_paper_ids),
        "cited_paper_ids": sorted(cited_paper_ids),
    }


def compute_verification_metrics(section_drafts: list[ReviewSectionDraft]) -> dict:
    ratios = []
    unsupported_issue_count = 0
    weak_issue_count = 0
    supported_issue_count = 0
    needs_review_sections = 0

    for section in section_drafts:
        verification = safe_json_loads(section.verification_json, {})
        if not isinstance(verification, dict):
            verification = {}
        if section.status == "needs_review":
            needs_review_sections += 1

        ratio = verification.get("supported_paragraph_ratio")
        if ratio is not None:
            try:
                ratios.append(float(ratio))
            except (TypeError, ValueError):
                pass

        issues = verification.get("issues", []) or []
        if not isinstance(issues, list):
            issues = []
        for issue in issues:
            if not isinstance(issue, dict):
                continue
            status = issue.get("status")
            if status == "UNSUPPORTED":
                unsupported_issue_count += 1
            elif status == "WEAKLY_SUPPORTED":
                weak_issue_count += 1
            elif status == "SUPPORTED":
                supported_issue_count += 1

    avg_supported_ratio = sum(ratios) / len(ratios) if ratios else 0.0
    total_issues = unsupported_issue_count + weak_issue_count + supported_issue_count

    return {
        "section_count": len(section_drafts),
        "verified_section_count": sum(1 for s in section_drafts if s.status == "verified"),
        "needs_review_section_count": needs_review_sections,
        "average_supported_paragraph_ratio": avg_supported_ratio,
        "unsupported_issue_count": unsupported_issue_count,
        "weakly_supported_issue_count": weak_issue_count,
        "supported_issue_count": supported_issue_count,
        "unsupported_issue_rate": unsupported_issue_count / max(1, total_issues),
    }


def compute_structure_metrics(review_run: ReviewRun, section_drafts: list[ReviewSectionDraft]) -> dict:
    review_text = review_run.final_review or ""
    words = re.findall(r"\b\w+\b", review_text)

    section_lengths = []
    for section in section_drafts:
        section_words = re.findall(r"\b\w+\b", section.section_text or "")
        section_lengths.append(
            {
                "section_id": section.id,
                "title": section.title,
                "word_count": len(section_words),
                "status": section.status,
            }
        )

    word_counts = [item["word_count"] for item in section_lengths]

    return {
        "review_word_count": len(words),
        "review_char_count": len(review_text),
        "section_count": len(section_drafts),
        "section_lengths": section_lengths,
        "min_section_words": min(word_counts) if word_counts else 0,
        "max_section_words": max(word_counts) if word_counts else 0,
        "avg_section_words": sum(word_counts) / len(word_counts) if word_counts else 0,
        "has_final_review": bool(review_text.strip()),
    }


def compute_evidence_card_metrics(evidence_items: list[ReviewEvidence]) -> dict:
    confidences = [float(ev.confidence or 0.0) for ev in evidence_items]
    low_confidence = [ev.id for ev in evidence_items if float(ev.confidence or 0.0) < 0.5]

    warning_count = 0
    for ev in evidence_items:
        w = safe_json_loads(ev.warnings_json, [])
        if isinstance(w, list):
            warning_count += len(w)

    return {
        "evidence_count": len(evidence_items),
        "average_evidence_confidence": sum(confidences) / len(confidences) if confidences else 0.0,
        "low_confidence_evidence_count": len(low_confidence),
        "low_confidence_evidence_ids": low_confidence,
        "evidence_warning_count": warning_count,
    }


def build_quality_summary(metrics: dict) -> dict:
    citation = metrics.get("citation", {})
    verification = metrics.get("verification", {})
    evidence = metrics.get("evidence", {})
    structure = metrics.get("structure", {})

    warnings: list[str] = []

    if citation.get("citation_validity", 0.0) < settings.review_min_citation_coverage:
        warnings.append("Some citations refer to papers that are not in the evidence set.")

    if citation.get("evidence_coverage", 0.0) < settings.review_min_evidence_coverage:
        warnings.append("Evidence coverage is low; many evidence papers are not cited.")

    if verification.get("unsupported_issue_rate", 0.0) > settings.review_max_unsupported_issue_rate:
        warnings.append("Unsupported issue rate is high.")

    if evidence.get("average_evidence_confidence", 0.0) < 0.5:
        warnings.append("Average evidence confidence is low.")

    if not structure.get("has_final_review"):
        warnings.append("Review text is empty.")

    score_components = [
        citation.get("citation_validity", 0.0),
        citation.get("evidence_coverage", 0.0),
        verification.get("average_supported_paragraph_ratio", 0.0),
        evidence.get("average_evidence_confidence", 0.0),
    ]

    overall_quality_score = (
        sum(score_components) / len(score_components) if score_components else 0.0
    )

    return {
        "overall_quality_score": overall_quality_score,
        "warnings": warnings,
        "recommendation": (
            "ready_for_user_review"
            if overall_quality_score >= 0.75 and not warnings
            else "needs_user_review"
        ),
    }


def save_metric_rows(
    db: Session, evaluation: ReviewEvaluationRun, metrics: dict, summary: dict
) -> None:
    flat_metrics = {
        "overall_quality_score": summary.get("overall_quality_score", 0.0),
        "citation_validity": metrics.get("citation", {}).get("citation_validity", 0.0),
        "evidence_coverage": metrics.get("citation", {}).get("evidence_coverage", 0.0),
        "average_supported_paragraph_ratio": metrics.get("verification", {}).get(
            "average_supported_paragraph_ratio", 0.0
        ),
        "unsupported_issue_rate": metrics.get("verification", {}).get(
            "unsupported_issue_rate", 0.0
        ),
        "average_evidence_confidence": metrics.get("evidence", {}).get(
            "average_evidence_confidence", 0.0
        ),
        "review_word_count": float(metrics.get("structure", {}).get("review_word_count", 0)),
        "section_count": float(metrics.get("structure", {}).get("section_count", 0)),
        "needs_review_section_count": float(
            metrics.get("verification", {}).get("needs_review_section_count", 0)
        ),
    }

    for name, value in flat_metrics.items():
        row = ReviewMetric(
            evaluation_run_id=evaluation.id,
            review_run_id=evaluation.review_run_id,
            user_id=evaluation.user_id,
            topic_id=evaluation.topic_id,
            metric_name=name,
            metric_value=float(value or 0.0),
            metric_json=safe_json_dumps({"value": value}),
        )
        db.add(row)


def evaluate_review_run(
    db: Session,
    *,
    review_run: ReviewRun,
    include_llm_judge: bool = False,
    judge_result: dict | None = None,
) -> ReviewEvaluationRun:
    start = time.time()

    evidence_items = (
        db.query(ReviewEvidence)
        .filter(ReviewEvidence.review_run_id == review_run.id)
        .order_by(ReviewEvidence.id.asc())
        .all()
    )

    section_drafts = (
        db.query(ReviewSectionDraft)
        .filter(ReviewSectionDraft.review_run_id == review_run.id)
        .order_by(ReviewSectionDraft.section_order.asc())
        .all()
    )

    metrics = {
        "citation": compute_citation_metrics(review_run, evidence_items),
        "verification": compute_verification_metrics(section_drafts),
        "structure": compute_structure_metrics(review_run, section_drafts),
        "evidence": compute_evidence_card_metrics(evidence_items),
    }

    if judge_result:
        metrics["llm_judge"] = judge_result

    summary = build_quality_summary(metrics)
    warnings = summary.get("warnings", [])
    if not isinstance(warnings, list):
        warnings = []

    evaluation = ReviewEvaluationRun(
        review_run_id=review_run.id,
        user_id=review_run.user_id,
        topic_id=review_run.topic_id,
        evaluator_version="review_eval_v1",
        include_llm_judge=include_llm_judge,
        status="completed",
        summary_json=safe_json_dumps(summary),
        metrics_json=safe_json_dumps(metrics),
        judge_json=safe_json_dumps(judge_result or {}),
        warnings_json=safe_json_dumps(warnings),
        created_at=datetime.utcnow(),
        latency_ms=int((time.time() - start) * 1000),
    )
    db.add(evaluation)
    db.flush()

    save_metric_rows(db, evaluation, metrics, summary)

    db.commit()
    db.refresh(evaluation)
    return evaluation


def export_review_evaluation_bundle(db: Session, *, review_run: ReviewRun) -> dict:
    evaluation = (
        db.query(ReviewEvaluationRun)
        .filter(ReviewEvaluationRun.review_run_id == review_run.id)
        .order_by(ReviewEvaluationRun.created_at.desc())
        .first()
    )
    if not evaluation:
        return {"error": "No evaluation found for this review run."}

    metric_rows = (
        db.query(ReviewMetric)
        .filter(ReviewMetric.evaluation_run_id == evaluation.id)
        .order_by(ReviewMetric.metric_name.asc())
        .all()
    )
    feedback_rows = (
        db.query(ReviewHumanFeedback)
        .filter(ReviewHumanFeedback.review_run_id == review_run.id)
        .order_by(ReviewHumanFeedback.created_at.asc())
        .all()
    )

    from .review_feedback import serialize_review_feedback

    summary = safe_json_loads(evaluation.summary_json, {})
    if not isinstance(summary, dict):
        summary = {}
    metrics = safe_json_loads(evaluation.metrics_json, {})
    if not isinstance(metrics, dict):
        metrics = {}
    judge = safe_json_loads(evaluation.judge_json, {})
    if not isinstance(judge, dict):
        judge = {}
    warnings = safe_json_loads(evaluation.warnings_json, [])
    if not isinstance(warnings, list):
        warnings = []

    return {
        "review_run_id": review_run.id,
        "topic_id": review_run.topic_id,
        "mode": review_run.mode,
        "status": review_run.status,
        "evaluation": {
            "id": evaluation.id,
            "evaluator_version": evaluation.evaluator_version,
            "include_llm_judge": evaluation.include_llm_judge,
            "summary": summary,
            "metrics": metrics,
            "judge": judge,
            "warnings": [str(w) for w in warnings],
            "metric_items": [
                {
                    "metric_name": row.metric_name,
                    "metric_value": row.metric_value,
                    "metric": safe_json_loads(row.metric_json, {}),
                }
                for row in metric_rows
            ],
            "created_at": evaluation.created_at,
            "latency_ms": evaluation.latency_ms,
        },
        "human_feedback": [serialize_review_feedback(row) for row in feedback_rows],
    }


def compare_review_runs(db: Session, *, run_a: ReviewRun, run_b: ReviewRun) -> dict:
    eval_a = (
        db.query(ReviewEvaluationRun)
        .filter(ReviewEvaluationRun.review_run_id == run_a.id)
        .order_by(ReviewEvaluationRun.created_at.desc())
        .first()
    )
    eval_b = (
        db.query(ReviewEvaluationRun)
        .filter(ReviewEvaluationRun.review_run_id == run_b.id)
        .order_by(ReviewEvaluationRun.created_at.desc())
        .first()
    )

    if not eval_a or not eval_b:
        return {"error": "Both review runs must be evaluated before comparison."}

    metrics_a = safe_json_loads(eval_a.metrics_json, {})
    metrics_b = safe_json_loads(eval_b.metrics_json, {})
    if not isinstance(metrics_a, dict):
        metrics_a = {}
    if not isinstance(metrics_b, dict):
        metrics_b = {}

    summary_a = safe_json_loads(eval_a.summary_json, {})
    summary_b = safe_json_loads(eval_b.summary_json, {})
    if not isinstance(summary_a, dict):
        summary_a = {}
    if not isinstance(summary_b, dict):
        summary_b = {}

    return {
        "run_a": run_a.id,
        "run_b": run_b.id,
        "overall_quality_score_delta": (
            summary_b.get("overall_quality_score", 0.0)
            - summary_a.get("overall_quality_score", 0.0)
        ),
        "evidence_coverage_delta": (
            metrics_b.get("citation", {}).get("evidence_coverage", 0.0)
            - metrics_a.get("citation", {}).get("evidence_coverage", 0.0)
        ),
        "supported_paragraph_ratio_delta": (
            metrics_b.get("verification", {}).get("average_supported_paragraph_ratio", 0.0)
            - metrics_a.get("verification", {}).get("average_supported_paragraph_ratio", 0.0)
        ),
    }
