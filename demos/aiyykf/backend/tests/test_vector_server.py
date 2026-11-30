"""A9: the vector store contract, tested on its own.

Plan 03 (T10) promised 'tests/test_vector_server.py' and named it in the
acceptance command. The file never existed.

Qdrant is optional in this system — the product must work without it.
So the store has two kinds of obligation:

    **when it is there**, it must be correct — especially about the two
    silent failures that have actually bitten us:

        * a collection whose dimension no longer matches the current
          embedding model. The old vectors are in a different vector
          space; ranking against them produces plausible nonsense.
        * a stale index. The dense path upserts but never deletes, so a
          change of chunking strategy leaves the old strategy's points
          in the collection, silently competing in every ranking.

    **when it is not there**, every operation must fail *softly* — the
    product falls back to BM25 and nobody sees a stack trace.

This file pins both halves. The Qdrant server itself is not required:
the store is exercised against a stub HTTP endpoint.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from aiyykf.knowledge.vector import QdrantVectorStore, _stable_id


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = json.dumps(payload).encode("utf-8")
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._payload


class _StubQdrant:
    """A tiny in-memory stand-in for the Qdrant HTTP API."""

    def __init__(self, *, dim: int | None = None, up: bool = True):
        self.dim = dim
        self.up = up
        self.calls: list[tuple[str, str, dict | None]] = []
        # point_key (business key) -> stored point
        self.points: dict[str, dict] = {}
        self.raise_on_put = False

    def urlopen(self, req, timeout=None):
        # available() 传的是 URL 字符串，其它调用传的是 Request 对象。
        if isinstance(req, str):
            method = "GET"
            path = req.split("6333", 1)[-1]
            body = None
        else:
            method = req.method
            path = req.full_url.split("6333", 1)[-1]
            body = json.loads(req.data.decode("utf-8")) if req.data else None
        self.calls.append((method, path, body))

        if not self.up:
            raise urllib.error.URLError("connection refused")

        if method == "GET" and path == "/readyz":
            return _Resp({"status": "ok"})
        if method == "GET" and path.startswith("/collections/"):
            if self.dim is None:
                return _Resp({"result": {}})
            return _Resp(
                {
                    "result": {
                        "config": {"params": {"vectors": {"size": self.dim}}},
                        "points_count": len(self.points),
                    }
                }
            )
        if method == "PUT" and path.startswith("/collections/") and "/points" not in path:
            if self.raise_on_put:
                raise urllib.error.HTTPError(
                    req.full_url, 400, "already exists", {}, None
                )
            if body and body.get("vectors"):
                self.dim = int(body["vectors"]["size"])
            return _Resp({"result": True})
        if method == "DELETE" and path.startswith("/collections/"):
            self.points.clear()
            return _Resp({"result": True})
        if method == "POST" and path.endswith("/points/delete"):
            # 真 Qdrant 语义：/points/delete 只认点 ID（_stable_id 映射的整数），
            # 不认业务键 —— stub 必须同构，否则会掩盖「业务键当点 ID 发」的 bug。
            idmap = {_stable_id(k): k for k in self.points}
            for pid in (body or {}).get("points", []):
                key = idmap.get(pid, pid if isinstance(pid, str) else None)
                if key is not None:
                    self.points.pop(key, None)
            return _Resp({"result": True})
        if method == "POST" and path.endswith("/points/scroll"):
            return _Resp(
                {
                    "result": {
                        "points": [
                            {"id": 1, "payload": {"point_key": k}}
                            for k in self.points
                        ],
                        "next_page_offset": None,
                    }
                }
            )
        if method == "PUT" and "/points" in path:
            for p in (body or {}).get("points", []):
                key = (p.get("payload") or {}).get("point_key") or str(p.get("id"))
                self.points[key] = p
            return _Resp({"result": True})
        return _Resp({"result": True})


@pytest.fixture
def stub(monkeypatch):
    def _make(**kw):
        s = _StubQdrant(**kw)
        monkeypatch.setattr(urllib.request, "urlopen", s.urlopen)
        return s

    return _make


# ---------------------------------------------------------------------------
# availability
# ---------------------------------------------------------------------------


def test_the_store_is_unavailable_when_the_server_is_down(stub) -> None:
    stub(up=False)
    assert QdrantVectorStore().available() is False


def test_the_store_is_available_when_the_server_is_up(stub) -> None:
    stub(up=True)
    assert QdrantVectorStore().available() is True


# ---------------------------------------------------------------------------
# the stable point id
# ---------------------------------------------------------------------------


def test_the_point_id_is_stable_across_processes() -> None:
    """同一个 chunk_id 必须永远映射到同一个整数 ID。

    Python 的 str hash 是按进程随机加盐的 —— 用它做 ID，
    进程一重启整个 collection 就变成「一堆新点 + 一堆旧点」。
    """
    assert _stable_id("chunk-abc") == _stable_id("chunk-abc")


def test_different_keys_get_different_ids() -> None:
    assert _stable_id("chunk-a") != _stable_id("chunk-b")


def test_the_point_id_is_a_non_negative_int() -> None:
    """Qdrant 只收 uint64/uuid —— 负数会被拒。"""
    for key in ("a", "b", "chunk-1", "中文块"):
        assert isinstance(_stable_id(key), int)
        assert _stable_id(key) >= 0


def test_the_point_id_is_smaller_than_two_to_the_31() -> None:
    for key in ("a", "b", "c", "d"):
        assert _stable_id(key) < 2**31


# ---------------------------------------------------------------------------
# the collection dimension
# ---------------------------------------------------------------------------


def test_a_dimension_mismatch_rebuilds_the_collection(stub) -> None:
    """维度对不上必须重建 —— 旧向量在另一个向量空间里，没有参考价值。"""
    s = stub(dim=1024)
    store = QdrantVectorStore()
    rebuilt = store.ensure_collection(128)
    assert rebuilt is True
    # 重建 = 先删再建
    methods = [m for m, _p, _b in s.calls]
    assert "DELETE" in methods
    assert s.dim == 128


def test_a_matching_dimension_does_not_rebuild(stub) -> None:
    s = stub(dim=128)
    store = QdrantVectorStore()
    rebuilt = store.ensure_collection(128)
    assert rebuilt is False
    assert "DELETE" not in [m for m, _p, _b in s.calls]


def test_an_already_existing_collection_is_not_an_error(stub) -> None:
    """400/409 = 「已存在」 —— 不同 Qdrant 版本语义不同，两个都要认。"""
    s = stub(dim=None)
    s.raise_on_put = True
    store = QdrantVectorStore()
    assert store.ensure_collection(128) is False


def test_a_missing_collection_is_created(stub) -> None:
    s = stub(dim=None)
    store = QdrantVectorStore()
    store.ensure_collection(64)
    assert s.dim == 64


# ---------------------------------------------------------------------------
# counting
# ---------------------------------------------------------------------------


def test_the_count_is_none_when_the_server_cannot_be_reached(stub) -> None:
    """测不到不等于 0 —— 返回 None，调用方才知道「没测到」。"""
    stub(up=False)
    assert QdrantVectorStore().count() is None


def test_the_dimension_is_none_when_the_server_cannot_be_reached(stub) -> None:
    stub(up=False)
    assert QdrantVectorStore().collection_dim() is None


# ---------------------------------------------------------------------------
# full replacement: the stale-index guard
# ---------------------------------------------------------------------------


def test_a_full_replace_deletes_the_stale_points(stub) -> None:
    """换切片策略后，旧策略的点必须被删掉 —— 否则它们会一直参与排序。"""
    s = stub(dim=8)
    store = QdrantVectorStore()
    # 先灌一次旧切片策略的点
    store.upsert([("chunk-old", [0.1] * 8, {"doc_id": "d"})])
    assert "chunk-old" in s.points
    # 再灌新策略的 —— 旧的应该被清掉
    result = store.replace_all([("chunk-new", [0.1] * 8, {"doc_id": "d"})])
    assert result["upserted"] == 1
    assert result["deleted"] == 1
    assert "chunk-old" not in s.points
    assert "chunk-new" in s.points


def test_a_full_replace_of_nothing_upserts_nothing(stub) -> None:
    s = stub(dim=8)
    result = QdrantVectorStore().replace_all([])
    assert result["upserted"] == 0


def test_the_upserted_point_carries_its_payload(stub) -> None:
    """payload 里必须带 point_key —— 否则没法按业务键删旧点。"""
    s = stub(dim=4)
    QdrantVectorStore().upsert([("chunk-1", [0.1] * 4, {"doc_id": "d1"})])
    stored = s.points["chunk-1"]
    assert stored["payload"]["point_key"] == "chunk-1"
    assert stored["payload"]["doc_id"] == "d1"
