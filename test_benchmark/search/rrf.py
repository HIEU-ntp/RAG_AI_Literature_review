from typing import List, Sequence, Tuple


def rrf_fuse(
    ranked_lists: Sequence[Sequence[int]],
    k: int = 60,
) -> List[Tuple[int, float]]:
    scores: dict[int, float] = {}
    for rlist in ranked_lists:
        for rank, doc_idx in enumerate(rlist, start=1):
            scores[doc_idx] = scores.get(doc_idx, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda x: (-x[1], x[0]))
