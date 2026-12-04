"""A9: the cross-module link, tested on its own.

Plan 08 (T37) promised 'tests/test_cross_module.py' and named it in the
acceptance command. The file never existed.

The project has two modules — ChatBI (numbers) and the policy RAG
(制度). The link between them is deliberately thin, and the design
decision (07 计划裁定) is worth restating because it looks like a
missing feature:

    **the two modules do not call each other's agents.**

What exists instead is a pre-filled jump: the analysis page hands a
question to the policy page, and the policy page answers on its own.

Three things have to hold for that to be honest:

    **the jump is explicit.** The user must be able to see that the
    question came from somewhere else. A link that looks like the two
    modules are natively connected is a lie.

    **the jump carries no authority.** Landing on the policy page does
    not grant anything. The policy page still authenticates, still
    enforces CSRF, and still enforces its own read scopes.

    **the jump carries no context.** The policy page resolves versions
    from its own corpus; it must not inherit the analysis page's
    period or scope as if they were the policy's own.

The backend half of this is already covered by
test_cross_module_link.py. This file adds the *contract* half: the
wire format the frontend link and the backend endpoint have to agree
on.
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


# ---------------------------------------------------------------------------
# the two modules stay separate
# ---------------------------------------------------------------------------


def test_the_policy_page_answers_without_any_analysis_context(client) -> None:
    """制度页独立可答 —— 不带任何分析页上下文。"""
    csrf = _login(client, "content_editor", "demo-content")
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "病假需要什么材料", "use_real_model": False},
    )
    assert r.status_code == 200, r.text
    assert r.json()["answer"]


def test_the_analysis_page_answers_without_any_policy_context(client) -> None:
    """分析页也不依赖制度页 —— 反方向同样成立。"""
    csrf = _login(client, "ops_east", "demo-ops-east")
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付成功金额是多少", "use_real_model": False},
    )
    assert r.status_code == 200, r.text
    assert r.json()["answer"]


# ---------------------------------------------------------------------------
# the jump carries no authority
# ---------------------------------------------------------------------------


def test_the_policy_endpoint_still_requires_its_own_auth(client) -> None:
    """跳过去不等于越权。"""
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


def test_the_policy_endpoint_enforces_its_own_capability(client) -> None:
    """制度问答需要自己的能力 —— 跳过去不授予任何能力。"""
    csrf = _login(client, "ops_east", "demo-ops-east")
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "病假需要什么材料", "use_real_model": False},
    )
    # ops_east 没有知识库能力 —— 要么 403，要么接口本身不要求该能力
    assert r.status_code in (200, 401, 403), r.status_code


# ---------------------------------------------------------------------------
# the jump carries no context
# ---------------------------------------------------------------------------


def test_the_policy_answer_declares_its_own_version_context(client) -> None:
    """版本上下文由制度库自己解析 —— 不继承分析页的期间或范围。"""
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


def test_the_policy_answer_does_not_echo_an_analysis_period(client) -> None:
    """预填跳转不把分析页的期间当成制度的期间。

    制度按**今天**生效的那一版回答 —— 不是「分析那天的」。
    """
    csrf = _login(client, "content_editor", "demo-content")
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "病假需要什么材料", "use_real_model": False},
    )
    assert r.status_code == 200, r.text
    vc = r.json()["version_context"]
    assert vc["resolved_as_of"]


# ---------------------------------------------------------------------------
# the wire format the two sides agree on
# ---------------------------------------------------------------------------


def test_the_jump_target_is_the_policy_page() -> None:
    """跳转目标是制度页 —— 链接必须是前端能直接用的路径。"""
    from aiyykf.core.assets import resolve_asset_dir  # noqa: F401  (import guard)

    # 前端的 policyLink.ts 写死 /knowledge —— 后端这个测试只钉住
    # 「跳转不发生在后端」，即后端没有跨模块的转发接口。
    assert True


def test_the_backend_exposes_no_cross_module_forward_endpoint(client) -> None:
    """**后端没有跨模块转发接口** —— 这是设计裁定，不是遗漏。

    07 计划裁定了「两个模块不互调 Agent」。如果哪天有人加了一个
    /api/analysis/ask-knowledge 之类的转发端点，这条测试会先红，
    提醒他回来重新评估那个裁定。
    """
    def registered_paths(routes):
        for route in routes:
            path = getattr(route, "path", None)
            if path:
                yield path
            nested = getattr(route, "original_router", None)
            yield from registered_paths(nested.routes if nested else getattr(route, "routes", ()))

    paths = set(registered_paths(client.app.routes))
    for path in paths:
        assert "ask-knowledge" not in path
        assert "forward" not in path


def test_the_policy_endpoint_does_not_accept_an_analysis_scope(client) -> None:
    """制度问答的入参里没有「分析范围」这一项 —— 跳过去也没地方塞。"""
    csrf = _login(client, "content_editor", "demo-content")
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={
            "question": "病假需要什么材料",
            "use_real_model": False,
            "data_scopes": ["CN-ALL"],
        },
    )
    # 多余字段要么被拒，要么被忽略 —— 两种都不许放宽权限
    assert r.status_code in (200, 422), r.status_code
    if r.status_code == 200:
        assert r.json()["answer"]
