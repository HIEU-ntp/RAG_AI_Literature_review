import math
from collections import defaultdict
from typing import DefaultDict, Dict, List, Sequence, Tuple


class BM25Index:
    def __init__(
        self,
        tokenized_docs: Sequence[Sequence[str]],
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.k1 = k1
        self.b = b
        self.N = len(tokenized_docs)
        self.doc_len = [len(d) for d in tokenized_docs]
        self.avgdl = sum(self.doc_len) / max(1, self.N)
        df: DefaultDict[str, int] = defaultdict(int)
        inverted: DefaultDict[str, List[Tuple[int, int]]] = defaultdict(list)
        for idx, doc in enumerate(tokenized_docs):
            tf: DefaultDict[str, int] = defaultdict(int)
            for w in doc:
                tf[w] += 1
            for w, f in tf.items():
                df[w] += 1
                inverted[w].append((idx, f))
        self.inverted = dict(inverted)
        self.idf: Dict[str, float] = {}
        for w, freq in df.items():
            self.idf[w] = math.log((self.N - freq + 0.5) / (freq + 0.5) + 1.0)

    def scores(self, query_tokens: Sequence[str]) -> List[float]:
        out = [0.0] * self.N
        if self.N == 0:
            return out
        seen_q = set()
        for q in query_tokens:
            if q in seen_q:
                continue
            seen_q.add(q)
            idf = self.idf.get(q)
            if idf is None:
                continue
            postings = self.inverted.get(q)
            if not postings:
                continue
            for doc_idx, f in postings:
                dl = self.doc_len[doc_idx]
                denom = f + self.k1 * (1.0 - self.b + self.b * dl / self.avgdl)
                out[doc_idx] += idf * (f * (self.k1 + 1.0)) / denom
        return out
