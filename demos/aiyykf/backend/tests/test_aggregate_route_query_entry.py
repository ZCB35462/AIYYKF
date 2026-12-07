"""The page-facing entry (`query_metrics`) must honour the published aggregate route.

The aggregate wiring originally lived only on `/api/analysis/semantic-plan`, so the
UI (which calls `/api/analysis/query`) always hit the wide table. These tests pin the
real entry point: aggregate used when fresh and covering the dimensions, wide table
otherwise.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.catalog import ACTIVE_AGGREGATES, load_catalog
from aiyykf.analysis.executor import query_metrics
from aiyykf.core.assets import catalog_path
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.data.dm_views import create_dm_views
from aiyykf.data.fixtures import build_fixture

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}

AGGREGATES = {
    "dm_cash_daily": {
        "source_view": "dm_cash",
        "dimensions": ["date", "region", "channel", "branch", "store", "sku"],
        "metrics": {
            "M01": {"column": "payment_amount_cent", "operator": "sum"},
            "M02": {"column": "refund_amount_cent", "operator": "sum"},
        },
    }
}


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-agg",
        trace_id="t-agg",
    )


@pytest.fixture()
def dataset(tmp_path: Path) -> Path:
    manifest = build_fixture("retail-demo-v1", tmp_path)
    with sqlite3.connect(manifest.database_path) as conn:
        create_dm_views(conn)
        conn.commit()
    return manifest.database_path


def _run(db: Path, spec: dict, aggregates: dict | None):
    token = ACTIVE_AGGREGATES.set(aggregates)
    try:
        return query_metrics(
            spec,
            _ctx(),
            database_path=db,
            dataset_id="retail-demo-v1",
            catalog=load_catalog(catalog_path()),
        )
    finally:
        ACTIVE_AGGREGATES.reset(token)


def test_query_entry_hits_aggregate_when_declared_and_fresh(dataset: Path) -> None:
    result = _run(
        dataset,
        {"metric_ids": ["M01"], "period": FEB, "group_by": ["channel"]},
        AGGREGATES,
    )
    assert "FROM dm_cash_daily" in result.compiled_sql
    assert "payment_amount_cent" in result.compiled_sql
    assert result.source_routes == [
        {"metric_id": "M01", "view": "dm_cash_daily", "status": "hit"}
    ]


def test_query_entry_matches_wide_table_result(dataset: Path) -> None:
    spec = {"metric_ids": ["M01", "M02"], "period": FEB, "group_by": ["channel"]}
    wide = _run(dataset, spec, None)
    aggregate = _run(dataset, spec, AGGREGATES)
    assert aggregate.totals == wide.totals
    key = lambda row: str(row.get("channel"))
    assert sorted(aggregate.rows, key=key) == sorted(wide.rows, key=key)


def test_query_entry_falls_back_when_aggregate_view_missing(dataset: Path) -> None:
    with sqlite3.connect(dataset) as conn:
        conn.execute("DROP VIEW dm_cash_daily")
        conn.commit()
    result = _run(
        dataset,
        {"metric_ids": ["M01"], "period": FEB, "group_by": ["channel"]},
        AGGREGATES,
    )
    assert "FROM dm_cash\n" in result.compiled_sql or "FROM dm_cash " in result.compiled_sql
    assert "dm_cash_daily" not in result.compiled_sql
    assert result.source_routes[0]["status"] == "fallback"
    assert result.source_routes[0]["view"] == "dm_cash"


def test_query_entry_falls_back_when_aggregate_is_stale(dataset: Path) -> None:
    with sqlite3.connect(dataset) as conn:
        conn.execute(
            "DELETE FROM ads_cash_daily WHERE business_date = (SELECT MAX(business_date) FROM ads_cash_daily)"
        )
        conn.commit()
    result = _run(
        dataset,
        {"metric_ids": ["M01"], "period": FEB, "group_by": ["channel"]},
        AGGREGATES,
    )
    assert "dm_cash_daily" not in result.compiled_sql


def test_query_entry_falls_back_when_dimension_not_covered(dataset: Path) -> None:
    trimmed = {
        "dm_cash_daily": {
            "source_view": "dm_cash",
            "dimensions": ["date"],
            "metrics": AGGREGATES["dm_cash_daily"]["metrics"],
        }
    }
    result = _run(
        dataset,
        {"metric_ids": ["M01"], "period": FEB, "group_by": ["channel"]},
        trimmed,
    )
    assert "dm_cash_daily" not in result.compiled_sql


def test_query_entry_uses_rebound_dimension_column(dataset: Path) -> None:
    """A re-bound dimension that the aggregate also carries must group by the new column."""
    from dataclasses import replace

    from aiyykf.analysis.query_spec import QuerySpec, validate_spec

    validated = validate_spec(
        QuerySpec(metric_ids=["M01"], period=FEB, group_by=["channel"]),
        _ctx(),
        catalog=load_catalog(catalog_path()),
    )
    rebound = replace(validated, dimension_columns=(("channel", "sku_code"),))
    token = ACTIVE_AGGREGATES.set(AGGREGATES)
    try:
        from aiyykf.analysis.compiler import compile_query

        queries = compile_query(
            rebound,
            fact_columns=None,
            aggregate_routes={"M01": {"view": "dm_cash_daily", "column": "payment_amount_cent"}},
        )
    finally:
        ACTIVE_AGGREGATES.reset(token)
    assert "dm_cash_daily" in queries[0].allowed_tables
    assert "sku_code" in queries[0].sql
