"""T05 QuerySpec validation: period/as_of mutex, dimensions, grain, scopes."""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.query_spec import (
    QuerySpec,
    UnsupportedDimension,
    UnsupportedMetric,
    ValidationException,
    validate_spec,
)
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget


@pytest.fixture
def catalog():
    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    return load_catalog(path)


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-EAST"}),
        ),
        release_id="rel-1",
        trace_id="t-1",
        budget=Budget(),
    )


def test_catalog_has_m01_to_m21(catalog) -> None:
    for i in range(1, 22):
        assert f"M{i:02d}" in catalog.metric_ids


def test_period_and_as_of_mutex(catalog, ctx) -> None:
    with pytest.raises(ValidationException):
        validate_spec(
            QuerySpec(
                metric_ids=["M01"],
                period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
                as_of="2026-02-28T23:59:59+08:00",
            ),
            ctx,
        )


def test_period_or_as_of_required(catalog, ctx) -> None:
    with pytest.raises(ValidationException):
        validate_spec(QuerySpec(metric_ids=["M01"]), ctx)


def test_inventory_cannot_group_by_customer(catalog, ctx) -> None:
    spec = QuerySpec(
        metric_ids=["M14"],
        as_of="2026-02-28T23:59:59+08:00",
        group_by=["customer"],
    )
    with pytest.raises(UnsupportedDimension):
        validate_spec(spec, ctx)


def test_cash_metrics_support_channel(catalog, ctx) -> None:
    spec = QuerySpec(
        metric_ids=["M01", "M03"],
        period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
        group_by=["channel"],
    )
    validated = validate_spec(spec, ctx)
    assert list(validated.metric_ids) == ["M01", "M03"]
    assert list(validated.group_by) == ["channel"]
    assert list(validated.scope_data) == ["CN-EAST"]


def test_mixed_grain_rejected(catalog, ctx) -> None:
    # M01 transaction + M14 snapshot cannot combine in one spec
    with pytest.raises(ValidationException):
        validate_spec(
            QuerySpec(
                metric_ids=["M01", "M14"],
                period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
            ),
            ctx,
        )


def test_unknown_metric_rejected(catalog, ctx) -> None:
    with pytest.raises(UnsupportedMetric):
        validate_spec(
            QuerySpec(
                metric_ids=["M99"],
                period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
            ),
            ctx,
        )


def test_filter_op_eq_in_only_for_dims(catalog, ctx) -> None:
    with pytest.raises(ValidationException):
        validate_spec(
            QuerySpec(
                metric_ids=["M01"],
                period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
                filters=[{"field": "channel", "op": "like", "value": "on"}],
            ),
            ctx,
        )


def test_scope_bound_from_identity_not_client(catalog, ctx) -> None:
    validated = validate_spec(
        QuerySpec(
            metric_ids=["M01"],
            period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
            filters=[{"field": "region", "op": "in", "value": ["CN-WEST"]}],
        ),
        ctx,
    )
    # identity is CN-EAST only — validated scope stays server-side
    assert list(validated.scope_data) == ["CN-EAST"]
