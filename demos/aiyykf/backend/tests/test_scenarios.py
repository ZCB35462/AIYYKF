"""S01–S10 retail scenario fixtures: build, independent totals, isolation flags.

Oracle rule: expected totals are hand-computed constants + test-side SQL over raw
event rows. Do NOT import generator/compiler to compute expected values.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from aiyykf.data.fixtures import FIXTURES, SCENARIOS, ScenarioSpec, build_fixture
from aiyykf.data.validators import validate_dataset

ASSETS_ROOT = Path(__file__).resolve().parents[2] / "assets" / "scenario-configs"
RETAIL_V1 = ASSETS_ROOT / "retail-v1.json"

# Hand-computed constants (qty units / amount cents). Only non-isolated fixtures.
EXPECTED_TOTALS: dict[str, dict[str, int]] = {
    # T32/T34：演示故事 + 500,000 分测试订单。
    # 净现金比 retail-demo-v1 多 500,000 —— 那正是测试订单的金额。
    # （retail-demo-v1 不在 EXPECTED_TOTALS 里 —— 它的总数由 test_dim_tables 等断言）
    "retail-excludes-v1": {
        "physical_units": 80,
        "net_cash_cents": 18500000,
        "in_transit_units": 0,
    },
    "toy-lifecycle-v1": {
        "physical_units": 14,
        "net_cash_cents": 20000,
        "in_transit_units": 0,
    },
    "S01-normal": {
        "physical_units": 6,
        "net_cash_cents": 40000,
        "in_transit_units": 0,
    },
    "S02-stockout": {
        "physical_units": 10,
        "net_cash_cents": 20000,
        "in_transit_units": 3,
    },
    "S03-cross-period-refund": {
        "physical_units": 7,
        "net_cash_cents": 15000,
        "in_transit_units": 0,
    },
    "S04-refund-only": {
        "physical_units": 7,
        "net_cash_cents": 25000,
        "in_transit_units": 0,
    },
    "S05-return-pending": {
        "physical_units": 8,
        "net_cash_cents": 20000,
        "in_transit_units": 0,
    },
    "S06-transfer-in-transit": {
        "physical_units": 8,
        "net_cash_cents": 20000,
        "in_transit_units": 4,
    },
    "S07-count-damage": {
        "physical_units": 6,
        "net_cash_cents": 20000,
        "in_transit_units": 0,
    },
    "S08a-supplier-return": {
        "physical_units": 5,
        "net_cash_cents": 30000,
        "in_transit_units": 0,
    },
    "S08b-exchange": {
        "physical_units": 9,
        "net_cash_cents": 10000,
        "in_transit_units": 0,
    },
    "S09a-cancel-paid": {
        "physical_units": 10,
        "net_cash_cents": 0,
        "in_transit_units": 0,
    },
    "S09b-split-partial": {
        "physical_units": 5,
        "net_cash_cents": 35000,
        "in_transit_units": 0,
    },
}

REQUIRED_SCENARIO_IDS = [
    "S01-normal",
    "S02-stockout",
    "S03-cross-period-refund",
    "S04-refund-only",
    "S05-return-pending",
    "S06-transfer-in-transit",
    "S07-count-damage",
    "S08a-supplier-return",
    "S08b-exchange",
    "S09a-cancel-paid",
    "S09b-split-partial",
    "neg-orphan-refund",
    "neg-duplicate-event",
    "neg-over-refund",
    "neg-transfer-over",
]


def independent_totals(database_path: Path) -> dict[str, int]:
    """Compute totals from raw event rows only — test-side independent SQL."""
    conn = sqlite3.connect(database_path)
    try:
        cur = conn.cursor()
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


def _rows(database_path: Path, sql: str) -> list[tuple]:
    conn = sqlite3.connect(database_path)
    try:
        return list(conn.execute(sql))
    finally:
        conn.close()


# --- registry coverage -------------------------------------------------------


def test_required_scenario_ids_are_registered() -> None:
    missing = [name for name in REQUIRED_SCENARIO_IDS if name not in SCENARIOS]
    assert not missing, f"missing scenarios: {missing}"


def test_fixture_configs_cover_every_scenario() -> None:
    assert set(FIXTURES) == set(SCENARIOS)


def test_scenario_spec_fields() -> None:
    for name, spec in SCENARIOS.items():
        assert isinstance(spec, ScenarioSpec)
        assert spec.name == name
        assert spec.config.template_version, name
        assert spec.summary, name


# --- each scenario builds ----------------------------------------------------


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_scenario_builds(name: str, tmp_path: Path) -> None:
    manifest = build_fixture(name, tmp_path)
    assert manifest.database_path.exists()
    assert manifest.dataset_hash
    # every fixture writes at least one fact row
    inv_n = len(_rows(manifest.database_path, "SELECT 1 FROM inventory_events"))
    cash_n = len(_rows(manifest.database_path, "SELECT 1 FROM cash_events"))
    assert inv_n + cash_n > 0, name


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_scenario_builds_deterministically(name: str, tmp_path: Path) -> None:
    a = build_fixture(name, tmp_path / "a")
    b = build_fixture(name, tmp_path / "b")
    assert a.dataset_hash == b.dataset_hash


# --- independent totals (non-isolated) --------------------------------------


@pytest.mark.parametrize("name", sorted(EXPECTED_TOTALS))
def test_independent_totals(name: str, tmp_path: Path) -> None:
    manifest = build_fixture(name, tmp_path)
    actual = independent_totals(manifest.database_path)
    assert actual == EXPECTED_TOTALS[name]


# --- negative fixtures are isolated ------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["neg-orphan-refund", "neg-duplicate-event", "neg-over-refund", "neg-transfer-over"],
)
def test_negative_fixtures_marked_isolated(name: str) -> None:
    assert name in SCENARIOS
    assert SCENARIOS[name].isolated is True


def test_positive_fixtures_not_isolated() -> None:
    for name in EXPECTED_TOTALS:
        assert SCENARIOS[name].isolated is False, name


@pytest.mark.parametrize(
    "name",
    ["neg-orphan-refund", "neg-duplicate-event", "neg-over-refund", "neg-transfer-over"],
)
def test_negative_fixtures_flagged_by_validator(name: str, tmp_path: Path) -> None:
    manifest = build_fixture(name, tmp_path)
    report = validate_dataset(manifest.database_path)
    assert report.ok is False
    assert report.issues, name


@pytest.mark.parametrize("name", sorted(EXPECTED_TOTALS))
def test_positive_fixtures_pass_validator(name: str, tmp_path: Path) -> None:
    manifest = build_fixture(name, tmp_path)
    report = validate_dataset(manifest.database_path)
    assert report.ok is True, report.issues


# --- scenario semantics (spot checks) ---------------------------------------


def test_s04_refund_only_has_no_physical_return(tmp_path: Path) -> None:
    manifest = build_fixture("S04-refund-only", tmp_path)
    assert not _rows(
        manifest.database_path,
        "SELECT 1 FROM inventory_events WHERE event_type='return_receipt'",
    )
    assert _rows(
        manifest.database_path, "SELECT 1 FROM cash_events WHERE event_type='refund'"
    )


def test_s03_refund_lands_in_later_period_than_payment(tmp_path: Path) -> None:
    manifest = build_fixture("S03-cross-period-refund", tmp_path)
    rows = _rows(
        manifest.database_path,
        "SELECT event_type, occurred_at FROM cash_events ORDER BY occurred_at",
    )
    payment_at = next(at for et, at in rows if et == "payment")
    refund_at = next(at for et, at in rows if et == "refund")
    assert refund_at[:7] > payment_at[:7], (payment_at, refund_at)


def test_s05_return_pending_records_physical_return(tmp_path: Path) -> None:
    manifest = build_fixture("S05-return-pending", tmp_path)
    assert _rows(
        manifest.database_path,
        "SELECT 1 FROM inventory_events WHERE event_type='return_receipt'",
    )


def test_s06_transfer_in_transit_unmatched_out(tmp_path: Path) -> None:
    manifest = build_fixture("S06-transfer-in-transit", tmp_path)
    totals = independent_totals(manifest.database_path)
    assert totals["in_transit_units"] > 0


def test_s07_has_count_loss_and_damage_vouchers(tmp_path: Path) -> None:
    manifest = build_fixture("S07-count-damage", tmp_path)
    types = {
        r[0]
        for r in _rows(
            manifest.database_path,
            "SELECT DISTINCT event_type FROM inventory_events",
        )
    }
    assert "count_loss" in types
    assert "damage" in types


def test_s08a_supplier_return_is_not_sales(tmp_path: Path) -> None:
    manifest = build_fixture("S08a-supplier-return", tmp_path)
    assert _rows(
        manifest.database_path,
        "SELECT 1 FROM inventory_events WHERE event_type='supplier_return'",
    )
    assert _rows(
        manifest.database_path,
        "SELECT 1 FROM inventory_events WHERE event_type='fulfillment'",
    )


def test_s08b_exchange_has_no_zero_amount_cash(tmp_path: Path) -> None:
    manifest = build_fixture("S08b-exchange", tmp_path)
    assert not _rows(
        manifest.database_path,
        "SELECT 1 FROM cash_events WHERE amount_cent = 0",
    )
    payments = _rows(
        manifest.database_path, "SELECT 1 FROM cash_events WHERE event_type='payment'"
    )
    assert len(payments) == 1


def test_s09a_cancel_refund_without_fulfillment(tmp_path: Path) -> None:
    manifest = build_fixture("S09a-cancel-paid", tmp_path)
    assert not _rows(
        manifest.database_path,
        "SELECT 1 FROM inventory_events WHERE event_type='fulfillment'",
    )
    assert _rows(
        manifest.database_path, "SELECT 1 FROM cash_events WHERE event_type='refund'"
    )


def test_s09b_split_partial_refunds_within_payment(tmp_path: Path) -> None:
    manifest = build_fixture("S09b-split-partial", tmp_path)
    fulf = _rows(
        manifest.database_path,
        "SELECT 1 FROM inventory_events WHERE event_type='fulfillment'",
    )
    assert len(fulf) >= 2
    paid = sum(
        r[0]
        for r in _rows(
            manifest.database_path,
            "SELECT amount_cent FROM cash_events WHERE event_type='payment'",
        )
    )
    refunded = sum(
        r[0]
        for r in _rows(
            manifest.database_path,
            "SELECT amount_cent FROM cash_events WHERE event_type='refund'",
        )
    )
    assert 0 < refunded <= paid


# --- retail-v1.json scenario list -------------------------------------------


def test_retail_v1_json_exists() -> None:
    assert RETAIL_V1.is_file(), RETAIL_V1


def test_retail_v1_json_lists_every_fixture_with_matching_isolation() -> None:
    data = json.loads(RETAIL_V1.read_text(encoding="utf-8"))
    listed = {item["id"]: item for item in data["scenarios"]}
    for name, spec in SCENARIOS.items():
        assert name in listed, f"{name} missing from retail-v1.json"
        assert listed[name]["isolated"] is spec.isolated, name


def test_retail_v1_json_declares_s10_coverage_honestly() -> None:
    data = json.loads(RETAIL_V1.read_text(encoding="utf-8"))
    listed = {item["id"]: item for item in data["scenarios"]}
    assert "S10-policy-crossing" in listed
    s10 = listed["S10-policy-crossing"]
    assert s10.get("status") in {"planned", "not-modeled", "stub", "partial"}
    assert s10.get("isolated") is False
    if s10.get("status") == "partial":
        note = s10.get("coverage_note") or ""
        assert "test" in note.lower() or "versions" in note
