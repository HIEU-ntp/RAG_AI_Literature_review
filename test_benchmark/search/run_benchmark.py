import argparse
import heapq
import json
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from test_benchmark.search.bm25 import BM25Index
from test_benchmark.search.metrics import (
    aggregate_mean,
    average_precision,
    hit_rate_at_k,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
)
from test_benchmark.search.rrf import rrf_fuse
from test_benchmark.search.scidocs_io import default_scidocs_root, iter_eval_pairs
from test_benchmark.search.tfidf_cosine import TfIdfCosineIndex
from test_benchmark.search.tokenize import tokenize

RRF_DEPTH = 1000


def _top_indices(scores: Sequence[float], k: int) -> List[int]:
    n = len(scores)
    if n == 0:
        return []
    if k >= n:
        return sorted(range(n), key=lambda i: scores[i], reverse=True)
    return heapq.nlargest(k, range(n), key=lambda i: scores[i])


def _ranked_top_by_score(scores: Sequence[float], k: int) -> List[int]:
    idx = _top_indices(scores, k)
    return sorted(idx, key=lambda i: scores[i], reverse=True)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="SciDocs search benchmark")
    parser.add_argument(
        "--data-root",
        type=Path,
        default=default_scidocs_root(root),
        help="Folder containing queries.jsonl, corpus.jsonl, qrels/test.tsv",
    )
    parser.add_argument(
        "--methods",
        type=str,
        default="bm25,bm25_k12,tfidf,rrf_bm25_tfidf",
        help="Comma-separated: bm25, bm25_k12, tfidf, rrf_bm25_tfidf",
    )
    parser.add_argument("--limit-queries", type=int, default=0)
    parser.add_argument("--output-json", type=Path, default=None)
    args = parser.parse_args()
    data = args.data_root
    qp = data / "queries.jsonl"
    cp = data / "corpus.jsonl"
    qr = data / "qrels" / "test.tsv"
    for p in (qp, cp, qr):
        if not p.is_file():
            print(f"Missing required file: {p}", file=sys.stderr)
            sys.exit(1)
    queries, corpus_docs, qrels = iter_eval_pairs(qp, cp, qr)
    doc_ids = [d.doc_id for d in corpus_docs]
    tokenized = [
        tokenize((d.title or "") + "\n" + (d.text or "")) for d in corpus_docs
    ]
    bm25 = BM25Index(tokenized, k1=1.5, b=0.75)
    bm25_k12 = BM25Index(tokenized, k1=1.2, b=0.75)
    tfidf = TfIdfCosineIndex(tokenized)
    wanted = {m.strip() for m in args.methods.split(",") if m.strip()}
    eval_queries = [(qid, qtext) for qid, qtext in queries if qid in qrels]
    if args.limit_queries > 0:
        eval_queries = eval_queries[: args.limit_queries]
    results: Dict[str, Dict[str, float]] = {}
    for method in sorted(wanted):
        ndcgs: List[float] = []
        p10s: List[float] = []
        r20s: List[float] = []
        r50s: List[float] = []
        aps: List[float] = []
        hrs: List[float] = []
        for qid, qtext in eval_queries:
            rel = qrels[qid]
            if not rel:
                continue
            qt = tokenize(qtext)
            if method == "bm25":
                scores = bm25.scores(qt)
            elif method == "bm25_k12":
                scores = bm25_k12.scores(qt)
            elif method == "tfidf":
                scores = tfidf.scores(qt)
            elif method == "rrf_bm25_tfidf":
                s1 = bm25.scores(qt)
                s2 = tfidf.scores(qt)
                r1 = _ranked_top_by_score(s1, RRF_DEPTH)
                r2 = _ranked_top_by_score(s2, RRF_DEPTH)
                fused = rrf_fuse([r1, r2])
                order = [i for i, _ in fused]
                ranked_ids = [doc_ids[i] for i in order[:50]]
                ndcgs.append(ndcg_at_k(ranked_ids, rel, 10))
                p10s.append(precision_at_k(ranked_ids, rel, 10))
                r20s.append(recall_at_k(ranked_ids, rel, 20))
                r50s.append(recall_at_k(ranked_ids, rel, 50))
                aps.append(average_precision(ranked_ids, rel))
                hrs.append(hit_rate_at_k(ranked_ids, rel, 10))
                continue
            else:
                print(f"Unknown method: {method}", file=sys.stderr)
                sys.exit(2)
            top_idx = sorted(
                _top_indices(scores, 50), key=lambda i: scores[i], reverse=True
            )
            ranked_ids = [doc_ids[i] for i in top_idx]
            ndcgs.append(ndcg_at_k(ranked_ids, rel, 10))
            p10s.append(precision_at_k(ranked_ids, rel, 10))
            r20s.append(recall_at_k(ranked_ids, rel, 20))
            r50s.append(recall_at_k(ranked_ids, rel, 50))
            aps.append(average_precision(ranked_ids, rel))
            hrs.append(hit_rate_at_k(ranked_ids, rel, 10))
        results[method] = {
            "nDCG@10": aggregate_mean(ndcgs),
            "Precision@10": aggregate_mean(p10s),
            "Recall@20": aggregate_mean(r20s),
            "Recall@50": aggregate_mean(r50s),
            "MAP": aggregate_mean(aps),
            "HR@10": aggregate_mean(hrs),
            "num_queries": float(len(ndcgs)),
        }
    out_text = json.dumps(results, indent=2)
    print(out_text)
    if args.output_json:
        args.output_json.write_text(out_text, encoding="utf-8")


if __name__ == "__main__":
    main()
