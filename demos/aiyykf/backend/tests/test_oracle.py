"""T03 independent oracle: does NOT import generator/compiler expected values."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from aiyykf.data.fixtures import build_fixture


def independent_totals(database_path: Path) -> dict[str, int]:
    """Compute totals from raw event rows only — test-side independent SQL."""
    conn = sqlite3.connect(database_path)
    try:
        cur = conn.cursor()
        # physical: receipts + returns_in - fulfillments - supplier_returns - adjustments
        cur.execute(
            """
            SELECT
              COALESCE(SUM(CASE WHEN event_type='receipt' THEN qty ELSE 0 END),0)
            + COALESCE(SUM(CASE WHEN event_type='return_receipt' THEN qty ELSE 0 END),0)
            - COALESCE(SUM(CASE WHEN event_type='fulfillment' THEN qty ELSE 0 END),0)
            - COALESCE(SUM(CASE WHEN event_type='supplier_return' THEN qty ELSE 0 END),0)
            - COALESCE(SUM(CASE WHEN event_type IN ('count_loss','damage') THEN qty ELSE 0 END),0)
            AS physical_units
            FROM inventory_events
            """
        )
        physical_units = cur.fetchone()[0]

        cur.execute(
            """
            SELECT
              COALESCE(SUM(CASE WHEN event_type='payment' THEN amount_cent ELSE 0 END),0)
            - COALESCE(SUM(CASE WHEN event_type='refund' THEN amount_cent ELSE 0 END),0)
            AS net_cash_cents
            FROM cash_events
            """
        )
        net_cash_cents = cur.fetchone()[0]

        cur.execute(
            """
            SELECT COALESCE(SUM(CASE WHEN event_type='transfer_out' THEN qty
                                    WHEN event_type='transfer_in' THEN -qty
                                    ELSE 0 END),0)
            FROM inventory_events
            WHERE event_type IN ('transfer_out','transfer_in')
            """
        )
        in_transit_units = cur.fetchone()[0]
        return {
            "physical_units": int(physical_units),
            "net_cash_cents": int(net_cash_cents),
            "in_transit_units": int(in_transit_units),
        }
    finally:
        conn.close()


def test_lifecycle_constants(tmp_path: Path) -> None:
    manifest = build_fixture("toy-lifecycle-v1", tmp_path)
    actual = independent_totals(manifest.database_path)
    assert actual["physical_units"] == 14
    assert actual["net_cash_cents"] == 20000
    assert actual["in_transit_units"] == 0


def test_same_seed_same_hash(tmp_path: Path) -> None:
    from aiyykf.data.generator import GeneratorConfig, generate

    cfg = GeneratorConfig(seed=42, schema_version="v1", template_version="toy-v1")
    a = generate(cfg, tmp_path / "a")
    b = generate(cfg, tmp_path / "b")
    assert a.dataset_hash == b.dataset_hash


def test_validator_rejects_orphan_refund(tmp_path: Path) -> None:
    from aiyykf.data.validators import validate_dataset

    manifest = build_fixture("toy-lifecycle-v1", tmp_path)
    # inject orphan refund
    conn = sqlite3.connect(manifest.database_path)
    conn.execute(
        "INSERT INTO cash_events(event_id,event_type,amount_cent,occurred_at,source_ref) "
        "VALUES ('bad-1','refund',100,'2026-02-01T00:00:00','missing-order')"
    )
    conn.commit()
    conn.close()
    report = validate_dataset(manifest.database_path)
    assert report.ok is False
    assert any("orphan" in issue.lower() or "退款" in issue or "refund" in issue.lower() for issue in report.issues)
