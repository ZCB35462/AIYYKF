"""Value: protects=period coverage boundaries; fails_when=complete, partial, current, or future periods are conflated; why_new=existing tests cover wholly outside and internal-empty periods only; seam=none; no_claim=calendar completeness still needs source watermarks and enterprise acceptance"""

from datetime import date
import sqlite3

import pytest

from aiyykf.analysis.request_refusal import data_request_refusal
from aiyykf.core.identity import Identity
from test_refactor_b_ask_resume import app_client, login


def _ddl():
    from aiyykf.data.dm_views import table_schema_sql

    return table_schema_sql()


def _catalog():
    from aiyykf.analysis.catalog import load_catalog
    from aiyykf.core.assets import catalog_path

    return load_catalog(catalog_path())


def _database(tmp_path, dates):
    db = tmp_path / "period-coverage.sqlite"
    with sqlite3.connect(db) as conn:
        conn.executescript(_ddl())
        for index, value in enumerate(dates):
            conn.execute(
                "INSERT INTO cash_events(event_id,event_type,amount_cent,occurred_at,source_ref,region_code,channel,branch_code,store_code,sku_code) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (str(index), "payment", 100, value, "order-" + str(index), "CN-EAST", "online", "B", "S", "A"),
            )
        from aiyykf.data.dm_views import create_dm_views

        create_dm_views(conn)
    return db


def _identity():
    return Identity(
        user_id="ops_east",
        capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset({"CN-EAST"}),
        doc_scopes=frozenset({"employee"}),
    )


def test_period_partly_outside_authorized_coverage_still_queries(tmp_path, monkeypatch):
    db = _database(tmp_path, ["2026-02-01T12:00:00", "2026-02-28T12:00:00"])
    monkeypatch.setattr("aiyykf.analysis.request_refusal.business_today", lambda: date(2026, 3, 5))
    refusal = data_request_refusal("2026年1月至3月支付金额是多少？", _identity(), db, _catalog())
    assert refusal is None


def test_ended_complete_month_inside_coverage_is_not_blocked(tmp_path, monkeypatch):
    db = _database(tmp_path, ["2026-02-01T12:00:00", "2026-02-28T12:00:00"])
    monkeypatch.setattr("aiyykf.analysis.request_refusal.business_today", lambda: date(2026, 3, 5))
    assert data_request_refusal("2026年2月支付金额是多少？", _identity(), db, _catalog()) is None


def test_current_month_uses_completed_through_and_is_not_blocked_by_future_days(tmp_path, monkeypatch):
    db = _database(tmp_path, ["2026-03-01T12:00:00", "2026-03-02T12:00:00"])
    monkeypatch.setattr("aiyykf.analysis.request_refusal.business_today", lambda: date(2026, 3, 3))
    assert data_request_refusal("这个月支付金额是多少？", _identity(), db, _catalog()) is None


def test_wholly_future_natural_month_is_not_zero(tmp_path, monkeypatch):
    db = _database(tmp_path, ["2026-02-01T12:00:00", "2026-02-28T12:00:00"])
    monkeypatch.setattr("aiyykf.analysis.request_refusal.business_today", lambda: date(2026, 4, 1))
    refusal = data_request_refusal("2026年5月支付金额是多少？", _identity(), db, _catalog())
    assert refusal and refusal["code"] == "REQUESTED_PERIOD_NOT_STARTED"


def test_analysis_api_partial_coverage_is_marked_but_not_refused(tmp_path, monkeypatch):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        conn.execute("DELETE FROM cash_events WHERE occurred_at < '2026-02-01T00:00:00' OR occurred_at >= '2026-03-01T00:00:00'")
    monkeypatch.setattr("aiyykf.analysis.request_refusal.business_today", lambda: date(2026, 3, 5))
    seen = []
    monkeypatch.setattr('aiyykf.analysis.graph.run_analysis', lambda *args, **kwargs: seen.append(kwargs['question']) or {
        'status': 'needs_clarification', 'content': 'test', 'observations': [], 'facts': {}, 'model_requests': 0,
    })
    body = client.post(
        "/api/analysis/ask",
        json={"question": "2026年1月至3月支付金额是多少？", "use_real_model": False},
        headers={"X-CSRF-Token": csrf},
    ).json()
    assert seen == ["2026年1月至3月支付金额是多少？"]
    assert body["error_code"] != "REQUESTED_PERIOD_PARTIALLY_COVERED"


def test_controlled_query_marks_partial_authorized_coverage(tmp_path):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    response = client.post(
        "/api/analysis/query",
        json={
            "metric_ids": ["M01"],
            "period": {"start": "2026-01-01", "end": "2026-03-01"},
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    body = response.json()
    limits = body["result_evidence"]["limitations"]
    assert body["totals"]["M01"] > 0
    assert any("只覆盖部分所问期间" in item and "完整累计" in item for item in limits)
    assert any("2026-01-01 至 2026-02-28（含）" in item for item in limits)
    assert not any("不含结束日" in item for item in limits)
