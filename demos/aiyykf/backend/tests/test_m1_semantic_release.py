"""M1 S04 发布包绑定与全部消费入口复用测试。

Global Constraints（20 计划）：配置候选与已发布版分离，保存未发布不影响新请求；
发布失败不替换当前；只有已发布 DM 是查询来源；技术 SQL 不进业务响应。
Review Focus #5：发布后视图结构/定义变更而旧计划缓存照用 —— 计划绑定依赖指纹并失效。

本文件固定的行为：
- 候选未发布不生效（active_model 不变、按候选构建的计划拒跑）；
- 发布后新会话的运行指纹变化（model/…/permission 七类指纹）；
- 发布失败/回滚维持旧版；
- 下线视图（依赖指纹变更）与权限修订即时阻断；
- 旧 run 不能在新授权下恢复；
- MCP 与 HTTP 都拿不到物理表名（ads_/dwd_）与技术 SQL。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aiyykf.analysis.query_plan import build_plan
from aiyykf.analysis.semantic_registry import load_semantic_model
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import AccountStore, Identity
from aiyykf.core.releases import ReleaseBlocked, ReleaseService
from aiyykf.core.settings import Budget, Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app

PERIOD = {"start": "2026-02-01", "end": "2026-03-01"}

MODEL_B_YAML = """
version: v1
id: semantic-cash-v2
revision: 2
subject: 现金域扩展（加 M04）
view_refs: [dm_payment_daily, dm_refund_daily]
dimensions:
  date: {column: business_date, type: date}
  region: {column: region_code, type: string}
  channel: {column: channel, type: string}
terms:
  支付成功金额: M01
  成功退款金额: M02
  期间净收款: M03
  支付订单数: M04
metric_bindings:
  - metric_id: M01
    source_view: dm_payment_daily
    source_column: metric_value
    operator: sum
    supported_dimensions: [date, region, channel]
  - metric_id: M02
    source_view: dm_refund_daily
    source_column: metric_value
    operator: sum
    supported_dimensions: [date, region, channel]
  - metric_id: M03
    operator: derived_subtract
    bases: [M01, M02]
    supported_dimensions: [date, region, channel]
  - metric_id: M04
    source_view: dm_payment_daily
    source_column: metric_value
    operator: sum
    supported_dimensions: [date, region, channel]
"""


def _identity(
    *,
    user_id: str = "ops_east",
    scopes: tuple[str, ...] = ("CN-ALL",),
    caps: frozenset[str] | None = None,
    grant_revision: int = 1,
) -> Identity:
    return Identity(
        user_id=user_id,
        capabilities=caps if caps is not None else frozenset({"run_analysis"}),
        data_scopes=frozenset(scopes),
        grant_revision=grant_revision,
    )


def _ctx(identity: Identity | None = None) -> RequestContext:
    return RequestContext(
        identity=identity or _identity(),
        release_id="rel-1",
        trace_id="t-s04",
        budget=Budget(),
    )


PUBLISH_IDENTITY = _identity(
    user_id="permission_admin", caps=frozenset({"publish_config"})
)


def _model_b(tmp_path: Path):
    path = tmp_path / "semantic-model-b.yaml"
    path.write_text(MODEL_B_YAML, encoding="utf-8")
    return load_semantic_model(path)


@pytest.fixture
def service() -> ReleaseService:
    return ReleaseService()


@pytest.fixture
def toy_db(tmp_path: Path) -> Path:
    return build_fixture("toy-lifecycle-v1", tmp_path).database_path


def _publish(service: ReleaseService, model, revision: int, seed_validation):
    """登记候选 + 真实评测证据 + 真实 validate() 门禁 + 发布
    （复用 ReleaseService 的候选→验证→发布链，不 stub 任何一环）。"""
    candidate_hash = service.register_model_candidate(model, saved_by="test")
    seed_validation(service._eval, candidate_hash, "suite-s04")
    verdict = service._eval.validate(candidate_hash, "suite-s04")
    assert verdict.gate_result == "pass", verdict.safe_error
    return service.publish_model(candidate_hash, revision, PUBLISH_IDENTITY)


def _app(tmp_path: Path) -> TestClient:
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
    return TestClient(app)


def _login(client: TestClient) -> str:
    r = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert r.status_code == 200
    return r.json()["csrf_token"]


# ---------------------------------------------------------------------------
# 候选未发布不生效 / 发布后指纹变化 / 失败·回滚维持旧版
# ---------------------------------------------------------------------------


def test_unpublished_candidate_does_not_take_effect(service, tmp_path, seed_validation, toy_db) -> None:
    model_a = load_semantic_model()
    model_b = _model_b(tmp_path)
    _publish(service, model_a, 0, seed_validation)

    # 候选 B 已登记但未发布 —— 活动模型仍是 A，新请求不受影响
    service.register_model_candidate(model_b, saved_by="test")
    assert service.active_model() is model_a

    identity = _identity()
    plan_b = build_plan(
        model_b,
        metric_ids=["M04"],
        period=PERIOD,
        ctx=_ctx(identity),
        release=service.active_release(),
    )
    with pytest.raises(ReleaseBlocked) as exc:
        service.run(plan_b, service.active_release(), identity, database_path=toy_db)
    assert exc.value.code == "PLAN_NOT_PUBLISHED"
    assert service.active_model() is model_a  # 候选仍未生效


def test_publish_changes_fingerprints_for_new_sessions(service, tmp_path, seed_validation, toy_db) -> None:
    model_a = load_semantic_model()
    model_b = _model_b(tmp_path)
    rel_a = _publish(service, model_a, 0, seed_validation)
    identity = _identity()

    plan_a = build_plan(
        model_a, metric_ids=["M01"], period=PERIOD, ctx=_ctx(identity), release=rel_a
    )
    res_a = service.run(plan_a, rel_a, identity, database_path=toy_db)
    fp_a = service.run_fingerprints(res_a.run_id)
    assert set(fp_a) == {
        "model", "catalog", "caliber", "dm_definition", "quality", "dataset", "permission",
    }

    rel_b = _publish(service, model_b, 1, seed_validation)
    plan_b = build_plan(
        model_b, metric_ids=["M04"], period=PERIOD, ctx=_ctx(identity), release=rel_b
    )
    res_b = service.run(plan_b, rel_b, identity, database_path=toy_db)
    fp_b = service.run_fingerprints(res_b.run_id)
    # 发布后新会话的实际指纹变化
    assert fp_a["model"] != fp_b["model"]
    assert fp_a["permission"] == fp_b["permission"]  # 同一授权
    assert res_a.query_hash != res_b.query_hash


def test_failed_publish_keeps_old_and_rollback_restores(service, tmp_path, seed_validation) -> None:
    model_a = load_semantic_model()
    model_b = _model_b(tmp_path)
    rel_a = _publish(service, model_a, 0, seed_validation)
    candidate_b = service.register_model_candidate(model_b, saved_by="test")
    seed_validation(service._eval, candidate_b, "suite-s04")
    assert service._eval.validate(candidate_b, "suite-s04").gate_result == "pass"

    # 发布失败（revision 不匹配）→ 当前活动版本维持不变
    with pytest.raises(ReleaseBlocked) as exc:
        service.publish_model(candidate_b, 99, PUBLISH_IDENTITY)
    assert exc.value.code == "REVISION_MISMATCH"
    assert service.active_model() is model_a

    rel_b = service.publish_model(candidate_b, 1, PUBLISH_IDENTITY)
    assert service.active_model() is model_b

    # 回滚 → 旧版恢复生效
    service.rollback(rel_b.release_id, 2, PUBLISH_IDENTITY)
    assert service.active_model() is model_a
    assert service.active_release().state == "active"


# ---------------------------------------------------------------------------
# 下线视图与权限修订即时阻断 / 旧 run 不能在新授权下恢复
# ---------------------------------------------------------------------------


def test_retired_view_blocks_stale_plan_immediately(
    service, seed_validation, toy_db, monkeypatch
) -> None:
    model_a = load_semantic_model()
    rel = _publish(service, model_a, 0, seed_validation)
    identity = _identity()
    plan = build_plan(
        model_a, metric_ids=["M01"], period=PERIOD, ctx=_ctx(identity), release=rel
    )
    service.run(plan, rel, identity, database_path=toy_db)  # 先正常跑一次

    # 视图下线/定义变更 → 依赖指纹变化，旧计划缓存立即失效
    monkeypatch.setattr(
        "aiyykf.data.dm_views.published_view_fingerprints",
        lambda: {"dm_payment_daily": "retired"},
    )
    with pytest.raises(ReleaseBlocked) as exc:
        service.run(plan, rel, identity, database_path=toy_db)
    assert exc.value.code == "PLAN_STALE"


def test_permission_revision_blocks_and_old_run_not_restorable(
    service, seed_validation, toy_db
) -> None:
    model_a = load_semantic_model()
    rel = _publish(service, model_a, 0, seed_validation)
    identity_a = _identity(grant_revision=1)
    plan = build_plan(
        model_a, metric_ids=["M03"], period=PERIOD, ctx=_ctx(identity_a), release=rel
    )
    res = service.run(plan, rel, identity_a, database_path=toy_db)

    # 权限修订（grant_revision 变 + 范围收窄）
    identity_b = _identity(scopes=("CN-EAST",), grant_revision=2)
    # ① 旧计划在新授权下即时阻断
    with pytest.raises(ReleaseBlocked) as exc:
        service.run(plan, rel, identity_b, database_path=toy_db)
    assert exc.value.code == "PERMISSION_REVISED"
    # ② 旧 run 不能在新授权下恢复
    with pytest.raises(ReleaseBlocked) as exc2:
        service.restore_run(res.run_id, identity_b)
    assert exc2.value.code == "PERMISSION_REVISED"
    # 原授权仍可恢复自己的 run
    assert service.restore_run(res.run_id, identity_a).run_id == res.run_id


def test_cache_key_binds_authorization_and_dependencies(service, seed_validation, toy_db) -> None:
    model_a = load_semantic_model()
    rel = _publish(service, model_a, 0, seed_validation)
    identity_a = _identity(grant_revision=1)
    plan = build_plan(
        model_a, metric_ids=["M01"], period=PERIOD, ctx=_ctx(identity_a), release=rel
    )
    first = service.run(plan, rel, identity_a, database_path=toy_db)
    again = service.run(plan, rel, identity_a, database_path=toy_db)
    assert again.run_id == first.run_id  # 同授权同依赖 → 缓存复用

    # 授权修订（同范围不同 grant_revision）→ 缓存 key 不同，不复用旧结果
    identity_revoked = _identity(grant_revision=2)
    fresh = service.run(plan, rel, identity_revoked, database_path=toy_db)
    assert fresh.run_id != first.run_id
    with pytest.raises(ReleaseBlocked):
        service.restore_run(first.run_id, identity_revoked)


# ---------------------------------------------------------------------------
# HTTP / MCP 共用同一执行服务；物理表名与技术 SQL 都不出业务响应
# ---------------------------------------------------------------------------


def test_http_and_mcp_reveal_no_physical_tables(tmp_path, seed_validation) -> None:
    client = _app(tmp_path)
    service = client.app.state.release_service
    _publish(service, load_semantic_model(), 0, seed_validation)
    csrf = _login(client)

    payload = {
        "metric_ids": ["M03"],
        "period": PERIOD,
        "dimensions": ["channel"],
    }
    r = client.post(
        "/api/analysis/semantic-plan", headers={"X-CSRF-Token": csrf}, json=payload
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["run_id"] and body["totals"] is not None
    assert set(body["fingerprints"]) >= {"model", "permission", "dm_definition"}
    text = r.text
    for forbidden in ("ads_", "dwd_", "SELECT", "compiled_sql"):
        assert forbidden not in text, forbidden

    # MCP 与 HTTP 共用同一执行服务：同一计划+同一授权 → 同一 run（缓存命中），
    # 同样查不到物理表名与技术 SQL
    mcp = client.post(
        "/mcp",
        headers={"X-CSRF-Token": csrf},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "query_metrics",
                "arguments": {
                    "metric_ids": ["M03"],
                    "period": PERIOD,
                    "group_by": ["channel"],
                },
            },
        },
    )
    assert mcp.status_code == 200, mcp.text
    mtext = mcp.text
    for forbidden in ("ads_", "dwd_", "SELECT", "compiled_sql"):
        assert forbidden not in mtext, forbidden
    result = mcp.json()["result"]
    assert not result.get("isError"), result
    mcp_payload = json.loads(result["content"][0]["text"])
    assert mcp_payload["sql"] is None  # 技术 SQL 不进业务响应
    # 同一执行服务：同计划同授权 → 同一 run，指纹一致
    assert mcp_payload["run_id"] == body["run_id"]
    assert mcp_payload["fingerprints"] == body["fingerprints"]


def test_semantic_model_entry_and_ask_gate_wiring(tmp_path, seed_validation, monkeypatch) -> None:
    client = _app(tmp_path)
    service = client.app.state.release_service
    csrf = _login(client)

    # /ask 的 graph 语义门：未发布模型 → 传 None（旧路径兼容）
    captured: list = []

    def spy(*args, **kwargs):
        captured.append(kwargs.get("semantic_model"))
        return {"status": "needs_clarification", "content": "", "observations": []}

    monkeypatch.setattr("aiyykf.analysis.graph.run_analysis", spy)
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    assert r.status_code == 200, r.text
    assert captured and captured[-1] is None

    # 发布后 → 传活动语义模型（受控入口同源）
    _publish(service, load_semantic_model(), 0, seed_validation)
    model = service.active_model()
    assert model is not None
    r2 = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    assert r2.status_code == 200, r2.text
    assert captured[-1] is model

    entry = client.get("/api/analysis/semantic-model", headers={"X-CSRF-Token": csrf})
    assert entry.status_code == 200, entry.text
    data = entry.json()
    assert data["id"] == model.id and data["revision"] == model.revision
    assert set(data["metrics"]) == {"M01", "M02", "M03"}
    assert data["terms"]["支付成功金额"] == "M01"
    for forbidden in ("ads_", "dwd_", "SELECT"):
        assert forbidden not in entry.text, forbidden


def test_publish_endpoint_requires_publish_capability(tmp_path, seed_validation) -> None:
    client = _app(tmp_path)
    service = client.app.state.release_service
    candidate = service.register_model_candidate(load_semantic_model(), saved_by="test")
    seed_validation(service._eval, candidate, "suite-s04")
    service._eval.validate(candidate, "suite-s04")
    csrf = _login(client)  # ops_east：无 publish_config
    r = client.post(
        "/api/admin/config/semantic-model/publish",
        headers={"X-CSRF-Token": csrf},
        json={"candidate_hash": candidate, "expected_base_revision": 0},
    )
    assert r.status_code == 403
    assert service.active_model() is None  # 未授权发布不生效
