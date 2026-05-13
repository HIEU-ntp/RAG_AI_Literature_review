import math
from typing import List, Sequence, Set


def dcg_at_k(rels: Sequence[float], k: int) -> float:
    s = 0.0
    for i, r in enumerate(rels[:k], start=1):
        s += (2**r - 1.0) / math.log2(i + 1.0)
    return s


def ndcg_at_k(ranked_doc_ids: Sequence[str], relevant: Set[str], k: int) -> float:
    rels = [1.0 if d in relevant else 0.0 for d in ranked_doc_ids[:k]]
    num_rel = len(relevant)
    ideal_len = min(num_rel, k)
    ideal_rels = [1.0] * ideal_len
    idcg = dcg_at_k(ideal_rels, k)
    if idcg <= 0.0:
        return 0.0
    return dcg_at_k(rels, k) / idcg


def precision_at_k(ranked_doc_ids: Sequence[str], relevant: Set[str], k: int) -> float:
    if k <= 0:
        return 0.0
    top = ranked_doc_ids[:k]
    hits = sum(1 for d in top if d in relevant)
    return hits / float(k)


def recall_at_k(ranked_doc_ids: Sequence[str], relevant: Set[str], k: int) -> float:
    if not relevant:
        return 0.0
    top = set(ranked_doc_ids[:k])
    hits = len(top & relevant)
    return hits / float(len(relevant))


def average_precision(ranked_doc_ids: Sequence[str], relevant: Set[str]) -> float:
    if not relevant:
        return 0.0
    ap = 0.0
    hits = 0
    for i, d in enumerate(ranked_doc_ids, start=1):
        if d in relevant:
            hits += 1
            ap += hits / float(i)
    return ap / float(len(relevant))


def hit_rate_at_k(ranked_doc_ids: Sequence[str], relevant: Set[str], k: int) -> float:
    if not relevant:
        return 0.0
    top = ranked_doc_ids[:k]
    return 1.0 if any(d in relevant for d in top) else 0.0


def aggregate_mean(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / float(len(values))
