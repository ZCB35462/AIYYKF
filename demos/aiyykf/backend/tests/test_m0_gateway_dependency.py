"""M0 P02 离线/真实网关同一入口测试。

Global Constraints（14 计划）：真实模型/stub/test-double 身份不可混写；
没有凭据的调用不能算真实问答；不在本轮调用付费模型。

本文件固定的行为（Review Focus #5）：
- 环境里有密钥但 offline=True → 仍然走 stub，联网函数直接抛错（截断调用），
  任何触网路径都会立刻炸而不是悄悄发请求；
- 无凭据 → stub，execution_kind 绝不标 "real"；
- 测试替身显式标 "test-double"，永远不计 real；
- 客户端不能传 execution_kind 覆盖服务端判定（契约拒绝该字段）；
- 显式 use_real_model=False 强制 offline：有密钥也只走 stub；
- 执行身份同时进 HTTP 响应与运行记录（审计），两处一致。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from aiyykf.agents.model_gateway import ModelGateway
from aiyykf.core.audit import AuditLog
from aiyykf.core.dependencies import get_model_gateway
from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app


def _fake_request(runtime_config=None):
    """get_model_gateway 只读 request.app.state.runtime_config —— 假请求即可。"""
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(runtime_config=runtime_config)))


def _break_network(monkeypatch) -> None:
    """把网关联网路径全部截断：谁联网谁立刻抛错（而不是悄悄出网）。"""

    def _boom(*args, **kwargs):
        raise AssertionError("联网被截断：offline/无凭据时不得触网")

    monkeypatch.setattr(ModelGateway, "_openai_reply", _boom)
    monkeypatch.setattr(ModelGateway, "_openai_reply_stream", _boom)


def _app(tmp_path: Path) -> tuple[TestClient, AuditLog]:
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes='CN-ALL' WHERE user_id='ops_east'")
    conn.commit()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    audit = AuditLog()  # 运行记录直接可断言（app.state.audit 只在 lifespan 里挂）
    app = create_app(settings, account_store=store, audit=audit)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    return TestClient(app), audit


def _login(client: TestClient) -> str:
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert login.status_code == 200
    return login.json()["csrf_token"]


# ---------------------------------------------------------------------------
# offline=True：有密钥也只走 stub，联网函数被截断
# ---------------------------------------------------------------------------


def test_env_key_with_offline_stays_stub_and_never_touches_network(monkeypatch) -> None:
    """环境里有密钥 + offline=True → 仍走 stub；联网函数被换成抛错替身，
    respond() 正常返回说明一次都没碰它们。"""
    monkeypatch.setenv("AIYYKF_MODEL_API_KEY", "sk-env-key")
    _break_network(monkeypatch)

    gw = ModelGateway(offline=True)
    assert gw.api_key  # 密钥确实在（不是靠"没密钥"蒙混过关）
    assert gw.is_stub is True
    assert gw.execution_kind == "stub"

    reply = gw.respond([{"role": "user", "content": "2月支付金额是多少？"}])
    assert reply.ok
    assert reply.model == "stub"
    assert reply.content and "stub-answer" in reply.content


def test_offline_gateway_network_functions_raise(monkeypatch) -> None:
    """离线网关的联网函数本身就是**截断**的：直接调用立即抛错。"""
    monkeypatch.setenv("AIYYKF_MODEL_API_KEY", "sk-env-key")
    # 兜底保护：就算实现忘了截断，也不能真出网（本轮禁止调用付费模型）
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不得出网")),
    )
    gw = ModelGateway(offline=True)
    with pytest.raises(RuntimeError):
        gw._openai_reply([], [])
    with pytest.raises(RuntimeError):
        gw._openai_reply_stream([], [])


# ---------------------------------------------------------------------------
# 无凭据 → stub；有凭据才有资格 real
# ---------------------------------------------------------------------------


def test_dependency_without_credentials_is_stub_not_real(monkeypatch) -> None:
    """统一入口在无凭据时返回 stub 网关 —— 没有凭据不得标 real。"""
    monkeypatch.delenv("AIYYKF_MODEL_API_KEY", raising=False)
    gw = get_model_gateway(_fake_request())
    assert gw.is_stub is True
    assert gw.execution_kind == "stub"
    assert gw.execution_kind != "real"


def test_dependency_with_credentials_may_be_real(monkeypatch) -> None:
    """有凭据（环境/管理配置）才允许 real —— 只验身份，不发起调用。"""
    monkeypatch.setenv("AIYYKF_MODEL_API_KEY", "sk-env-key")
    gw = get_model_gateway(_fake_request())
    assert gw.is_stub is False
    assert gw.execution_kind == "real"
    # 强制离线后立刻回到 stub
    gw.force_offline()
    assert gw.is_stub is True
    assert gw.execution_kind == "stub"


# ---------------------------------------------------------------------------
# 测试替身：test-double，不计 real
# ---------------------------------------------------------------------------


def test_test_double_never_counts_as_real(monkeypatch) -> None:
    """测试替身显式标 test-double —— 即使带着密钥也不是 real，且不触网。"""
    monkeypatch.setenv("AIYYKF_MODEL_API_KEY", "sk-env-key")
    _break_network(monkeypatch)

    gw = ModelGateway(test_double=True)
    assert gw.execution_kind == "test-double"
    assert gw.execution_kind != "real"
    assert gw.is_stub is True  # 替身不走真实通道
    reply = gw.respond([{"role": "user", "content": "hi"}])
    assert reply.ok and reply.model == "stub"

    # 离线 + 替身叠加时仍是 test-double（身份不混写）
    both = ModelGateway(offline=True, test_double=True)
    assert both.execution_kind == "test-double"


# ---------------------------------------------------------------------------
# 客户端不能传 execution_kind；HTTP 响应与运行记录都要如实记录
# ---------------------------------------------------------------------------


def test_client_cannot_override_execution_kind(tmp_path: Path) -> None:
    """execution_kind 是服务端判定：客户端连传都不能传（契约拒绝该字段）。"""
    client, _audit = _app(tmp_path)
    csrf = _login(client)
    for url, payload in (
        (
            "/api/analysis/ask",
            {"question": "2月支付金额是多少？", "execution_kind": "real", "use_real_model": True},
        ),
        (
            "/api/knowledge/ask",
            {"question": "年假怎么休？", "execution_kind": "real"},
        ),
    ):
        r = client.post(url, headers={"X-CSRF-Token": csrf}, json=payload)
        assert r.status_code == 422, (url, r.status_code, r.text[:200])


def test_analysis_ask_records_execution_kind(tmp_path: Path, monkeypatch) -> None:
    """use_real_model=False 强制 offline：即使环境有密钥，响应与运行记录都记 stub。"""
    monkeypatch.setenv("AIYYKF_MODEL_API_KEY", "sk-env-key")
    _break_network(monkeypatch)

    client, audit = _app(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？", "use_real_model": False},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # HTTP 响应：执行类型
    assert body["execution_kind"] == "stub"
    assert body["used_stub_model"] is True
    # 运行记录（审计）：同一执行类型
    runs = [e for e in audit.entries() if e["action"] == "analysis.ask"]
    assert runs, "应有 analysis.ask 运行记录"
    assert runs[-1]["safe_details"]["execution_kind"] == "stub"


def test_knowledge_ask_records_execution_kind(tmp_path: Path, monkeypatch) -> None:
    """知识问答同一入口同一规则：离线强制后响应与运行记录都是 stub。"""
    monkeypatch.setenv("AIYYKF_MODEL_API_KEY", "sk-env-key")
    _break_network(monkeypatch)

    client, audit = _app(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "年假怎么休？", "use_real_model": False},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["execution_kind"] == "stub"
    runs = [e for e in audit.entries() if e["action"] == "knowledge.ask"]
    assert runs, "应有 knowledge.ask 运行记录"
    assert runs[-1]["safe_details"]["execution_kind"] == "stub"
