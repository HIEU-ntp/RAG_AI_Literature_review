import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Set, Tuple


@dataclass(frozen=True)
class SciDocsCorpusDoc:
    doc_id: str
    title: str
    text: str


def load_queries(path: Path) -> List[Tuple[str, str]]:
    rows: List[Tuple[str, str]] = []
    with path.open("r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            rows.append((str(obj["_id"]), str(obj["text"])))
    return rows


def load_corpus(path: Path) -> List[SciDocsCorpusDoc]:
    docs: List[SciDocsCorpusDoc] = []
    with path.open("r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            docs.append(
                SciDocsCorpusDoc(
                    doc_id=str(obj["_id"]),
                    title=str(obj.get("title", "")),
                    text=str(obj.get("text", "")),
                )
            )
    return docs


def load_qrels(path: Path) -> Dict[str, Set[str]]:
    qrels: Dict[str, Set[str]] = {}
    with path.open("r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) < 3:
                parts = line.split()
            if len(parts) < 3:
                continue
            qid, did, score = parts[0], parts[1], parts[2]
            if int(float(score)) <= 0:
                continue
            qrels.setdefault(qid, set()).add(did)
    return qrels


def default_scidocs_root(project_root: Path) -> Path:
    return project_root / "dataset" / "scidocs" / "scidocs"


def iter_eval_pairs(
    queries_path: Path,
    corpus_path: Path,
    qrels_path: Path,
) -> Tuple[List[Tuple[str, str]], List[SciDocsCorpusDoc], Dict[str, Set[str]]]:
    queries = load_queries(queries_path)
    corpus = load_corpus(corpus_path)
    qrels = load_qrels(qrels_path)
    return queries, corpus, qrels
