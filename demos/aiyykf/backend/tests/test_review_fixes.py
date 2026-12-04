"""Regression tests for independent-review Critical/Important findings (C1,C2,I1,I2,I3,I4)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.compiler import CompileError, compile_query
from aiyykf.analysis.executor import execute_queries, query_metrics
from aiyykf.analysis.query_spec import (
    QuerySpec,
    ValidatedSpec,
    ValidationException,
    validate_spec,
)
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import AccessDenied, Identity
from aiyykf.core.settings import Budget


def make_ctx(scopes: frozenset[str] = frozenset({"CN-EAST"})) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=scopes,
        ),
        release_id="rel-1",
        trace_id="t-fix",
        budget=Budget(),
    )


def _seed_scoped_db(path: Path) -> None:
    """Events tagged with region so scope can be enforced.

    计划 25：种子走真实 schema（明细宽表 + dim_* + manifest）+ DM 行级视图 ——
    ChatBI 查询入口只认已发布 DM 视图；caliber_* 口径表已删（口径在目录），
    只建视图不再装载口径表。
    """
    from aiyykf.data.dm_views import create_dm_views, table_schema_sql

    conn = sqlite3.connect(path)
    conn.executescript(table_schema_sql())
    conn.executemany("INSERT INTO dim_region VALUES (?,?)", [("CN-EAST", "华东"), ("CN-WEST", "华西")])
    rows = [
        ("p1", "payment", 10000, "2026-02-05T10:00:00", "o1", "CN-EAST"),
        ("p2", "payment", 20000, "2026-02-06T10:00:00", "o2", "CN-WEST"),
        ("r1", "refund", 1000, "2026-02-07T10:00:00", "o1", "CN-EAST"),
    ]
    conn.executemany(
        "INSERT INTO cash_events(event_id,event_type,amount_cent,occurred_at,source_ref,region_code) "
        "VALUES (?,?,?,?,?,?)",
        rows,
    )
    inv = [
        ("i1", "receipt", "S1", "L1", 10, "2026-02-01T10:00:00", "po", "CN-EAST"),
        ("i2", "fulfillment", "S1", "L1", 3, "2026-02-10T10:00:00", "ord", "CN-WEST"),
        ("i3", "receipt", "S1", "L1", 5, "2026-03-01T10:00:00", "po", "CN-EAST"),
    ]
    conn.executemany(
        "INSERT INTO inventory_events(event_id,event_type,sku_id,location_id,qty,occurred_at,source_ref,region_code) "
        "VALUES (?,?,?,?,?,?,?,?)",
        inv,
    )
    create_dm_views(conn)
    conn.commit()
    conn.close()


def test_c1_scope_filters_and_summary_is_truthful(tmp_path: Path) -> None:
    """ops_east must not see CN-WEST amounts; summary must not claim fake filter."""
    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = make_ctx(frozenset({"CN-EAST"}))
    result = query_metrics(
        {
            "metric_ids": ["M01"],
            "period": {
                "start": "2026-02-01",
                "end": "2026-03-01",
                "tz": "Asia/Shanghai",
            },
        },
        ctx,
        database_path=db,
        dataset_id="ds-scoped",
    )
    # only CN-EAST payment 10000
    assert result.totals["M01"] == 10000
    assert "CN-EAST" in result.scope_summary
    # must not claim unmapped scope names without enforcement evidence
    assert "scope_applied" in result.scope_summary.lower() or "enforced" in result.scope_summary.lower() or "已过滤" in result.scope_summary or "region_code" in result.scope_summary


def test_c1_requires_capability(tmp_path: Path) -> None:
    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = RequestContext(
        identity=Identity(
            user_id="viewer",
            capabilities=frozenset({"view_history"}),
            data_scopes=frozenset({"CN-EAST"}),
        ),
        release_id="r",
        trace_id="t",
        budget=Budget(),
    )
    with pytest.raises((AccessDenied, ValidationException, Exception)):
        query_metrics(
            {
                "metric_ids": ["M01"],
                "period": {
                    "start": "2026-02-01",
                    "end": "2026-03-01",
                    "tz": "Asia/Shanghai",
                },
            },
            ctx,
            database_path=db,
            dataset_id="ds",
        )


def test_c2_grouped_totals_are_summed(tmp_path: Path) -> None:
    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = make_ctx(frozenset({"CN-EAST", "CN-WEST"}))
    result = query_metrics(
        {
            "metric_ids": ["M01"],
            "period": {
                "start": "2026-02-01",
                "end": "2026-03-01",
                "tz": "Asia/Shanghai",
            },
            "group_by": ["region"],
        },
        ctx,
        database_path=db,
        dataset_id="ds",
    )
    # two regions: 10000 + 20000 = 30000, not last-group-only
    assert result.totals["M01"] == 30000
    assert len(result.rows) == 2


def test_i1_snapshot_rejects_period(tmp_path: Path) -> None:
    ctx = make_ctx()
    with pytest.raises(ValidationException) as exc:
        validate_spec(
            QuerySpec(
                metric_ids=["M14"],
                period={
                    "start": "2026-02-01",
                    "end": "2026-03-01",
                    "tz": "Asia/Shanghai",
                },
            ),
            ctx,
        )
    assert "SNAPSHOT" in exc.value.code or "snapshot" in exc.value.message or "时点" in exc.value.message


def test_i1_snapshot_as_of_uses_balance_not_period_sum(tmp_path: Path) -> None:
    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = make_ctx(frozenset({"CN-EAST"}))
    # as_of end of Feb: receipts 10 - fulfill 0 (west filtered) = 10 for east
    # actually only east events: receipt 10 in Feb, receipt 5 in March
    with pytest.raises(ValidationException) as exc:
        query_metrics({"metric_ids": ["M14"], "as_of": "2026-02-28T23:59:59+08:00"},
                      ctx, database_path=db, dataset_id="ds")
    assert exc.value.code == "METRIC_UNAVAILABLE"  # No validated opening balance.


def test_i2_order_by_derived_metric_rejected(tmp_path: Path) -> None:
    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = make_ctx(frozenset({"CN-EAST", "CN-WEST"}))
    from aiyykf.analysis.compiler import CompileError

    with pytest.raises((CompileError, ValidationException)):
        spec = QuerySpec(
            metric_ids=["M03"],
            period={
                "start": "2026-02-01",
                "end": "2026-03-01",
                "tz": "Asia/Shanghai",
            },
            group_by=["region"],
            order_by=[{"field": "M03", "direction": "desc"}],
        )
        validated = validate_spec(spec, ctx)
        compile_query(validated)


# ---------------------------------------------------------------------------
# I3: multi-fact group_by rows align on dimension tuples
# ---------------------------------------------------------------------------

def _agg_rows(metric_ids: tuple[str, ...]) -> tuple[tuple[str, str, str, str], ...]:
    """查询时聚合闭包：按新契约从指标目录渲染 ValidatedSpec.aggregations。

    （metric_id, 视图, 聚合表达式, 排除片段）与 validate_spec 的产出同形；
    派生指标的基础指标也带上聚合定义。catalog 的 dimension 交集为空的
    组合（如 M01×M08 分组 region）绕过 validate_spec 直接构造 spec 时，
    aggregations 必须自备 —— 否则编译器报 METRIC_NOT_COMPILED。
    """
    from aiyykf.analysis.catalog import load_catalog, render_aggregation, render_excludes
    from aiyykf.core.assets import catalog_path

    cat = load_catalog(catalog_path())
    needed = list(metric_ids)
    for mid in metric_ids:
        for base in cat.get(mid).derived_from:
            if base not in needed:
                needed.append(base)
    rows: list[tuple[str, str, str, str]] = []
    for mid in needed:
        m = cat.get(mid)
        comp = m.computation
        if comp is None or comp.kind == "snapshot_balance":
            continue
        view = "dm_cash" if comp.subject == "cash" else "dm_inventory"
        rows.append((mid, view, render_aggregation(comp), render_excludes(m.excludes_rules)))
    return tuple(rows)


def _validated_multi_fact(
    metric_ids: tuple[str, ...],
    group_by: tuple[str, ...] = ("region",),
) -> ValidatedSpec:
    """ValidatedSpec for cash+inventory metrics sharing a group_by dim.

    Catalog-level dimension intersection for M01/M08 is empty (M01 has no
    supplier/sku/location on cash_events beyond region); we compile against the
    simplified fact schema where both tables expose region_code.
    """
    return ValidatedSpec(
        metric_ids=metric_ids,
        period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
        as_of=None,
        group_by=group_by,
        filters=(),
        order_by=(),
        limit=20,
        scope_data=("CN-EAST", "CN-WEST"),
        scope_column="region_code",
        catalog_version="metrics-v1",
        grain="transaction",
        time_axis="payment",
        aggregations=_agg_rows(metric_ids),
    )


def test_i3_multi_fact_group_by_aligns_on_dim_keys(tmp_path: Path) -> None:
    """Cash M01 + inventory M08, same group_by region → one row per region with both metrics."""
    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = make_ctx(frozenset({"CN-EAST", "CN-WEST"}))

    validated = _validated_multi_fact(("M01", "M08"))
    queries = compile_query(validated)
    assert len(queries) == 2, "expected one cash query and one inventory query"

    result = execute_queries(
        queries,
        ctx,
        database_path=db,
        dataset_id="ds-align",
        catalog_version=validated.catalog_version,
        period_or_as_of=validated.period or {},
        scope_summary="region_code IN [CN-EAST, CN-WEST]",
        requested_metric_ids=("M01", "M08"),
    )

    keys = [tuple(row[d] for d in validated.group_by) for row in result.rows]
    assert len(keys) == len(set(keys)), f"duplicate dim keys: {keys}"
    assert set(keys) == {("CN-EAST",), ("CN-WEST",)}
    by_region = {row["region"]: row for row in result.rows}

    # both fact families contribute on the same dim row (outer-aligned)
    assert by_region["CN-EAST"]["M01"] == 10000
    assert by_region["CN-EAST"]["M08"] == 10
    assert by_region["CN-WEST"]["M01"] == 20000
    assert by_region["CN-WEST"]["M08"] == 0  # fulfillment-only row → receipt qty 0

    for row in result.rows:
        assert row["M01"] is not None, "partial metrics per row (cash missing)"
        assert row["M08"] is not None, "partial metrics per row (inventory missing)"


def test_i3_derived_metrics_computed_after_alignment(tmp_path: Path) -> None:
    """M03 derived from aligned M01/M02 base values, not per-fact partial rows."""
    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = make_ctx(frozenset({"CN-EAST", "CN-WEST"}))

    validated = _validated_multi_fact(("M03", "M08"))
    queries = compile_query(validated)
    result = execute_queries(
        queries,
        ctx,
        database_path=db,
        dataset_id="ds-align-derived",
        catalog_version=validated.catalog_version,
        period_or_as_of=validated.period or {},
        scope_summary="region_code IN [CN-EAST, CN-WEST]",
        requested_metric_ids=("M03", "M08"),
    )

    by_region = {row["region"]: row for row in result.rows}
    assert set(by_region) == {"CN-EAST", "CN-WEST"}
    # EAST: payments 10000 - refund 1000 = 9000; WEST: 20000 - 0
    assert by_region["CN-EAST"]["M03"] == 9000
    assert by_region["CN-EAST"]["M08"] == 10
    assert by_region["CN-WEST"]["M03"] == 20000
    assert by_region["CN-WEST"]["M08"] == 0


def test_i3_dim_key_only_in_one_fact_family_still_emitted(tmp_path: Path) -> None:
    """Outer-align: a dim present in only one fact family still gets a full row."""
    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = make_ctx(frozenset({"CN-EAST", "CN-WEST"}))

    validated = _validated_multi_fact(("M01", "M08"))
    queries = compile_query(validated)
    # drop west inventory events → west only exists on the cash side。
    # D0：查询读 DM 视图 —— 删行后重跑加工链，视图随之更新（活视图）。
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM inventory_events WHERE region_code = 'CN-WEST'")
    conn.commit()
    conn.close()

    result = execute_queries(
        queries,
        ctx,
        database_path=db,
        dataset_id="ds-outer",
        catalog_version=validated.catalog_version,
        period_or_as_of=validated.period or {},
        scope_summary="region_code IN [CN-EAST, CN-WEST]",
        requested_metric_ids=("M01", "M08"),
    )
    by_region = {row["region"]: row for row in result.rows}
    assert set(by_region) == {"CN-EAST", "CN-WEST"}
    assert by_region["CN-WEST"]["M01"] == 20000
    assert by_region["CN-WEST"]["M08"] == 0
    assert by_region["CN-EAST"]["M08"] == 10


# ---------------------------------------------------------------------------
# I4: SQL parse + allowlist gate before execute
# ---------------------------------------------------------------------------

def test_i4_sql_guard_rejects_malicious_sql() -> None:
    from aiyykf.analysis.sql_guard import guard_sql

    malicious = [
        "ATTACH DATABASE 'evil.db' AS evil",
        "PRAGMA table_info(cash_events)",
        "INSERT INTO cash_events VALUES (1)",
        "UPDATE cash_events SET amount_cent = 0",
        "DELETE FROM cash_events",
        "DROP TABLE cash_events",
        "SELECT 1; DROP TABLE cash_events",
        "SELECT amount_cent FROM cash_events; ATTACH DATABASE 'e.db' AS e",
        "SELECT * FROM sqlite_master",
        "SELECT amount_cent FROM sqlite_master",
        "SELECT amount_cent FROM users",
        "SELECT amount_cent FROM cash_events UNION SELECT 1 FROM cash_events",
        "SELECT load_extension('evil')",
        "SELECT 1 -- smuggle",
        "SELECT /* comment */ 1",
        "SELECT amount_cent FROM cash_events WHERE 1=1 /* */ ; DROP TABLE cash_events",
        "SELECT * FROM cash_events WHERE amount_cent = ?",  # non :name placeholder
    ]
    for sql in malicious:
        with pytest.raises(CompileError) as exc:
            guard_sql(sql)
        assert exc.value.code == "SQL_GUARD", f"wrong code for: {sql}"


def test_i4_sql_guard_allows_compiled_queries(tmp_path: Path) -> None:
    from aiyykf.analysis.sql_guard import guard_sql

    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = make_ctx(frozenset({"CN-EAST", "CN-WEST"}))
    # cash-only via catalog validation
    validated = validate_spec(
        QuerySpec(
            metric_ids=["M01", "M02", "M03"],
            period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
            group_by=["region"],
        ),
        ctx,
    )
    queries = compile_query(validated)
    assert queries
    for q in queries:
        guard_sql(q.sql, allowed_tables=q.allowed_tables)
    # multi-fact compiled SQL (cash + inventory) must also pass
    multi = compile_query(_validated_multi_fact(("M01", "M02", "M08", "M09")))
    assert multi
    for q in multi:
        guard_sql(q.sql, allowed_tables=q.allowed_tables)


def test_i4_guard_runs_between_compile_and_execute(tmp_path: Path) -> None:
    """execute_queries must reject CompiledQuery SQL that bypasses compile_query."""
    from aiyykf.analysis.compiler import CompiledQuery
    from aiyykf.analysis.sql_guard import guard_sql

    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = make_ctx(frozenset({"CN-EAST"}))

    evil = CompiledQuery(
        sql="SELECT 1 AS m01, 0 AS event_count FROM cash_events; DROP TABLE cash_events",
        params={},
        allowed_tables=("cash_events",),
        query_hash="evil",
        metric_ids=("M01",),
        kind="cash",
    )
    with pytest.raises(CompileError) as exc:
        execute_queries(
            [evil],
            ctx,
            database_path=db,
            dataset_id="ds",
            catalog_version="v",
            period_or_as_of={"as_of": "2026-02-28"},
            scope_summary="x",
            requested_metric_ids=("M01",),
        )
    assert exc.value.code == "SQL_GUARD"
    # sanity: the same SQL is what guard_sql rejects
    with pytest.raises(CompileError):
        guard_sql(evil.sql)
    # and the table must still exist (guard runs before execute)
    conn = sqlite3.connect(db)
    n = conn.execute("SELECT COUNT(*) FROM cash_events").fetchone()[0]
    conn.close()
    assert n == 3


def test_guard_rejects_expanded_allowed_tables(tmp_path: Path) -> None:
    """Caller-supplied allowed_tables must never expand the security allowlist."""
    from aiyykf.analysis.compiler import CompiledQuery
    from aiyykf.analysis.sql_guard import guard_sql

    db = tmp_path / "biz.sqlite"
    _seed_scoped_db(db)
    ctx = make_ctx(frozenset({"CN-EAST"}))

    # hand-built CompiledQuery lying about allowed_tables must not authorize sqlite_master
    evil = CompiledQuery(
        sql="SELECT 1 AS m01, 0 AS event_count FROM sqlite_master",
        params={},
        allowed_tables=("sqlite_master",),
        query_hash="evil-expand",
        metric_ids=("M01",),
        kind="cash",
    )
    with pytest.raises(CompileError) as exc:
        guard_sql(evil.sql, allowed_tables=evil.allowed_tables)
    assert exc.value.code == "SQL_GUARD"

    with pytest.raises(CompileError) as exc:
        execute_queries(
            [evil],
            ctx,
            database_path=db,
            dataset_id="ds",
            catalog_version="v",
            period_or_as_of={"as_of": "2026-02-28"},
            scope_summary="x",
            requested_metric_ids=("M01",),
        )
    assert exc.value.code == "SQL_GUARD"

    # expanding via a superset must also fail — only DEFAULT tables are ever authorized
    with pytest.raises(CompileError):
        guard_sql(
            "SELECT amount_cent FROM sqlite_master",
            allowed_tables={"cash_events", "inventory_events", "sqlite_master"},
        )
    # narrowing is fine: cash-only list still accepts cash SQL
    guard_sql(
        "SELECT amount_cent FROM cash_events LIMIT :row_limit",
        allowed_tables=("cash_events",),
    )


def test_guard_rejects_schema_qualified_tables() -> None:
    """M-1: schema/catalog-qualified table names are not plain allowlist names."""
    from aiyykf.analysis.sql_guard import guard_sql

    for sql in (
        "SELECT amount_cent FROM main.cash_events",
        "SELECT amount_cent FROM evil.cash_events",
        "SELECT amount_cent FROM temp.cash_events",
        "SELECT amount_cent FROM main.inventory_events",
    ):
        with pytest.raises(CompileError) as exc:
            guard_sql(sql)
        assert exc.value.code == "SQL_GUARD", f"wrong code for: {sql}"


def test_custom_scope_column_is_enforced_in_compiled_sql() -> None:
    from aiyykf.analysis.catalog import load_catalog
    from aiyykf.core.assets import catalog_path

    catalog = load_catalog(catalog_path())
    catalog.scope_field = "channel"
    catalog.scope_column = "channel"
    validated = validate_spec(
        QuerySpec(
            metric_ids=["M01"],
            period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
        ),
        make_ctx(frozenset({"online"})),
        catalog,
    )
    queries = compile_query(validated)
    assert validated.scope_column == "channel"
    assert any("channel IN" in query.sql for query in queries)


def test_scope_rules_support_multi_field_mapping_and_fail_closed() -> None:
    from aiyykf.analysis.catalog import load_catalog
    from aiyykf.core.assets import catalog_path

    catalog = load_catalog(catalog_path())
    catalog.scope_rules = (
        {
            "scope_value": "CN-EAST",
            "column": "channel",
            "field_value": "online",
            "enabled": True,
        },
        {
            "scope_value": "CN-EAST",
            "column": "branch_code",
            "field_value": "B01",
            "enabled": True,
        },
    )
    validated = validate_spec(
        QuerySpec(
            metric_ids=["M01"],
            period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
        ),
        make_ctx(frozenset({"CN-EAST"})),
        catalog,
    )
    queries = compile_query(validated)
    sql = queries[0].sql
    assert "channel IN" in sql
    assert "branch_code IN" in sql

    denied = validate_spec(
        QuerySpec(
            metric_ids=["M01"],
            period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
        ),
        make_ctx(frozenset({"CN-WEST"})),
        catalog,
    )
    assert denied.scope_denied is True
    assert "1=0" in compile_query(denied)[0].sql
