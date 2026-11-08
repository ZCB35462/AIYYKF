"""T42 前端质量报告页的后端契约。

页面上每一条规则都必须能追到 YAML 里的规则定义 ——
编号、级别、理由三者缺一，规则就不可审计。
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def client(tmp_path: Path):
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.data.fixtures import build_fixture
    from aiyykf.main import create_app

    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    c = TestClient(app)
    login = c.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert login.status_code == 200, login.text
    return c


def test_the_quality_rules_endpoint_returns_the_library(client) -> None:
    r = client.get("/api/analysis/semantic/quality-rules")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rules"]
    assert body["standards"]
    assert body["version"]
    assert body["severity_counts"]


def test_every_rule_carries_a_code_a_severity_and_a_rationale(client) -> None:
    """编号 / 级别 / 理由三者缺一，规则就不可审计。"""
    r = client.get("/api/analysis/semantic/quality-rules")
    assert r.status_code == 200, r.text
    for rule in r.json()["rules"]:
        assert rule["code"], rule
        assert rule["name"], rule
        assert rule["severity"] in {"blocker", "warning", "info"}, rule
        assert rule["rationale"], rule
        assert rule["expression"], rule


def test_the_blocking_semantics_is_exposed(client) -> None:
    """前端要能区分「阻断激活」和「只报告」—— 那正是 blocks_activation。"""
    r = client.get("/api/analysis/semantic/quality-rules")
    assert r.status_code == 200, r.text
    rules = r.json()["rules"]
    blockers = [x for x in rules if x["blocks_activation"]]
    assert blockers
    for b in blockers:
        assert b["severity"] == "blocker"
        assert b["on_fail"] == "block_activation"
    # 非阻断的规则不得声称阻断
    for x in rules:
        if x["severity"] != "blocker":
            assert not x["blocks_activation"], x


def test_the_severity_counts_match_the_rules(client) -> None:
    r = client.get("/api/analysis/semantic/quality-rules")
    assert r.status_code == 200, r.text
    body = r.json()
    counted = {}
    for rule in body["rules"]:
        counted[rule["severity"]] = counted.get(rule["severity"], 0) + 1
    for level, n in body["severity_counts"].items():
        assert n == counted.get(level, 0)


def test_the_endpoint_requires_authentication(tmp_path: Path) -> None:
    """没登录就不能读规则库 —— 门禁规则不能匿名查看。"""
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.data.fixtures import build_fixture
    from aiyykf.main import create_app

    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    anon = TestClient(app)
    r = anon.get("/api/analysis/semantic/quality-rules")
    assert r.status_code in (401, 403), r.status_code
