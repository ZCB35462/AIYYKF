"""The larger demo fixture must exercise the wide and aggregate contracts."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from aiyykf.data.fixtures import build_fixture
from aiyykf.data.validators import validate_dataset


def test_retail_demo_v2_has_twelve_months_and_balanced_aggregate(tmp_path: Path) -> None:
    manifest = build_fixture("retail-demo-v2", tmp_path)
    conn = sqlite3.connect(manifest.database_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM cash_events").fetchone()[0] >= 1_000
        assert conn.execute(
            "SELECT COUNT(DISTINCT substr(occurred_at, 1, 7)) FROM cash_events"
        ).fetchone()[0] == 12
        assert conn.execute(
            "SELECT COUNT(DISTINCT region_code) FROM cash_events"
        ).fetchone()[0] == 4
        assert conn.execute(
            "SELECT COUNT(DISTINCT channel) FROM cash_events"
        ).fetchone()[0] == 2
        assert conn.execute(
            "SELECT COUNT(DISTINCT store_code) FROM cash_events WHERE store_code != 'ALL'"
        ).fetchone()[0] == 7
        assert conn.execute(
            "SELECT COUNT(DISTINCT sku_code) FROM cash_events WHERE sku_code != 'ALL'"
        ).fetchone()[0] == 8

        aggregate = conn.execute(
            "SELECT SUM(payment_amount_cent), SUM(refund_amount_cent), "
            "SUM(payment_order_count) FROM ads_cash_daily"
        ).fetchone()
        detail = conn.execute(
            "SELECT SUM(CASE WHEN event_type='payment' THEN amount_cent ELSE 0 END), "
            "SUM(CASE WHEN event_type='refund' THEN amount_cent ELSE 0 END), "
            "COUNT(DISTINCT CASE WHEN event_type='payment' THEN source_ref END) "
            "FROM cash_events WHERE COALESCE(source_ref, '') NOT LIKE 'test-%'"
        ).fetchone()
        assert aggregate == detail
        inventory_aggregate = conn.execute(
            "SELECT SUM(receipt_qty), SUM(fulfillment_qty), SUM(damage_qty), "
            "SUM(event_count) FROM ads_inventory_daily"
        ).fetchone()
        inventory_detail = conn.execute(
            "SELECT SUM(CASE WHEN event_type='receipt' THEN qty ELSE 0 END), "
            "SUM(CASE WHEN event_type='fulfillment' THEN qty ELSE 0 END), "
            "SUM(CASE WHEN event_type='damage' THEN qty ELSE 0 END), COUNT(*) "
            "FROM inventory_events"
        ).fetchone()
        assert inventory_aggregate == inventory_detail
        assert conn.execute("SELECT COUNT(*) FROM dm_inventory_daily").fetchone()[0] > 0
    finally:
        conn.close()

    report = validate_dataset(manifest.database_path)
    assert report.ok, report.issues
