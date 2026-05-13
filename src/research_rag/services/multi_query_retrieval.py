"""Multi-Query Retrieval Service - Execute retrieval with multiple query variants."""
from __future__ import annotations

import logging
import time
from typing import Optional

from sqlalchemy.orm import Session

from ..clients.openai_client import embed_text, embed_texts
from ..schemas import PaperProfile, QueryPlan
from ..services.live_retrieval import live_candidate_search
from ..services.search_scoring import (
    contains_excluded_terms,
    paper_dedupe_key,
    paper_profile_seed_queries,
    paper_profile_to_search_text,
    score_variant_components,
)
from ..services.search_tracing import log_variant_trace

_log = logging.getLogger(__name__)


def _scale_breakdown_to_display(bd: dict) -> dict:
    out = dict(bd)
    keys = (
        "original_query_score",
        "expanded_query_score",
        "facet_coverage_score",
        "paper_profile_score",
        "relation_score",
        "topic_profile_score",
        "keyword_score",
        "recency_score",
        "final_score",
        "base_score",
        "embedding_score",
        "ai_keyword_score",
    )
    for k in keys:
        if k in out and isinstance(out[k], (int, float)):
            v = float(out[k])
            if v <= 1.0:
                out[k] = round(v * 100, 2)
    return out


def planned_multi_query_search(
    *,
    query_plan: QueryPlan,
    topic_description: str,
    original_query: str,
    top_k: int = 10,
    topic_id: int = 0,
    user_id: int = 0,
    use_personalization: bool = True,
    paper_profile: Optional[PaperProfile] = None,
    search_mode: str = "llm_text",
    max_candidates_per_query: int = 20,
    excluded_keywords: Optional[list[str]] = None,
    ai_extracted_keywords: Optional[list[str]] = None,
    topic_profile: Optional[dict] = None,
    relation_types: Optional[list[str]] = None,
    db: Optional[Session] = None,
    search_run_id: Optional[int] = None,
) -> list[dict]:
    pool: dict[str, dict] = {}

    ordered_variants = sorted(query_plan.query_variants, key=lambda v: v.priority, reverse=True)

    for variant in ordered_variants:
        start_ms = int(time.time() * 1000)
        before_pool_size = len(pool)
        try:
            candidates = live_candidate_search(
                query=variant.query,
                topic_description=topic_description,
                source_limit=max_candidates_per_query,
                append_topic_description=False,
            )
        except Exception as e:
            if db is not None and search_run_id is not None:
                log_variant_trace(
                    db,
                    search_run_id=search_run_id,
                    query_variant=variant.query,
                    variant_type=variant.type,
                    priority=variant.priority,
                    provider="live_combined",
                    latency_ms=int(time.time() * 1000) - start_ms,
                    error=str(e),
                )
            print(f"Warning: Query variant '{variant.query}' failed: {e}")
            continue

        raw_count = len(candidates or [])
        filtered_count = 0

        for candidate in candidates:
            if contains_excluded_terms(candidate, excluded_keywords):
                continue
            filtered_count += 1
            key = paper_dedupe_key(candidate)
            match_entry = {
                "query": variant.query,
                "type": variant.type,
                "facet": variant.type,
                "priority": variant.priority,
                "score": float(candidate.get("relevance_score", 0.0)),
            }
            if key not in pool:
                c = dict(candidate)
                c["matched_query_variants"] = [match_entry]
                pool[key] = c
            else:
                entry = pool[key]
                if float(candidate.get("relevance_score", 0) or 0) > float(entry.get("relevance_score", 0) or 0):
                    entry["relevance_score"] = candidate.get("relevance_score", 0)
                nab = (candidate.get("abstract") or "") or ""
                eab = (entry.get("abstract") or "") or ""
                if len(nab) > len(eab):
                    entry["abstract"] = nab
                entry.setdefault("matched_query_variants", []).append(match_entry)

        if db is not None and search_run_id is not None:
            log_variant_trace(
                db,
                search_run_id=search_run_id,
                query_variant=variant.query,
                variant_type=variant.type,
                priority=variant.priority,
                provider="live_combined",
                raw_candidate_count=raw_count,
                filtered_candidate_count=filtered_count,
                deduped_candidate_count=max(0, len(pool) - before_pool_size),
                latency_ms=int(time.time() * 1000) - start_ms,
            )

    if paper_profile is not None and search_mode in ("paper_aware", "hybrid"):
        for seed_query in paper_profile_seed_queries(paper_profile, max_queries=3):
            start_ms = int(time.time() * 1000)
            before_pool_size = len(pool)
            try:
                pc_candidates = live_candidate_search(
                    query=seed_query,
                    topic_description=topic_description,
                    source_limit=max_candidates_per_query,
                    append_topic_description=False,
                )
            except Exception as e:
                if db is not None and search_run_id is not None:
                    log_variant_trace(
                        db,
                        search_run_id=search_run_id,
                        query_variant=seed_query,
                        variant_type="paper_profile_seed",
                        priority=0.85,
                        provider="live_combined",
                        latency_ms=int(time.time() * 1000) - start_ms,
                        error=str(e),
                    )
                print(f"Warning: Paper profile seed query '{seed_query[:60]}' failed: {e}")
                continue
            
            raw_count = len(pc_candidates or [])
            filtered_count = 0
            
            for candidate in pc_candidates or []:
                if contains_excluded_terms(candidate, excluded_keywords):
                    continue
                filtered_count += 1
                key = paper_dedupe_key(candidate)
                match_entry = {
                    "query": seed_query,
                    "type": "paper_profile_seed",
                    "facet": "paper_profile",
                    "priority": 0.85,
                    "score": float(candidate.get("relevance_score", 0.0)),
                }
                if key not in pool:
                    c = dict(candidate)
                    c["matched_query_variants"] = [match_entry]
                    pool[key] = c
                else:
                    entry = pool[key]
                    if float(candidate.get("relevance_score", 0) or 0) > float(
                        entry.get("relevance_score", 0) or 0
                    ):
                        entry["relevance_score"] = candidate.get("relevance_score", 0)
                    nab = (candidate.get("abstract") or "") or ""
                    eab = (entry.get("abstract") or "") or ""
                    if len(nab) > len(eab):
                        entry["abstract"] = nab
                    entry.setdefault("matched_query_variants", []).append(match_entry)
            
            if db is not None and search_run_id is not None:
                log_variant_trace(
                    db,
                    search_run_id=search_run_id,
                    query_variant=seed_query,
                    variant_type="paper_profile_seed",
                    priority=0.85,
                    provider="live_combined",
                    raw_candidate_count=raw_count,
                    filtered_candidate_count=filtered_count,
                    deduped_candidate_count=max(0, len(pool) - before_pool_size),
                    latency_ms=int(time.time() * 1000) - start_ms,
                )

    if not pool:
        first_variant = query_plan.query_variants[0] if query_plan.query_variants else None
        fallback_q = first_variant.query if first_variant else original_query
        start_ms = int(time.time() * 1000)
        try:
            fb_candidates = live_candidate_search(
                query=fallback_q,
                topic_description=topic_description,
                source_limit=max_candidates_per_query,
                append_topic_description=True,
            )
        except Exception as e:
            if db is not None and search_run_id is not None:
                log_variant_trace(
                    db,
                    search_run_id=search_run_id,
                    query_variant=fallback_q,
                    variant_type="fallback",
                    priority=float(first_variant.priority if first_variant else 1.0),
                    provider="live_combined",
                    latency_ms=int(time.time() * 1000) - start_ms,
                    error=str(e),
                )
            print(f"Warning: Fallback query failed: {e}")
            fb_candidates = []
        
        raw_count = len(fb_candidates or [])
        filtered_count = 0
        
        for candidate in fb_candidates or []:
            if contains_excluded_terms(candidate, excluded_keywords):
                continue
            filtered_count += 1
            key = paper_dedupe_key(candidate)
            match_entry = {
                "query": fallback_q,
                "type": first_variant.type if first_variant else "original",
                "facet": first_variant.type if first_variant else "original",
                "priority": float(first_variant.priority if first_variant else 1.0),
                "score": float(candidate.get("relevance_score", 0.0)),
            }
            if key not in pool:
                c = dict(candidate)
                c["matched_query_variants"] = [match_entry]
                pool[key] = c
            else:
                entry = pool[key]
                if float(candidate.get("relevance_score", 0) or 0) > float(entry.get("relevance_score", 0) or 0):
                    entry["relevance_score"] = candidate.get("relevance_score", 0)
                nab = (candidate.get("abstract") or "") or ""
                eab = (entry.get("abstract") or "") or ""
                if len(nab) > len(eab):
                    entry["abstract"] = nab
                entry.setdefault("matched_query_variants", []).append(match_entry)
        
        if db is not None and search_run_id is not None:
            log_variant_trace(
                db,
                search_run_id=search_run_id,
                query_variant=fallback_q,
                variant_type="fallback",
                priority=float(first_variant.priority if first_variant else 1.0),
                provider="live_combined",
                raw_candidate_count=raw_count,
                filtered_candidate_count=filtered_count,
                deduped_candidate_count=len(pool),
                latency_ms=int(time.time() * 1000) - start_ms,
            )

    profile_embedding: list[float] | None = None
    if paper_profile is not None and search_mode in ("paper_aware", "hybrid"):
        pt = paper_profile_to_search_text(paper_profile).strip()
        if len(pt) >= 20:
            try:
                profile_embedding = embed_text(pt[:8000])
                _log.debug("Precomputed paper profile embedding once for scoring pass")
            except Exception as exc:
                _log.warning("Paper profile embedding precompute failed: %s", exc)

    tp = topic_profile if use_personalization else {}
    candidates_list = list(pool.values())
    candidate_embeddings: dict[str, list[float]] = {}
    if paper_profile is not None and candidates_list:
        candidate_texts = [
            f"{c.get('title', '')} {c.get('abstract', '')}".strip()[:8000] for c in candidates_list
        ]
        try:
            vectors = embed_texts(candidate_texts)
            candidate_embeddings = {
                paper_dedupe_key(candidates_list[i]): vectors[i]
                for i in range(min(len(candidates_list), len(vectors)))
            }
        except Exception as exc:
            _log.warning("Batch candidate embeddings failed: %s", exc)

    for c in candidates_list:
        mv = c.get("matched_query_variants") or []
        eff_profile = (
            paper_profile
            if search_mode in ("paper_aware", "hybrid") and paper_profile is not None
            else None
        )
        dk = paper_dedupe_key(c)
        final, breakdown = score_variant_components(
            paper=c,
            original_query=original_query,
            matched_variants=mv,
            query_plan=query_plan,
            topic_profile=tp,
            ai_extracted_keywords=ai_extracted_keywords or [],
            use_personalization=use_personalization,
            search_mode=search_mode,
            paper_profile=eff_profile,
            relation_types=relation_types,
            paper_profile_embedding=profile_embedding,
            candidate_embedding=candidate_embeddings.get(dk),
        )
        c["relevance_score"] = round(float(final) * 100, 2)
        c["score_breakdown"] = _scale_breakdown_to_display(breakdown)

    candidates_list.sort(key=lambda x: float(x.get("relevance_score", 0.0)), reverse=True)
    return candidates_list[:top_k]


def hybrid_planned_search(
    *,
    query_plan: QueryPlan,
    topic_description: str,
    original_query: str,
    top_k: int = 10,
    topic_id: int = 0,
    user_id: int = 0,
    use_personalization: bool = True,
    paper_profile: Optional[PaperProfile] = None,
    max_candidates_per_query: int = 20,
    excluded_keywords: Optional[list[str]] = None,
    ai_extracted_keywords: Optional[list[str]] = None,
    topic_profile: Optional[dict] = None,
    relation_types: Optional[list[str]] = None,
    db: Optional[Session] = None,
    search_run_id: Optional[int] = None,
) -> list[dict]:
    live = planned_multi_query_search(
        query_plan=query_plan,
        topic_description=topic_description,
        original_query=original_query,
        top_k=max(top_k * 2, 20),
        topic_id=topic_id,
        user_id=user_id,
        use_personalization=use_personalization,
        paper_profile=paper_profile,
        search_mode="hybrid",
        max_candidates_per_query=max_candidates_per_query,
        excluded_keywords=excluded_keywords,
        ai_extracted_keywords=ai_extracted_keywords,
        topic_profile=topic_profile,
        relation_types=relation_types,
        db=db,
        search_run_id=search_run_id,
    )

    indexed: list[dict] = []
    try:
        from ..services.retrieval import rag_search

        for v in query_plan.query_variants[:4]:
            start_ms = int(time.time() * 1000)
            try:
                hits = rag_search(
                    v.query,
                    topic_description,
                    top_k=max(8, max_candidates_per_query // 2),
                    user_profile=topic_profile if use_personalization else None,
                    user_id=user_id,
                    topic_id=topic_id,
                )
                nhits = len(hits or [])
                for h in hits:
                    ih = dict(h)
                    rs = float(ih.get("relevance_score", 0) or 0)
                    if rs <= 1.0:
                        rs = rs * 100
                    ih["relevance_score"] = rs
                    ih["matched_query_variants"] = [
                        {
                            "query": v.query,
                            "type": "qdrant",
                            "facet": "indexed",
                            "priority": v.priority,
                            "score": rs,
                        }
                    ]
                    indexed.append(ih)
                if db is not None and search_run_id is not None:
                    log_variant_trace(
                        db,
                        search_run_id=search_run_id,
                        query_variant=v.query,
                        variant_type="qdrant",
                        priority=v.priority,
                        provider="qdrant",
                        raw_candidate_count=nhits,
                        filtered_candidate_count=nhits,
                        deduped_candidate_count=nhits,
                        latency_ms=int(time.time() * 1000) - start_ms,
                    )
            except Exception as exc:
                if db is not None and search_run_id is not None:
                    log_variant_trace(
                        db,
                        search_run_id=search_run_id,
                        query_variant=v.query,
                        variant_type="qdrant",
                        priority=v.priority,
                        provider="qdrant",
                        latency_ms=int(time.time() * 1000) - start_ms,
                        error=str(exc),
                    )
                qprev = v.query[:48] + ("..." if len(v.query) > 48 else "")
                print(f"Hybrid Qdrant variant failed ({qprev}): {exc}")
    except Exception as exc:
        print(f"Hybrid indexed leg failed: {exc}")

    pool: dict[str, dict] = {}
    for p in live + indexed:
        if contains_excluded_terms(p, excluded_keywords):
            continue
        key = paper_dedupe_key(p)
        if key not in pool:
            pool[key] = dict(p)
        else:
            ex = pool[key]
            if float(p.get("relevance_score", 0) or 0) > float(ex.get("relevance_score", 0) or 0):
                ex["relevance_score"] = p.get("relevance_score", 0)
            ex.setdefault("matched_query_variants", []).extend(p.get("matched_query_variants") or [])

    out = list(pool.values())
    profile_embedding: list[float] | None = None
    if paper_profile is not None:
        pt = paper_profile_to_search_text(paper_profile).strip()
        if len(pt) >= 20:
            try:
                profile_embedding = embed_text(pt[:8000])
            except Exception as exc:
                _log.warning("Hybrid paper profile embedding precompute failed: %s", exc)

    tp = topic_profile if use_personalization else {}
    hybrid_candidate_embeddings: dict[str, list[float]] = {}
    if paper_profile is not None and out:
        htexts = [f"{c.get('title', '')} {c.get('abstract', '')}".strip()[:8000] for c in out]
        try:
            hvecs = embed_texts(htexts)
            hybrid_candidate_embeddings = {
                paper_dedupe_key(out[i]): hvecs[i] for i in range(min(len(out), len(hvecs)))
            }
        except Exception as exc:
            _log.warning("Hybrid batch candidate embeddings failed: %s", exc)

    for c in out:
        mv = c.get("matched_query_variants") or []
        hdk = paper_dedupe_key(c)
        final, breakdown = score_variant_components(
            paper=c,
            original_query=original_query,
            matched_variants=mv,
            query_plan=query_plan,
            topic_profile=tp,
            ai_extracted_keywords=ai_extracted_keywords or [],
            use_personalization=use_personalization,
            search_mode="hybrid",
            paper_profile=paper_profile,
            relation_types=relation_types,
            paper_profile_embedding=profile_embedding,
            candidate_embedding=hybrid_candidate_embeddings.get(hdk),
        )
        c["relevance_score"] = round(float(final) * 100, 2)
        bd = _scale_breakdown_to_display(breakdown)
        bd["mode"] = "hybrid"
        c["score_breakdown"] = bd

    out.sort(key=lambda x: float(x.get("relevance_score", 0.0)), reverse=True)
    return out[:top_k]
