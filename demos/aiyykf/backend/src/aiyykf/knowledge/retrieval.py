"""Hybrid retrieval: BM25 + RRF fusion (T10). Dense/Qdrant optional.

**T53 扩展**：
- 中文分词策略可切换（`_tokenize` 的策略参数）
- BM25 的 k1 / b 可注入（构造函数早已支持，这里只是把它接进 profile）

**为什么中文分词策略是中文 BM25 的第一影响因素**

当前实现（`bigram`）把中文切成**单字 + 相邻二字组**。
这是无词典的做法，对短文本很稳，但它把一个词拆成了多个 token：

    "病假" -> ["病", "假", "病假"]

好处是**不需要词典**，且对未登录词（制度里的专有名词、
自造词）不失效。
坏处是**「请假」和「假请」在 token 层面几乎一样** ——
语义边界被稀释了，BM25 会把无关的块也召回来。

**这正是要对比的东西**：不是「分词越细越好」，而是
「在中文制度这种短文本上，字 bigram 与词典最大匹配各自的召回/排序代价」。
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterable

_TOKEN = re.compile(r"[\w一-鿿]+")

# --- 中文停用字（词典分词时剥掉） ---
# 只收**制度文本里高频但无检索价值**的字。
# 刻意保守：漏掉一个停用字只是多一点噪声，
# 多剔一个实词就是**把正确答案剔没了**。
_STOP_CHARS = frozenset("的了是在和与及或就有无为对于之其此该并等中不也我你他她它们个上下以到")


def _split_pieces(text: str) -> list[str]:
    """切成「拉丁词」与「中文串」两类。"""
    out: list[str] = []
    for piece in _TOKEN.findall(text):
        if re.search(r"[一-鿿]", piece):
            out.append(piece)
        else:
            out.append(piece.lower())
    return out


def _tokens_bigram(piece: str) -> list[str]:
    """单字 + 相邻二字组（当前默认）。"""
    chars = list(piece)
    out = list(chars)
    for i in range(len(chars) - 1):
        out.append(chars[i] + chars[i + 1])
    return out


def _tokens_unigram(piece: str) -> list[str]:
    """只有单字。**基线对照** —— 用来量 bigram 到底带来了多少。"""
    return list(piece)


def _tokens_maxmatch(piece: str, lexicon: frozenset[str]) -> list[str]:
    """简单词典最大匹配（正向最长优先）。

    **刻意不追求分词质量** —— 制度文本里的专有名词
    （「云栖零售」「待检」「加签」）不可能都在通用词典里。
    这个策略的作用是量出「有词典 vs 没词典」的差别，
    顺便暴露一个真实问题：**词典覆盖不到的词会被切碎**。
    """
    out: list[str] = []
    i = 0
    n = len(piece)
    while i < n:
        hit = None
        for size in (4, 3, 2):
            if i + size <= n and piece[i : i + size] in lexicon:
                hit = piece[i : i + size]
                break
        if hit is not None:
            out.append(hit)
            i += len(hit)
        else:
            out.append(piece[i])
            i += 1
    return out


def _tokens_keyword(piece: str, lexicon: frozenset[str]) -> list[str]:
    """关键词抽取：只保留词典命中的词 + 长单字。

    更激进 —— 未命中的单字直接丢掉。
    **代价是漏召回**：如果金标词不在词典里，这条就废了。
    """
    out: list[str] = []
    for tok in _tokens_maxmatch(piece, lexicon):
        if len(tok) > 1:
            if tok in lexicon:
                out.append(tok)
        elif tok not in _STOP_CHARS:
            out.append(tok)
    return out


def build_lexicon(texts: Iterable[str]) -> frozenset[str]:
    """从语料里长出一份词典（2–4 字的候选词）。

    **这是有意的简化**：真实项目应该用 jieba / 领域词表，
    这里只用**语料自身的高频组合**，
    这样词典质量的变化不会掩盖分词策略本身的差别。
    """
    freq: Counter[str] = Counter()
    for text in texts:
        for piece in _split_pieces(text):
            if not re.search(r"[一-鿿]", piece):
                continue
            chars = list(piece)
            for size in (2, 3, 4):
                for i in range(len(chars) - size + 1):
                    gram = "".join(chars[i : i + size])
                    if gram not in _STOP_CHARS:
                        freq[gram] += 1
    # 只保留出现 2 次以上的组合 —— 单次出现的大概率是噪声
    return frozenset(g for g, c in freq.items() if c >= 2)


TOKENIZERS: tuple[str, ...] = ("bigram", "unigram", "maxmatch", "keyword")


def tokenize(
    text: str,
    strategy: str = "bigram",
    *,
    lexicon: frozenset[str] | None = None,
) -> list[str]:
    """按策略切词。

    `bigram` / `unigram` 不需要词典；
    `maxmatch` / `keyword` 需要 —— 没给就报错，
    **不静默退化**（退化成 unigram 只会让对比结果失去意义）。
    """
    if strategy not in TOKENIZERS:
        raise ValueError(f"unknown tokenizer strategy: {strategy}")
    tokens: list[str] = []
    for piece in _split_pieces(text):
        if not re.search(r"[一-鿿]", piece):
            tokens.append(piece)
            continue
        if strategy == "bigram":
            tokens.extend(_tokens_bigram(piece))
        elif strategy == "unigram":
            tokens.extend(_tokens_unigram(piece))
        else:
            if lexicon is None:
                raise ValueError(f"tokenizer {strategy} requires a lexicon")
            if strategy == "maxmatch":
                tokens.extend(_tokens_maxmatch(piece, lexicon))
            else:
                tokens.extend(_tokens_keyword(piece, lexicon))
    return tokens


def _tokenize(text: str) -> list[str]:
    """**向后兼容**的默认切词（T10 起的既有行为，不变）。"""
    return tokenize(text, "bigram")


@dataclass(frozen=True)
class Hit:
    doc_id: str
    score: float
    text: str = ""


class BM25Index:
    """In-memory BM25 (k1=1.5, b=0.75) over chunk texts.

    **k1 / b / tokenizer 都可注入** —— T53 用它们做参数扫描。
    """

    def __init__(
        self,
        k1: float = 1.5,
        b: float = 0.75,
        tokenizer: str = "bigram",
        lexicon: frozenset[str] | None = None,
    ) -> None:
        self.k1 = k1
        self.b = b
        self.tokenizer = tokenizer
        self.lexicon = lexicon
        self._docs: dict[str, str] = {}
        self._tf: dict[str, Counter[str]] = {}
        self._df: Counter[str] = Counter()
        self._avg_len: float = 0.0

    def add(self, doc_id: str, text: str) -> None:
        tokens = tokenize(text, self.tokenizer, lexicon=self.lexicon)
        self._docs[doc_id] = text
        self._tf[doc_id] = Counter(tokens)
        for term in self._tf[doc_id]:
            self._df[term] += 1
        total = sum(len(v) for v in self._tf.values())
        self._avg_len = total / max(len(self._tf), 1)

    def search(self, query: str, k: int = 5) -> list[Hit]:
        q_tokens = tokenize(query, self.tokenizer, lexicon=self.lexicon)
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

    RRF 弱点：单腿断层第一（如 BM25 精确命中）会被「两腿均平庸」的文档稀释出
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


def minmax_normalize(scores: dict[str, float]) -> dict[str, float]:
    """Min-max 归一化到 [0, 1]。

    **加权融合必须先归一化** —— BM25 分数无上界，cosine 有界，
    直接相加就是「谁量纲大谁说了算」。
    这正是 RRF 想规避的问题。
    """
    if not scores:
        return {}
    lo = min(scores.values())
    hi = max(scores.values())
    if hi <= lo:
        return {k: 1.0 for k in scores}
    return {k: (v - lo) / (hi - lo) for k, v in scores.items()}


def zscore_normalize(scores: dict[str, float]) -> dict[str, float]:
    """Z-score 归一化。

    与 min-max 的差别：**离群值不压缩其他分数**。
    BM25 分数长尾时，min-max 会被一个极端值压扁。
    """
    if not scores:
        return {}
    n = len(scores)
    mean = sum(scores.values()) / n
    var = sum((v - mean) ** 2 for v in scores.values()) / n
    sd = var ** 0.5
    if sd <= 0:
        return {k: 0.0 for k in scores}
    return {k: (v - mean) / sd for k, v in scores.items()}