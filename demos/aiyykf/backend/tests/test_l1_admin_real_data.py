"""L1 后台真实数据接口测试（文档台账 + 数据集清单）。

回执约束：企业包 12 类/100 篇、切 reviewed-corpus 9 篇、计数与 manifest 一致、
inventory 数值一致（58/10761/185）、缺库不编造（present=false + 数值 null）、
401/403/200、不含正文与 SQL。
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app

DOCS_URL = "/api/admin/knowledge/documents"
INV_URL = "/api/admin/datasets/inventory"


def _app(tmp_path: Path) -> TestClient:
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    return TestClient(app)


def _admin(client: TestClient) -> str:
    r = client.post(
        "/api/auth/login", json={"username": "permission_admin", "password": "demo-admin"}
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def test_enterprise_pack_documents_12_categories_100_docs(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "enterprise-demo")
    client = _app(tmp_path)
    r = client.get(DOCS_URL, headers={"X-CSRF-Token": _admin(client)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "ok"
    assert body["pack"] == "enterprise-demo"
    assert body["doc_count"] == 100
    assert len(body["categories"]) == 12
    assert sum(c["count"] for c in body["categories"]) == 100
    first = body["categories"][0]["docs"][0]
    for key in (
        "doc_id", "title", "version", "status", "owner_dept",
        "effective_range", "doc_type", "read_scopes",
    ):
        assert key in first, key
    assert first["doc_type"] == "制度"  # 来自包 manifest
    assert first["owner_dept"]  # 来自正文首行「责任部门：」
    assert isinstance(first["read_scopes"], list)


def test_reviewed_corpus_pack_switches_to_9_docs(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "reviewed-corpus")
    client = _app(tmp_path)
    body = client.get(DOCS_URL, headers={"X-CSRF-Token": _admin(client)}).json()
    assert body["pack"] == "reviewed-corpus"
    assert body["doc_count"] == 9
    assert sum(c["count"] for c in body["categories"]) == 9
    # reviewed-corpus 无包 manifest → doc_type 如实为 null（不编造）
    first = body["categories"][0]["docs"][0]
    assert first["doc_type"] is None


def test_counts_match_pack_manifest(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "enterprise-demo")
    manifest = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "assets"
            / "enterprise-demo"
            / "manifest.json"
        ).read_text(encoding="utf-8")
    )
    client = _app(tmp_path)
    body = client.get(DOCS_URL, headers={"X-CSRF-Token": _admin(client)}).json()
    assert body["doc_count"] == manifest["counts"]["documents"] == len(manifest["docs"])


def test_inventory_enterprise_matches_manifest(tmp_path: Path) -> None:
    client = _app(tmp_path)
    r = client.get(INV_URL, headers={"X-CSRF-Token": _admin(client)})
    assert r.status_code == 200, r.text
    ent = r.json()["enterprise"]
    assert ent["dataset_id"] == "enterprise-demo"
    assert ent["tables"] == 58
    assert ent["rows_imported"] == 10761
    assert ent["rows_quarantined"] == 185
    assert ent["generated_at"]  # 来自 data/manifest.json
    assert ent["sqlite_present"] is True
    assert ent["window"] and ent["window"]["start"] <= ent["window"]["end"]
    # sqlite 实测（不含 *_quarantine 表）应与 manifest 的 imported 对账一致
    assert ent["rows_total_actual"] == ent["rows_imported"] == 10761


def test_inventory_retail_section(tmp_path: Path) -> None:
    client = _app(tmp_path)
    retail = client.get(INV_URL, headers={"X-CSRF-Token": _admin(client)}).json()["retail"]
    assert retail["dataset_id"] == "toy-lifecycle-v1"
    assert retail["sqlite_present"] is True
    assert retail["rows"] > 0
    assert retail["window"] is None or retail["window"]["start"] <= retail["window"]["end"]


def test_missing_enterprise_db_is_not_fabricated(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "aiyykf.analysis.enterprise_query._resolve_source_db",
        lambda _db, _csv: str(tmp_path / "nope.sqlite"),
    )
    client = _app(tmp_path)
    ent = client.get(INV_URL, headers={"X-CSRF-Token": _admin(client)}).json()["enterprise"]
    assert ent["sqlite_present"] is False
    assert ent["rows_total_actual"] is None  # 不编造
    assert ent["window"] is None


def test_missing_corpus_pack_reports_missing(tmp_path: Path) -> None:
    client = _app(tmp_path)
    client.app.state.corpus_dir = str(tmp_path / "no-such-corpus")
    body = client.get(DOCS_URL, headers={"X-CSRF-Token": _admin(client)}).json()
    assert body["state"] == "missing"
    assert body["doc_count"] == 0 and body["categories"] == []


def test_auth_required_401_403_200(tmp_path: Path) -> None:
    anon = _app(tmp_path)
    assert anon.get(DOCS_URL).status_code == 401
    assert anon.get(INV_URL).status_code == 401
    ops = _app(tmp_path)
    t = ops.post("/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"})
    assert ops.get(DOCS_URL, headers={"X-CSRF-Token": t.json()["csrf_token"]}).status_code == 403
    assert ops.get(INV_URL, headers={"X-CSRF-Token": t.json()["csrf_token"]}).status_code == 403
    admin = _app(tmp_path)
    h = {"X-CSRF-Token": _admin(admin)}
    assert admin.get(DOCS_URL, headers=h).status_code == 200
    assert admin.get(INV_URL, headers=h).status_code == 200


class FakeVectorStore:
    """内存向量店（与 H5 测试同形）：隔离宿主 Qdrant。"""

    def __init__(self) -> None:
        self.points: dict = {}

    def available(self) -> bool:
        return True

    def ensure_collection(self, dim: int) -> bool:
        return False

    def upsert(self, points) -> None:
        for pid, vec, meta in points:
            self.points[pid] = (vec, meta)

    def replace_all(self, points) -> dict:
        self.points = {}
        self.upsert(points)
        return {"deleted": 0, "upserted": len(points)}

    def count(self) -> int:
        return len(self.points)

    def search(self, qvec, k: int):
        return [(pid, 1.0, meta) for pid, (_v, meta) in list(self.points.items())[:k]]

    def delete_points(self, keys) -> int:
        return 0


def _app_with_store(tmp_path: Path):
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    app.state.vector_store = FakeVectorStore()
    return app


def test_index_consistent_true_matches_index_status(tmp_path: Path) -> None:
    """一致时 inventory.index_consistent=true，且与 index-status 同源同值。"""
    from fastapi.testclient import TestClient as TC

    app = _app_with_store(tmp_path)
    with TC(app) as client:
        h = {"X-CSRF-Token": _admin(client)}
        r = client.post("/api/admin/knowledge/reindex", headers=h)
        assert r.status_code == 200, r.text
        inv = client.get(INV_URL, headers=h).json()["enterprise"]
        st = client.get("/api/admin/knowledge/index-status", headers=h).json()
        assert st["consistent"] is True
        assert inv["index_consistent"] is True
        assert inv["index_consistent"] == st["consistent"]


def test_index_consistent_false_when_stored_fingerprint_tampered(tmp_path: Path) -> None:
    """人为制造不一致（改 stored fingerprint）→ 两接口同为 false。"""
    from fastapi.testclient import TestClient as TC

    app = _app_with_store(tmp_path)
    with TC(app) as client:
        h = {"X-CSRF-Token": _admin(client)}
        assert client.post("/api/admin/knowledge/reindex", headers=h).status_code == 200
        client.app.state.runtime_config.set(
            "knowledge.index.fingerprint", "tampered-not-a-real-fingerprint"
        )
        inv = client.get(INV_URL, headers=h).json()["enterprise"]
        st = client.get("/api/admin/knowledge/index-status", headers=h).json()
        assert st["consistent"] is False
        assert inv["index_consistent"] is False
        assert inv["index_consistent"] == st["consistent"]


def test_reviewer_can_read_documents_directory(tmp_path: Path) -> None:
    """technical_reviewer（只读评审）可 200 拿文档目录。"""
    client = _app(tmp_path)
    t = client.post(
        "/api/auth/login",
        json={"username": "technical_reviewer", "password": "demo-tech"},
    )
    r = client.get(DOCS_URL, headers={"X-CSRF-Token": t.json()["csrf_token"]})
    assert r.status_code == 200, r.text
    assert r.json()["doc_count"] > 0


def test_no_relevant_capability_gets_clear_403(tmp_path: Path) -> None:
    """无 view_documents/publish_config 任一能力 → 403 FORBIDDEN 且 message 明确。"""
    client = _app(tmp_path)
    t = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    r = client.get(DOCS_URL, headers={"X-CSRF-Token": t.json()["csrf_token"]})
    assert r.status_code == 403
    err = r.json()["error"]
    assert err["code"] == "FORBIDDEN"
    assert "查看文档" in err["message"] and "发布配置" in err["message"]


def test_write_endpoints_still_require_publish_config(tmp_path: Path) -> None:
    """只读放宽不外溢：写操作（reindex）对 technical_reviewer 仍 403。"""
    client = _app(tmp_path)
    t = client.post(
        "/api/auth/login",
        json={"username": "technical_reviewer", "password": "demo-tech"},
    )
    h = {"X-CSRF-Token": t.json()["csrf_token"]}
    assert client.post("/api/admin/knowledge/reindex", headers=h).status_code == 403
    assert client.get("/api/admin/knowledge/index-status", headers=h).status_code == 403


def test_permission_admin_and_demo_unchanged(tmp_path: Path) -> None:
    """permission_admin / demo 行为不变（200）。"""
    for user, password in (
        ("permission_admin", "demo-admin"),
        ("demo", "demo"),
    ):
        client = _app(tmp_path)
        t = client.post("/api/auth/login", json={"username": user, "password": password})
        r = client.get(DOCS_URL, headers={"X-CSRF-Token": t.json()["csrf_token"]})
        assert r.status_code == 200, (user, r.text)


def test_no_body_text_or_sql_leaks(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "enterprise-demo")
    client = _app(tmp_path)
    h = {"X-CSRF-Token": _admin(client)}
    docs = client.get(DOCS_URL, headers=h)
    inv = client.get(INV_URL, headers=h)
    for resp in (docs, inv):
        assert "SELECT" not in resp.text
        assert "CREATE TABLE" not in resp.text
        assert "特制定本文件" not in resp.text  # 正文不外泄
        assert "sha256" not in resp.text
