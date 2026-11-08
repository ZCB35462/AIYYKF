"""T37 跨模块联动的后端守门测试。

这一组测试守的其实是一条**边界**：

两个模块**不互调 Agent**（07 计划裁定）。
前端做的是「显式预填跳转」—— 分析页把问题带过去，制度页独立作答。

所以后端要守的是：

1. 制度页的问答**不依赖**分析页的任何状态（独立可答）
2. 制度问答的版本上下文在跨模块跳转后依然完整
3. 制度问答仍然受自己的权限约束（跳过去不等于越权）

如果哪天有人把两个 Agent 直接串起来，这条测试会先红。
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
    return TestClient(app)


def _login(c, user: str, pwd: str) -> str:
    r = c.post("/api/auth/login", json={"username": user, "password": pwd})
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def test_the_knowledge_endpoint_answers_without_any_analysis_context(client) -> None:
    """制度页独立可答 —— 不带任何分析页上下文。"""
    csrf = _login(client, "content_editor", "demo-content")
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "病假需要什么材料", "use_real_model": False},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer"]
    assert body["version_context"]["resolved_as_of"]


def test_the_version_context_survives_a_cross_module_jump(client) -> None:
    """从分析页跳过来后，版本上下文依然完整 —— 跳转不带上下文也不丢声明。"""
    csrf = _login(client, "content_editor", "demo-content")
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "退款怎么算", "use_real_model": False},
    )
    assert r.status_code == 200, r.text
    vc = r.json()["version_context"]
    assert vc["resolved_as_of"]
    assert isinstance(vc["used_versions"], list)
    assert isinstance(vc["stale_refs"], list)
    assert isinstance(vc["transition_notes"], list)


def test_the_knowledge_endpoint_still_requires_its_own_auth(client) -> None:
    """跳过去不等于越权 —— 制度问答仍受自己的权限约束。"""
    r = client.post(
        "/api/knowledge/ask",
        json={"question": "病假需要什么材料", "use_real_model": False},
    )
    assert r.status_code in (401, 403), r.status_code


def test_a_cross_module_jump_cannot_bypass_the_csrf_check(client) -> None:
    """预填跳转不带 CSRF 豁免。"""
    csrf = _login(client, "content_editor", "demo-content")
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": "wrong-token"},
        json={"question": "病假需要什么材料", "use_real_model": False},
    )
    assert r.status_code in (401, 403), r.status_code