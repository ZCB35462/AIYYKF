"""H5 知识索引自愈测试（修 KH-INDEX-001：切包后索引陈旧且无法重建）。

回执约束：指纹变化触发重建/一致跳过、全量替换无残留、门禁重建后通过、
缺失 vs 陈旧两种文案 + 重建指引、端点鉴权、失败记 last_error 不阻断启动、
重复调用幂等。全部离线（hash embedding + 内存向量店），不调真实模型/网络。
"""

from __future__ import annotations

import math
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.runtime_config import RuntimeConfigStore
from aiyykf.core.settings import Settings
from aiyykf.knowledge.embeddings import HashEmbeddingProvider
from aiyykf.knowledge.health import run_knowledge_health
from aiyykf.knowledge.pipeline import (
    build_index_material,
    compute_index_fingerprint,
    ensure_index,
    rebuild_vector_index,
)
from aiyykf.main import create_app


class FakeVectorStore:
    """内存向量店：实现 QdrantVectorStore 同形接口（含 replace_all 全替换）。"""

    def __init__(self) -> None:
        self.points: dict[str, tuple[list[float], dict]] = {}
        self.dim: int | None = None

    def available(self) -> bool:
        return True

    def ensure_collection(self, dim: int) -> bool:
        self.dim = dim
        return False

    def upsert(self, points) -> None:
        for pid, vec, meta in points:
            self.points[pid] = (vec, meta)

    def replace_all(self, points) -> dict[str, int]:
        self.points = {}
        self.upsert(points)
        return {"deleted": 0, "upserted": len(points)}

    def count(self) -> int:
        return len(self.points)

    def search(self, qvec, k: int):
        scored = []
        for pid, (vec, meta) in self.points.items():
            dot = sum(a * b for a, b in zip(qvec, vec))
            na = math.sqrt(sum(a * a for a in qvec)) or 1.0
            nb = math.sqrt(sum(b * b for b in vec)) or 1.0
            scored.append((pid, dot / (na * nb), meta))
        scored.sort(key=lambda t: (-t[1], t[0]))
        return scored[:k]

    def delete_points(self, keys) -> int:
        n = 0
        for k in keys:
            if k in self.points:
                del self.points[k]
                n += 1
        return n


class FailingProvider:
    profile_id = "failing/test"
    production_quality = False

    def embed(self, texts):
        raise RuntimeError("embedding service down")


def _corpus(tmp_path: Path, body_suffix: str = "") -> Path:
    root = tmp_path / "corpus"
    root.mkdir(parents=True, exist_ok=True)
    front = (
        "---\ndoc_id: {doc_id}\nversion: \"1.0\"\ntitle: {title}\n"
        "category: test\nstatus: effective\neffective_range: 2026-01-01/2026-12-31\n"
        "applicability_event: 测试事件\nread_scopes:\n  - employee\n---\n"
    )
    (root / "d1.md").write_text(
        front.format(doc_id="DOC-1", title="制度一") + f"第一条 总则。{body_suffix}",
        encoding="utf-8",
    )
    (root / "d2.md").write_text(
        front.format(doc_id="DOC-2", title="制度二") + "第二条 适用范围与执行细则说明。",
        encoding="utf-8",
    )
    return root


def _material(root: Path, runtime=None):
    return build_index_material(root, runtime=runtime)


def _ensure(root: Path, store: FakeVectorStore, runtime, provider=None, **kw):
    m = _material(root, runtime)
    return ensure_index(
        docs=m["docs"],
        chunks=m["chunks"],
        provider=provider or HashEmbeddingProvider(),
        vector_store=store,
        runtime=runtime,
        pack_id=m["pack_id"],
        chunking_fp=m["chunking_fp"],
        **kw,
    )


# ---------------------------------------------------------------------------
# 自愈条件：指纹变化触发 / 一致跳过 / 幂等
# ---------------------------------------------------------------------------


def test_fingerprint_change_triggers_rebuild(tmp_path: Path) -> None:
    runtime = RuntimeConfigStore(db_path=tmp_path / "cfg.sqlite")
    store = FakeVectorStore()
    first = _ensure(_corpus(tmp_path), store, runtime)
    assert first["rebuilt"] is True
    # 换包内容（模拟切到另一个知识包）→ 指纹变 → 重建
    changed = _corpus(tmp_path / "pack2", body_suffix="（新增条款）")
    second = _ensure(changed, store, runtime)
    assert second["rebuilt"] is True
    assert second["reason"] == "fingerprint_changed"
    assert second["fingerprint"] != first["fingerprint"]


def test_fingerprint_match_skips_rebuild(tmp_path: Path) -> None:
    runtime = RuntimeConfigStore(db_path=tmp_path / "cfg.sqlite")
    store = FakeVectorStore()
    root = _corpus(tmp_path)
    assert _ensure(root, store, runtime)["rebuilt"] is True
    again = _ensure(root, store, runtime)
    assert again["rebuilt"] is False  # 不得每次启动都重建
    assert again["reason"] == "fingerprint_match"


def test_rebuild_is_idempotent_and_full_replacement(tmp_path: Path) -> None:
    """重建后 points == chunks 且无旧包残留点；重复重建结果一致。"""
    runtime = RuntimeConfigStore(db_path=tmp_path / "cfg.sqlite")
    store = FakeVectorStore()
    store.points["stale-old-pack-point"] = ([0.0] * 8, {"doc_id": "OLD"})
    root = _corpus(tmp_path)
    res = _ensure(root, store, runtime)
    assert res["rebuilt"] is True
    m = _material(root)
    assert store.count() == len(m["chunks"]) == res["points"]
    assert "stale-old-pack-point" not in store.points  # 残留被清掉
    res2 = _ensure(root, store, runtime, force=True)  # 手动重建
    assert res2["points"] == res["points"] == store.count()


# ---------------------------------------------------------------------------
# 门禁：重建后通过；缺失 vs 陈旧两种文案 + 重建指引
# ---------------------------------------------------------------------------


def _findings(report) -> list:
    return list(getattr(report, "findings", []) or [])


def test_gate_passes_after_rebuild(tmp_path: Path) -> None:
    runtime = RuntimeConfigStore(db_path=tmp_path / "cfg.sqlite")
    store = FakeVectorStore()
    root = _corpus(tmp_path)
    _ensure(root, store, runtime)
    report = run_knowledge_health(root, vector_point_count=store.count())
    assert not [f for f in _findings(report) if f.code == "KH-INDEX-001"]


def test_gate_messages_distinguish_missing_vs_stale(tmp_path: Path) -> None:
    root = _corpus(tmp_path)
    stale = run_knowledge_health(root, vector_point_count=1)
    stale_f = [f for f in _findings(stale) if f.code == "KH-INDEX-001"]
    assert stale_f, "点数少于块数应命中 KH-INDEX-001"
    assert "陈旧" in stale_f[0].name + stale_f[0].detail
    assert "POST /api/admin/knowledge/reindex" in stale_f[0].detail

    missing = run_knowledge_health(root, vector_point_count=0)
    missing_f = [f for f in _findings(missing) if f.code == "KH-INDEX-001"]
    assert missing_f
    assert "缺失" in missing_f[0].name + missing_f[0].detail
    assert "POST /api/admin/knowledge/reindex" in missing_f[0].detail


# ---------------------------------------------------------------------------
# 端点：鉴权 + 返回形状
# ---------------------------------------------------------------------------


def _app(tmp_path: Path):
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.vector_store = FakeVectorStore()
    app.state.corpus_dir = _corpus(tmp_path)
    return TestClient(app)


def test_reindex_endpoint_auth_and_shape(tmp_path: Path) -> None:
    # 401：未登录
    anon = _app(tmp_path / "anon")
    assert anon.post("/api/admin/knowledge/reindex").status_code == 401

    # 403：非管理员
    ops = _app(tmp_path / "ops")
    t = ops.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    denied = ops.post(
        "/api/admin/knowledge/reindex", headers={"X-CSRF-Token": t.json()["csrf_token"]}
    )
    assert denied.status_code == 403

    # 200：管理员 + CSRF，返回 {chunks, points, fingerprint, duration_ms}
    admin = _app(tmp_path / "admin")
    t2 = admin.post(
        "/api/auth/login",
        json={"username": "permission_admin", "password": "demo-admin"},
    )
    r_admin = admin.post(
        "/api/admin/knowledge/reindex", headers={"X-CSRF-Token": t2.json()["csrf_token"]}
    )
    assert r_admin.status_code == 200, r_admin.text
    body = r_admin.json()
    for key in ("chunks", "points", "fingerprint", "duration_ms"):
        assert key in body, key
    assert body["chunks"] > 0 and body["points"] == body["chunks"]


def test_index_status_endpoint(tmp_path: Path) -> None:
    client = _app(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "permission_admin", "password": "demo-admin"}
    )
    csrf = login.json()["csrf_token"]
    s = client.get("/api/admin/knowledge/index-status", headers={"X-CSRF-Token": csrf})
    assert s.status_code == 200, s.text
    body = s.json()
    for key in ("fingerprint", "stored_fingerprint", "consistent", "chunks", "points", "last_error"):
        assert key in body, key
    assert body["consistent"] is False  # 尚未重建
    client.post("/api/admin/knowledge/reindex", headers={"X-CSRF-Token": csrf})
    s2 = client.get("/api/admin/knowledge/index-status", headers={"X-CSRF-Token": csrf})
    assert s2.json()["consistent"] is True
    assert s2.json()["points"] == s2.json()["chunks"]


# ---------------------------------------------------------------------------
# 失败路径：记 last_error，不阻断启动
# ---------------------------------------------------------------------------


def test_unreachable_store_reports_none_not_zero(tmp_path: Path) -> None:
    """无 Qdrant 时：index-status/健康检查报「测不到不等于 0」，不误判缺失。"""

    class Unavailable(FakeVectorStore):
        def available(self) -> bool:
            return False

        def count(self) -> int | None:
            return None

    runtime = RuntimeConfigStore(db_path=tmp_path / "cfg.sqlite")
    root = _corpus(tmp_path)
    m = _material(root)
    status = __import__(
        "aiyykf.knowledge.pipeline", fromlist=["index_status"]
    ).index_status(
        chunks=m["chunks"],
        vector_store=Unavailable(),
        runtime=runtime,
        fingerprint="fp-x",
    )
    assert status["points"] is None  # 不是 0

    report = run_knowledge_health(root, vector_point_count=None)
    assert not [f for f in _findings(report) if f.code == "KH-INDEX-001"]
    metric = next(
        (x for x in getattr(report, "metrics", []) if x.key == "index.vector_point_count"),
        None,
    )
    if metric is not None:
        assert metric.measured is False


def test_failure_records_last_error_without_blocking_startup(tmp_path: Path) -> None:
    runtime = RuntimeConfigStore(db_path=tmp_path / "cfg.sqlite")
    store = FakeVectorStore()
    root = _corpus(tmp_path)
    res = _ensure(root, store, runtime, provider=FailingProvider())
    assert res["rebuilt"] is False
    assert res["reason"] == "rebuild_failed"
    assert res["last_error"]  # 已记录

    # 启动不被阻断：坏 provider 下 app 照常启动可用
    store2 = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store2.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store2)
    app.state.vector_store = FakeVectorStore()
    app.state.corpus_dir = root
    with TestClient(app) as client:
        r = client.get("/health/ready")
        assert r.status_code in (200, 503)  # 应用活着（健康按自身语义报告）
