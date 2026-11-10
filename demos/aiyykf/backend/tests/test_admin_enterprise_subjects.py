"""P6-A 后台企业主题/指标只读 API 测试。

回执约束：管理员鉴权链（401/403）；16 主题齐全；96 指标字段完整；
非权威表 authoritative=false；sample 脱敏（无姓名/电话/邮箱列与值）、金额标注单位；
未知 subject 404。数据直读 SUBJECTS/NON_AUTHORITATIVE_TABLES。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.main import create_app


def _fixture_db(tmp_path: Path) -> Path:
    """最小企业库：ent_payment_received 含敏感列/敏感值；ent_customer 无白名单走正则剔列。"""
    db = tmp_path / "ent.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute(
        'CREATE TABLE "ent_payment_received" ('
        '"回款编号" TEXT, "合同编号" TEXT, "客户编号" TEXT, "金额" INTEGER,'
        ' "应收日期" TEXT, "实收日期" TEXT, "状态" TEXT, "逾期天数" INTEGER,'
        ' "姓名" TEXT, "手机" TEXT, "邮箱" TEXT, "审批人" TEXT, "备注" TEXT)'
    )
    conn.execute(
        'INSERT INTO "ent_payment_received" VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (
            "r1", "c-13812345678", "u1", 10000,
            "2026-01-05", "2026-02-03", "已收", 0,
            "张三", "13800001111", "a@b.com", "李四", "备注含 13900002222",
        ),
    )
    conn.execute(
        'CREATE TABLE "ent_customer" ('
        '"客户编号" TEXT, "客户名称" TEXT, "联系电话" TEXT, "邮箱" TEXT, "年贡献额" INTEGER)'
    )
    conn.execute(
        'INSERT INTO "ent_customer" VALUES (?,?,?,?,?)',
        ("u1", "云栖零售", "13700003333", "c@d.com", 900000),
    )
    conn.commit()
    conn.close()
    return db


def _client(tmp_path: Path, monkeypatch) -> tuple[TestClient, str]:
    db = _fixture_db(tmp_path)
    monkeypatch.setattr(
        "aiyykf.api.admin_enterprise._resolve_source_db",
        lambda _db, _csv: str(db),
    )
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    client = TestClient(app)
    return client, ""


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _headers(csrf: str) -> dict:
    return {"X-CSRF-Token": csrf}


def test_requires_login_401(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    r = client.get("/api/admin/enterprise/subjects")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


def test_requires_admin_403(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    csrf = _login(client, "ops_east", "demo-ops-east")
    r = client.get("/api/admin/enterprise/subjects", headers=_headers(csrf))
    assert r.status_code == 403
    assert r.json()["error"]["code"] in ("ACCESS_DENIED", "FORBIDDEN", "PERMISSION_DENIED", "CAPABILITY_DENIED")


def test_lists_all_16_subjects_with_fields(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    csrf = _login(client, "permission_admin", "demo-admin")
    r = client.get("/api/admin/enterprise/subjects", headers=_headers(csrf))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] == 16
    assert len(body["subjects"]) == 16
    for s in body["subjects"]:
        for key in (
            "subject", "name", "grain", "rows",
            "metrics", "dimensions", "publishable", "limitations",
        ):
            assert key in s, (s.get("subject"), key)
        assert isinstance(s["metrics"], list) and s["metrics"]
        assert s["publishable"] in ("authoritative", "reference_only")


def test_96_metrics_have_complete_fields(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    csrf = _login(client, "permission_admin", "demo-admin")
    body = client.get(
        "/api/admin/enterprise/subjects", headers=_headers(csrf)
    ).json()
    metrics = [m for s in body["subjects"] for m in s["metrics"]]
    assert len(metrics) == 96
    for m in metrics:
        for key in (
            "id", "label", "unit", "time_field",
            "agg", "derived", "source_table", "authoritative",
        ):
            assert key in m, (m.get("id"), key)
        assert m["label"], m["id"]


def test_non_authoritative_tables_flagged(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    csrf = _login(client, "permission_admin", "demo-admin")
    body = client.get(
        "/api/admin/enterprise/subjects", headers=_headers(csrf)
    ).json()
    by_id = {s["subject"]: s for s in body["subjects"]}
    sales = by_id["sales_received"]
    assert all(m["authoritative"] is False for m in sales["metrics"])  # ent_payment_received 非权威
    assert sales["publishable"] == "reference_only"
    assert any("非权威" in x for x in sales["limitations"])
    quality = by_id["quality"]
    assert all(m["authoritative"] is True for m in quality["metrics"])  # ent_defect 权威
    assert quality["publishable"] == "authoritative"


def test_sample_masks_sensitive_columns_and_units_amounts(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    csrf = _login(client, "permission_admin", "demo-admin")
    r = client.get(
        "/api/admin/enterprise/subjects/sales_received/sample",
        headers=_headers(csrf),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    cols = set(body["columns"])
    for sensitive in ("姓名", "手机", "邮箱", "审批人", "备注"):
        assert sensitive not in cols, sensitive
    assert "13800001111" not in r.text  # 敏感列值随列剔除
    assert "13900002222" not in r.text
    assert "a@b.com" not in r.text and "李四" not in r.text
    assert "13812345678" not in r.text  # 白名单列里的手机号也被值掩码
    assert body["rows"][0]["金额"] == 10000  # 整数分保持
    assert body["units"].get("金额") == "cent"
    assert any("整数分" in x for x in body["unit_notes"])

    # 无白名单表走正则剔列（联系电话/邮箱）
    r2 = client.get(
        "/api/admin/enterprise/subjects/customer/sample", headers=_headers(csrf)
    )
    cols2 = set(r2.json()["columns"])
    assert "联系电话" not in cols2 and "邮箱" not in cols2
    assert "13700003333" not in r2.text


def test_unknown_subject_404(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    csrf = _login(client, "permission_admin", "demo-admin")
    r = client.get(
        "/api/admin/enterprise/subjects/no_such_subject/sample",
        headers=_headers(csrf),
    )
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "UNKNOWN_SUBJECT"
