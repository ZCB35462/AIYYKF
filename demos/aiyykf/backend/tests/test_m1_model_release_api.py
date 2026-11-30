"""M1-V02：候选→验证→发布→回滚闭环（保存≠生效；失败不替换现行版）。

口径（计划 21 Task V02 / Review Focus #1、#2）：
- 多人并发编辑：expected_revision 冲突 → HTTP 409，不覆盖对方；
- 未通过验证的候选不能发布；口径/视图定义漂移必须阻断并给原因；
- 发布后活动 hash 真实变化（新会话读到新 hash）；回滚可查且重检依赖；
- 无 publish_config 的业务账号不能发布。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app


def _client(tmp_path: Path) -> TestClient:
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


def _login(client: TestClient, user: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _admin(client: TestClient) -> str:
    return _login(client, "permission_admin", "demo-admin")


def _patch(client: TestClient, csrf: str, body: dict):
    return client.patch(
        "/api/admin/config/semantic-models/semantic-cash-v1/candidate",
        headers={"X-CSRF-Token": csrf},
        json=body,
    )


def _validate(client: TestClient, csrf: str, candidate_hash: str):
    return client.post(
        "/api/admin/config/semantic-models/semantic-cash-v1/validate",
        headers={"X-CSRF-Token": csrf},
        json={"candidate_hash": candidate_hash},
    )


def _publish(client: TestClient, csrf: str, candidate_hash: str, rev: int):
    return client.post(
        "/api/admin/config/semantic-model/publish",
        headers={"X-CSRF-Token": csrf},
        json={"candidate_hash": candidate_hash, "expected_base_revision": rev},
    )


def test_two_maintainers_saving_concurrently_conflict_with_409(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    csrf = _admin(client)
    first = _patch(client, csrf, {"expected_revision": 1, "changes": {"subject": "现金域 A"}})
    assert first.status_code == 200, first.text
    # 第二个人仍拿着旧修订号保存 —— 不许覆盖
    second = _patch(client, csrf, {"expected_revision": 1, "changes": {"subject": "现金域 B"}})
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] in ("REVISION_MISMATCH", "CONFLICT")
    # 拿到新修订号后才可保存
    ok = _patch(client, csrf, {"expected_revision": 2, "changes": {"subject": "现金域 B"}})
    assert ok.status_code == 200, ok.text


def test_publish_without_validation_is_refused(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _admin(client)
    saved = _patch(client, csrf, {"expected_revision": 1, "changes": {"subject": "未验证候选"}})
    candidate_hash = saved.json()["candidate_hash"]
    r = _publish(client, csrf, candidate_hash, 0)
    assert r.status_code in (409, 422), r.text
    assert r.json()["error"]["code"] in ("JOB_NOT_SUCCEEDED", "NOT_VALIDATED")
    # 失败发布不替换现行版：活动 hash 不变
    view = client.get(
        "/api/admin/config/semantic-models", headers={"X-CSRF-Token": csrf}
    ).json()
    active = [m for m in view["models"] if m["status"] == "published"]
    assert all(m.get("active_hash") != candidate_hash for m in active)


def test_view_definition_drift_blocks_validation_with_reason(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _admin(client)
    saved = _patch(client, csrf, {"expected_revision": 1, "changes": {"subject": "漂移候选"}})
    candidate_hash = saved.json()["candidate_hash"]

    # 真实漂移：改写业务库里已发布 DM 行级视图的定义（金额口径被悄悄翻倍）
    db = client.app.state.business_db_path
    conn = sqlite3.connect(str(db))
    conn.execute("DROP VIEW IF EXISTS dm_cash")
    conn.execute(
        "CREATE VIEW dm_cash AS SELECT event_id, event_type,"
        " amount_cent * 2 AS amount_cent, source_ref,"
        " substr(occurred_at, 1, 10) AS business_date, occurred_at, region_code,"
        " channel, branch_code, store_code, sku_code,"
        " substr(occurred_at, 1, 7) AS attributed_period,"
        " substr(occurred_at, 1, 10) AS attributed_date FROM cash_events"
    )
    conn.commit()
    conn.close()

    r = _validate(client, csrf, candidate_hash)
    assert r.status_code in (200, 409), r.text
    verdict = r.json()
    assert verdict["ok"] is False, "视图定义漂移必须阻断"
    assert verdict["blocking_reasons"], "阻断原因必须显式"
    assert "M02" in verdict.get("affected_metrics", ["M02"])


def test_caliber_drift_blocks_validation(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _admin(client)
    # 造一个口径版本不在目录版本链上的候选（口径漂移）
    from dataclasses import replace

    from aiyykf.analysis.semantic_registry import load_semantic_model

    model = load_semantic_model()
    bindings = dict(model.metric_bindings)
    bad = replace(bindings["M02"], caliber_version="9.9.9")
    bindings["M02"] = bad
    drifted = replace(model, revision=2, metric_bindings=bindings)
    candidate_hash = client.app.state.release_service.register_model_candidate(
        drifted, saved_by="admin"
    )
    r = _validate(client, csrf, candidate_hash)
    verdict = r.json()
    assert verdict["ok"] is False
    assert any("口径" in b for b in verdict["blocking_reasons"]), verdict


def test_publish_changes_the_active_hash_and_rollback_restores(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    csrf = _admin(client)
    before = client.get(
        "/api/admin/config/semantic-models", headers={"X-CSRF-Token": csrf}
    ).json()
    before_hash = next(
        m["active_hash"] for m in before["models"] if m["model_id"] == "semantic-cash-v1"
    )

    saved = _patch(client, csrf, {"expected_revision": 1, "changes": {"subject": "现金域 v2"}})
    candidate_hash = saved.json()["candidate_hash"]
    assert candidate_hash != before_hash, "改动必须产生新指纹"

    v = _validate(client, csrf, candidate_hash)
    assert v.json()["ok"] is True, v.text
    p = _publish(client, csrf, candidate_hash, 0)
    assert p.status_code == 200, p.text

    after = client.get(
        "/api/admin/config/semantic-models", headers={"X-CSRF-Token": csrf}
    ).json()
    cash = next(m for m in after["models"] if m["model_id"] == "semantic-cash-v1")
    assert cash["status"] == "published"
    assert cash["active_hash"] == candidate_hash, "发布后活动 hash 必须真实变化"

    # 再发一版（回滚要有前驱）：v3 发布后回滚应回到 v2
    saved3 = _patch(client, csrf, {"expected_revision": 2, "changes": {"subject": "现金域 v3"}})
    hash3 = saved3.json()["candidate_hash"]
    assert _validate(client, csrf, hash3).json()["ok"] is True
    assert _publish(client, csrf, hash3, 1).status_code == 200

    # 回滚：恢复上一版并重检依赖
    rb = client.post(
        "/api/admin/config/semantic-model/rollback",
        headers={"X-CSRF-Token": csrf},
        json={"expected_base_revision": 2},
    )
    assert rb.status_code == 200, rb.text
    body = rb.json()
    assert "recheck" in body, "回滚必须重检源/权限/依赖"
    rolled = client.get(
        "/api/admin/config/semantic-models", headers={"X-CSRF-Token": csrf}
    ).json()
    cash2 = next(m for m in rolled["models"] if m["model_id"] == "semantic-cash-v1")
    assert cash2["active_hash"] == candidate_hash, "回滚后活动 hash 回到上一发布版"


def test_publish_requires_publish_config(tmp_path: Path) -> None:
    from aiyykf.analysis.semantic_registry import load_semantic_model

    client = _client(tmp_path)
    admin_csrf = _admin(client)
    saved = _patch(client, admin_csrf, {"expected_revision": 1, "changes": {"subject": "待发布"}})
    candidate_hash = saved.json()["candidate_hash"]
    assert _validate(client, admin_csrf, candidate_hash).json()["ok"] is True

    # 无 publish_config 的业务账号不能发布（也不能改候选）
    csrf = _login(client, "ops_east", "demo-ops-east")
    r = _publish(client, csrf, candidate_hash, 0)
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] in ("ACCESS_DENIED", "UNAUTHORIZED")
    denied = _patch(client, csrf, {"expected_revision": 1, "changes": {"subject": "业务改"}})
    assert denied.status_code == 403, denied.text
