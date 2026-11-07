"""Hybrid retrieval: BM25 + RRF fusion (T10). Dense/Qdrant optional."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass


_TOKEN = re.compile(r"[\w一-鿿]+")


def _tokenize(text: str) -> list[str]:
    """Latin words as-is; CJK as unigrams + bigrams for BM25 matching."""
    tokens: list[str] = []
    for piece in _TOKEN.findall(text):
        if re.search(r"[一-鿿]", piece):
            chars = list(piece)
            tokens.extend(chars)
            for i in range(len(chars) - 1):
                tokens.append(chars[i] + chars[i + 1])
        else:
            tokens.append(piece.lower())
    return tokens


@dataclass(frozen=True)
class Hit:
    doc_id: str
    score: float
    text: str = ""


class BM25Index:
    """In-memory BM25 (k1=1.5, b=0.75) over chunk texts."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._docs: dict[str, str] = {}
        self._tf: dict[str, Counter[str]] = {}
        self._df: Counter[str] = Counter()
        self._avg_len: float = 0.0

    def add(self, doc_id: str, text: str) -> None:
        tokens = _tokenize(text)
        self._docs[doc_id] = text
        self._tf[doc_id] = Counter(tokens)
        for term in self._tf[doc_id]:
            self._df[term] += 1
        total = sum(len(v) for v in self._tf.values())
        self._avg_len = total / max(len(self._tf), 1)

    def search(self, query: str, k: int = 5) -> list[Hit]:
        q_tokens = _tokenize(query)
        if not q_tokens or not self._tf:
            return []
        n = len(self._tf)
        scores: dict[str, float] = defaultdict(float)
        for term in q_tokens:
            df = self._df.get(term, 0)
            if df == 0:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for doc_id, tf in self._tf.items():
                f = tf.get(term, 0)
                if not f:
                    continue
                dl = sum(tf.values()) or 1
                denom = f + self.k1 * (1 - self.b + self.b * dl / (self._avg_len or 1))
                scores[doc_id] += idf * (f * (self.k1 + 1)) / denom
        ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:k]
        return [Hit(doc_id=d, score=s, text=self._docs.get(d, "")) for d, s in ranked]


def rrf_scores(rankings: dict[str, list[str]], k: int = 60) -> dict[str, float]:
    """Real RRF scores per doc_id across named rank lists (no placeholders)."""
    scores: dict[str, float] = defaultdict(float)
    for _name, ids in rankings.items():
        for rank, doc_id in enumerate(ids, start=1):
            scores[doc_id] += 1.0 / (k + rank)
    return dict(scores)


def rrf_fuse(rankings: dict[str, list[str]], k: int = 60) -> list[str]:
    """Reciprocal Rank Fusion across named rank lists."""
    scores = rrf_scores(rankings, k=k)
    return [d for d, _ in sorted(scores.items(), key=lambda x: (-x[1], x[0]))]


def rescue_leg_tops(
    fused_ids: list[str],
    rankings: dict[str, list[str]],
    k: int,
    per_leg: int = 2,
) -> list[str]:
    """腿部保底：各检索腿的前 per_leg 名保底进入 top-k 候选池（QA 回归 D3）。

    RRF 弱点：单腿断层第一（如 BM25 精确命中）会被"两腿均平庸"的文档稀释出
    top-k。保底语义：先按各腿名次取前 per_leg 名（去重，按腿顺序），再以融合序
    补满至 k。改变了纯 RRF 的排序语义——现有融合行为测试如断言具体顺序需同步。
    """
    rescued: list[str] = []
    seen: set[str] = set()
    for _leg, ids in rankings.items():
        for doc_id in ids[:per_leg]:
            if doc_id not in seen:
                seen.add(doc_id)
                rescued.append(doc_id)
    out: list[str] = []
    added: set[str] = set()
    for doc_id in rescued + fused_ids:
        if doc_id not in added:
            added.add(doc_id)
            out.append(doc_id)
    return out[:k]
