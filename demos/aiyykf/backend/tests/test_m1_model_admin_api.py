"""M1-V01：后台语义模型资产列表/详情/授权预览（真实数据，无静态示例）。

口径（计划 21 Task V01 / Global Constraints）：
- 普通业务用户只看业务模型名、口径、运行状态与来源摘要；
  仅技术权限（view_technical_meta）可见 DM 映射/预览；绝不暴露凭据；
- 只读预览上限 20 行、按数据范围强制过滤；无权地区不泄漏行；
- 水位未核验 = unknown，不伪造新鲜度。
"""

from __future__ import annotations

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


def _business(client: TestClient) -> str:
    return _login(client, "ops_east", "demo-ops-east")


def test_model_list_shows_real_status_and_unknown_watermark(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _admin(client)
    r = client.get("/api/admin/config/semantic-models", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    models = r.json()["models"]
    assert models, "必须返回真实语义模型（不是静态示例）"
    cash = next(m for m in models if m["model_id"] == "semantic-cash-v1")
    assert cash["status"] in ("published", "candidate", "failed")
    assert cash["metrics"] == ["M01", "M02", "M03", "M04", "M06"]
    assert set(cash["dimensions"]) == {
        "date", "region", "channel", "branch", "store", "sku"
    }
    # 水位未核验 = unknown（不伪造新鲜度）
    assert cash["watermark"] == "unknown"
    assert "(示例)" not in str(r.json()), "真实数据不许混静态示例标记"


def test_model_detail_returns_four_groups_with_real_fields(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _admin(client)
    r = client.get(
        "/api/admin/config/semantic-models/semantic-cash-v1",
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    groups = body["groups"]
    assert set(groups) == {"基础字段", "指标维度", "质量来源", "验证发布"}
    basic = groups["基础字段"]
    assert basic["model_id"] == "semantic-cash-v1"
    assert basic["business_name"], "业务模型名必须真实"
    assert basic["version"] and basic["owner"]
    md = groups["指标维度"]
    assert "M03" in md["metrics"] and "channel" in md["dimensions"]
    quality = groups["质量来源"]
    assert quality["watermark"] == "unknown"
    release = groups["验证发布"]
    assert release["status"] in ("published", "candidate", "failed")


def test_technical_preview_is_capped_at_20_rows(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _admin(client)
    r = client.get(
        "/api/admin/config/semantic-models/semantic-cash-v1",
        headers={"X-CSRF-Token": csrf},
    )
    preview = r.json()["preview"]
    assert preview["available"] is True
    assert len(preview["rows"]) <= 20, "只读预览上限 20 行"
    assert preview["truncated"] is not None
    assert preview["source_view"] in ("dm_cash", "dm_inventory")


def test_normal_business_user_sees_no_dm_mapping_sql_or_credentials(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    csrf = _business(client)
    r = client.get(
        "/api/admin/config/semantic-models/semantic-cash-v1",
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    blob = str(body)
    assert "dm_cash" not in blob and "dm_inventory" not in blob, (
        "普通业务用户不许看到 DM 底层映射"
    )
    assert "SELECT" not in blob.upper() and "sql" not in body["groups"]["质量来源"]
    assert "api_key" not in blob and "password" not in blob
    assert body["preview"]["available"] is False, "预览是技术权限能力"
    # 业务可见内容仍在：模型名/口径/状态/来源摘要
    assert body["groups"]["基础字段"]["business_name"]
    assert body["groups"]["质量来源"]["source_summary"]


def test_preview_without_data_scope_leaks_no_rows(tmp_path: Path) -> None:
    """无权地区（CN-WEST 账号对 CN-ALL 数据）：预览行被范围过滤，不泄漏。"""
    client = _client(tmp_path)
    csrf = _login(client, "ops_west", "demo-ops-west")
    r = client.get(
        "/api/admin/config/semantic-models/semantic-cash-v1",
        headers={"X-CSRF-Token": csrf},
    )
    preview = r.json()["preview"]
    if preview["available"]:
        assert len(preview["rows"]) <= 20
        for row in preview["rows"]:
            assert row.get("region_code") in (None, "CN-WEST"), (
                "越权地区行不许出现在预览里"
            )
    else:
        assert "reason" in preview


def test_detail_requires_auth_and_unknown_model_is_404(tmp_path: Path) -> None:
    client = _client(tmp_path)
    r = client.get("/api/admin/config/semantic-models")
    assert r.status_code in (401, 403)
    csrf = _admin(client)
    r2 = client.get(
        "/api/admin/config/semantic-models/no-such-model", headers={"X-CSRF-Token": csrf}
    )
    assert r2.status_code == 404
    assert "dm_" not in str(r2.json()).lower(), "404 不泄漏来源存在性"
