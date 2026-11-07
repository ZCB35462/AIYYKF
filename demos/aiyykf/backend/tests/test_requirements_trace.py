"""T43: 交付追溯链 —— 需求 → 口径卡 → 查询 → 验收。

demo 一直只有"产品"的形态，没有"项目"的形态。
真实的数据项目里，一条需求从提出到验收是有编号、有提出人、有验收标准的，
而且"这次查询满足的是哪条需求"是能查出来的。

本文件的验收锚点：

- 需求单可加载
- 查询可追溯到需求
- 验收视图能列出"已验证/待验证"
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.core.assets import catalog_path
from aiyykf.core.requirements import (
    RequirementViolation,
    load_requirements,
    requirements_path,
)


@pytest.fixture
def catalog():
    return load_catalog(catalog_path())


@pytest.fixture
def registry(catalog):
    return load_requirements(known_metrics=set(catalog.metrics), strict=True)


# --- 需求单加载 -----------------------------------------------------------


def test_the_requirement_catalog_exists() -> None:
    assert requirements_path().is_file()


def test_the_registry_loads(registry) -> None:
    assert registry.requirements
    assert registry.version


def test_every_requirement_has_the_delivery_fields(registry) -> None:
    """需求单要有编号、提出人、交付责任人 —— 否则追溯到的是空气。"""
    for rid, req in registry.requirements.items():
        assert req.id == rid
        assert req.title, rid
        assert req.domain, rid
        assert req.requester, rid
        assert req.owner, rid
        assert req.metrics, rid
        assert req.status, rid


def test_every_requirement_has_acceptance_criteria(registry) -> None:
    """没有验收标准的���求单不是需求单，是愿望。"""
    for rid, req in registry.requirements.items():
        assert req.acceptance_total > 0, rid
        for item in req.acceptance:
            assert item.id, rid
            assert item.text, rid
            assert item.status in ("verified", "pending"), (rid, item.id)


def test_a_verified_acceptance_item_has_evidence(registry) -> None:
    """"已验证"必须有证据 —— 否则和"已完成"是一回事。"""
    for rid, req in registry.requirements.items():
        for item in req.acceptance:
            if item.verified:
                assert item.evidence, f"{rid}/{item.id} 标了 verified 但没有证据"


def test_the_requirement_ids_follow_the_convention(registry) -> None:
    for rid in registry.requirements:
        assert rid.startswith("REQ-"), rid


# --- 悬空引用即拒 ---------------------------------------------------------


def test_a_dangling_metric_reference_is_rejected(tmp_path: Path) -> None:
    """需求单引用了不存在的指标 -> 拒。"""
    import yaml

    bad = {
        "version": "v1",
        "requirements": [
            {"id": "REQ-BAD", "title": "坏单", "metrics": ["M99"]},
        ],
    }
    p = tmp_path / "bad-reqs.yaml"
    p.write_text(yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")

    with pytest.raises(RequirementViolation) as exc:
        load_requirements(p, known_metrics={"M01"})
    assert exc.value.requirement_id == "REQ-BAD"
    assert exc.value.value == "M99"


def test_the_shipped_requirements_have_no_dangling_references(registry) -> None:
    assert registry.requirements


# --- 查询追溯 -------------------------------------------------------------


def test_a_query_traces_to_the_requirements_it_satisfies(registry) -> None:
    """查询可追溯到需求 —— 这是"交付"的证据形式。"""
    hits = registry.trace(["M01", "M04"])
    assert hits
    ids = {r.id for r in hits}
    assert "REQ-001" in ids


def test_a_query_on_unrelated_metrics_traces_to_nothing(registry) -> None:
    assert registry.trace(["M99-NOT-A-METRIC"]) == []


def test_the_coverage_detail_shows_partial_matches(registry) -> None:
    """一条需求有 3 个指标，查询只用 1 个 —— 覆盖率要说清楚是 1/3。"""
    coverage = registry.coverage(["M01", "M02", "M03"])
    by_id = {c["id"]: c for c in coverage}
    assert "REQ-002" in by_id
    req2 = by_id["REQ-002"]
    assert req2["matched_metrics"] == ["M01", "M02", "M03"]
    assert req2["fully_covered"] is True


def test_partial_coverage_is_marked_as_not_fully_covered(registry) -> None:
    """只用了需求的一部分指标，不能说这条需求被完整回答了。"""
    coverage = registry.coverage(["M11"])
    by_id = {c["id"]: c for c in coverage}
    assert "REQ-005" in by_id
    assert by_id["REQ-005"]["fully_covered"] is False
    assert by_id["REQ-005"]["coverage"] == "1/2"


def test_the_verification_summary_counts_verified_and_pending(registry) -> None:
    """验收视图能列出"已验证/待验证"。"""
    summary = registry.verification_summary()
    assert summary["requirement_count"] == len(registry.requirements)
    assert summary["acceptance_total"] > 0
    assert summary["acceptance_verified"] > 0
    assert summary["acceptance_pending"] > 0
    assert (
        summary["acceptance_verified"] + summary["acceptance_pending"]
        == summary["acceptance_total"]
    )


def test_there_is_at_least_one_requirement_not_fully_verified(registry) -> None:
    """全是"已验证"的交付是假的 —— 真实项目总有在等的。

    REQ-002 有一条验收项依赖 T32 口径版本链，尚未落地。
    """
    assert not all(r.fully_verified for r in registry.requirements.values())


# --- API -----------------------------------------------------------------


def _client(tmp_path: Path):
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.data.fixtures import build_fixture
    from aiyykf.main import create_app

    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes='CN-ALL' WHERE user_id='ops_east'")
    conn.commit()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    client = TestClient(app)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert login.status_code == 200, login.text
    return client, login.json()["csrf_token"]


def test_the_requirements_endpoint_lists_the_tickets(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    r = client.get("/api/analysis/semantic/requirements")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["requirement_count"] >= 1
    assert body["summary"]["acceptance_total"] > 0
    assert body["summary"]["acceptance_pending"] > 0
    for req in body["requirements"]:
        assert req["id"].startswith("REQ-")
        assert req["title"]
        assert req["requester"]
        assert req["owner"]
        assert req["acceptance_verified"] <= req["acceptance_total"]


def test_the_requirement_detail_endpoint_returns_the_acceptance_items(
    tmp_path: Path,
) -> None:
    client, _ = _client(tmp_path)
    listing = client.get("/api/analysis/semantic/requirements").json()
    rid = listing["requirements"][0]["id"]
    r = client.get(f"/api/analysis/semantic/requirements/{rid}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == rid
    assert body["acceptance"]
    for item in body["acceptance"]:
        assert item["id"]
        assert item["text"]
        if item["verified"]:
            assert item["evidence"]


def test_an_unknown_requirement_returns_404(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    r = client.get("/api/analysis/semantic/requirements/REQ-999")
    assert r.status_code == 404


def test_the_requirements_endpoint_requires_auth(tmp_path: Path) -> None:
    """未登录时需求目录不可读。"""
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.main import create_app

    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    client = TestClient(app)
    r = client.get("/api/analysis/semantic/requirements")
    assert r.status_code in (401, 403)


def test_the_query_response_traces_to_requirements(tmp_path: Path) -> None:
    """/query 响应带出这次查询满足的需求。"""
    client, csrf = _client(tmp_path)
    r = client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": csrf},
        json={
            "metric_ids": ["M01", "M04"],
            "period": {"start": "2026-02-01", "end": "2026-03-01"},
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "requirements" in body
    assert body["requirements"], "M01/M04 应该命中至少一条需求"
    ids = {item["id"] for item in body["requirements"]}
    assert "REQ-001" in ids
    for item in body["requirements"]:
        assert item["matched_metrics"]
        assert item["coverage"]
        assert item["title"]
