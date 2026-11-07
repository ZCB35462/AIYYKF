"""Rerankers for T10-real (E3). Lexical overlap now; API rerank later.

Swap in an HTTP/neural reranker by implementing :class:`RerankProvider` —
same ``rerank(query, items)`` contract, own ``profile_id`` label.
"""

from __future__ import annotations

from typing import Protocol, Sequence

from .retrieval import _tokenize


class RerankProvider(Protocol):
    """Rerank candidate chunks by relevance to the query.

    ``items`` is ``(chunk_id, text)`` in candidate order. Return
    ``[(chunk_id, score)]`` sorted best-first. Scores must be real — do not
    invent placeholders.
    """

    profile_id: str

    def rerank(
        self, query: str, items: Sequence[tuple[str, str]]
    ) -> list[tuple[str, float]]: ...


class LexicalOverlapReranker:
    """Score = share of unique query tokens present in the candidate text.

    Transparent offline baseline (profile ``lex-overlap-v1``). Stable on ties
    (original candidate order preserved). Not an API/neural reranker.
    """

    profile_id = "lex-overlap-v1"

    def rerank(
        self, query: str, items: Sequence[tuple[str, str]]
    ) -> list[tuple[str, float]]:
        q_tokens = set(_tokenize(query))
        if not q_tokens:
            return [(cid, 0.0) for cid, _ in items]
        scored: list[tuple[str, float, int]] = []
        for i, (cid, text) in enumerate(items):
            t_tokens = set(_tokenize(text))
            score = len(q_tokens & t_tokens) / len(q_tokens)
            scored.append((cid, score, i))
        scored.sort(key=lambda item: (-item[1], item[2]))
        return [(cid, score) for cid, score, _ in scored]
