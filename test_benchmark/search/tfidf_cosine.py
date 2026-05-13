import math
from collections import defaultdict
from typing import DefaultDict, Dict, List, Sequence, Tuple


class TfIdfCosineIndex:
    def __init__(self, tokenized_docs: Sequence[Sequence[str]]) -> None:
        self.N = len(tokenized_docs)
        df: DefaultDict[str, int] = defaultdict(int)
        doc_tfs: List[DefaultDict[str, int]] = []
        for doc in tokenized_docs:
            tf: DefaultDict[str, int] = defaultdict(int)
            for w in doc:
                tf[w] += 1
            doc_tfs.append(tf)
            for w in tf:
                df[w] += 1
        self.idf: Dict[str, float] = {}
        for w, dfi in df.items():
            self.idf[w] = math.log((self.N + 1.0) / (dfi + 1.0)) + 1.0
        self.postings: Dict[str, List[Tuple[int, float]]] = defaultdict(list)
        self.doc_norm = [0.0] * self.N
        for idx, tf in enumerate(doc_tfs):
            m = max(tf.values()) if tf else 1.0
            for w, c in tf.items():
                w_tf = 0.5 + 0.5 * (c / m)
                w_tfidf = (1.0 + math.log(w_tf)) * self.idf[w]
                self.postings[w].append((idx, w_tfidf))
                self.doc_norm[idx] += w_tfidf * w_tfidf
        self.postings = dict(self.postings)
        for i in range(self.N):
            self.doc_norm[i] = math.sqrt(self.doc_norm[i]) if self.doc_norm[i] > 0 else 1.0

    def scores(self, query_tokens: Sequence[str]) -> List[float]:
        if self.N == 0:
            return []
        q_tf: DefaultDict[str, int] = defaultdict(int)
        for w in query_tokens:
            q_tf[w] += 1
        q_max = max(q_tf.values()) if q_tf else 1.0
        accum: DefaultDict[int, float] = defaultdict(float)
        q_vec_sq = 0.0
        for w, c in q_tf.items():
            plist = self.postings.get(w)
            if not plist:
                continue
            idf = self.idf.get(w, 0.0)
            q_tf_w = 0.5 + 0.5 * (c / q_max)
            q_w = (1.0 + math.log(q_tf_w)) * idf
            q_vec_sq += q_w * q_w
            for doc_idx, wtd in plist:
                accum[doc_idx] += q_w * wtd
        q_norm = math.sqrt(q_vec_sq) if q_vec_sq > 0 else 1.0
        out = [0.0] * self.N
        for doc_idx, s in accum.items():
            out[doc_idx] = s / (q_norm * self.doc_norm[doc_idx])
        return out
