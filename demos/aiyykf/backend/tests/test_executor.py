"""A9: the executor, tested on its own.

Plan 02 (T06) promised 'tests/test_executor.py' and named it in the
acceptance command. The file never existed.

The executor is where a query actually touches the database, so this
file pins the things that can silently go wrong there:

    * a read-only database stays read-only (mode=ro, query_only);
    * a runaway query is interrupted by the duration cap, not by luck;
    * the row cap truncates instead of returning an unbounded result;
    * a derived metric that cannot be computed is 'null', not zero;
    * a division by zero is 'null', not a crash.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.executor import (
    ExecutionError,
    _eval_derived,
    _run_one,
    cents_to_yuan,
    execute_queries,
)
from aiyykf.analysis.compiler import CompiledQuery
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}


def _ctx(budget: Budget | None = None) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-executor",
        budget=budget or Budget(),
    )


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    return manifest.database_path


def _compiled(sql: str, **kw) -> CompiledQuery:
    return CompiledQuery(
        sql=sql,
        params=kw.pop("params", {}),
        allowed_tables=kw.pop("allowed_tables", ("t",)),
        query_hash=kw.pop("query_hash", "h"),
        metric_ids=kw.pop("metric_ids", ("M01",)),
        kind=kw.pop("kind", "cash"),
        derived_metric_ids=kw.pop("derived_metric_ids", ()),
        group_by=kw.pop("group_by", ()),
        layer=kw.pop("layer", "raw"),
    )


# ---------------------------------------------------------------------------
# read-only
# ---------------------------------------------------------------------------


def test_the_database_is_opened_read_only(retail_db: Path) -> None:
    """只读连接 —— 执行器连写都不该写得进去。"""
    from aiyykf.analysis.executor import _open_readonly

    conn = _open_readonly(retail_db)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE hacker (x integer)")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# row cap
# ---------------------------------------------------------------------------


def test_the_row_cap_truncates_the_result(tmp_path: Path) -> None:
    db = tmp_path / "rows.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute("create table t (x integer)")
    conn.executemany("insert into t values (?)", [(i,) for i in range(100)])
    conn.commit()

    # 行数上限是通过 SQL 里的 :row_limit 占位符兑现的 —— 编译器一定会
    # 带上它，执行器再把「编译出来的 limit」和「预算里的 row_budget」
    # 取小的那个。
    rows = _run_one(
        conn,
        _compiled("select x from t limit :row_limit", params={"row_limit": 1000}),
        row_budget=10,
    )
    assert len(rows) == 10
    conn.close()


def test_a_row_cap_larger_than_the_data_returns_everything(tmp_path: Path) -> None:
    db = tmp_path / "rows.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute("create table t (x integer)")
    conn.executemany("insert into t values (?)", [(i,) for i in range(5)])
    conn.commit()

    rows = _run_one(
        conn,
        _compiled("select x from t limit :row_limit", params={"row_limit": 1000}),
        row_budget=1000,
    )
    assert len(rows) == 5
    conn.close()


# ---------------------------------------------------------------------------
# duration cap
# ---------------------------------------------------------------------------


def test_a_query_that_outlasts_the_duration_cap_is_interrupted(
    tmp_path: Path,
) -> None:
    db = tmp_path / "slow.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute("create table t (x integer)")
    conn.executemany("insert into t values (?)", [(i,) for i in range(300000)])
    conn.commit()

    with pytest.raises(ExecutionError) as exc:
        _run_one(conn, _compiled("select x from t"), row_budget=1000, duration_budget_seconds=0.01)
    assert exc.value.code == "BUDGET_EXCEEDED"
    conn.close()


# ---------------------------------------------------------------------------
# derived metrics
# ---------------------------------------------------------------------------


def test_a_derived_metric_is_computed_from_its_bases() -> None:
    # M03 = M01 - M02 (净额)
    assert _eval_derived("M03", {"M01": 100, "M02": 30}) == 70


def test_a_derived_metric_that_cannot_be_computed_is_none_not_zero() -> None:
    """算不出来就给 null —— 0 是一个数字，null 是「没有」。

    两者混为一谈，就会让「没有分母」看起来像「比率为零」。
    """
    # M06 = M01 / M04 — 零分母时是 None，不是 0，也不是崩溃
    assert _eval_derived("M06", {"M01": 100, "M04": 0}) is None


def test_an_unknown_derived_metric_raises() -> None:
    """派生指标必须先在 DERIVED_METRICS 里登记 —— 没登记就没有算法。"""
    with pytest.raises(KeyError):
        _eval_derived("M99", {"M01": 1})


# ---------------------------------------------------------------------------
# money display
# ---------------------------------------------------------------------------


def test_cents_become_yuan_for_display_only() -> None:
    assert cents_to_yuan(100) == 1.0
    assert cents_to_yuan(0) == 0.0
    assert cents_to_yuan(None) is None


# ---------------------------------------------------------------------------
# execute_queries: the budget and the guard
# ---------------------------------------------------------------------------


def test_too_many_queries_hit_the_sql_execution_budget(retail_db: Path) -> None:
    """SQL 执行次数超预算时要拒绝，而不是照样跑。"""
    queries = [
        _compiled("select 1 as x", query_hash=f"h{i}", metric_ids=("M01",))
        for i in range(5)
    ]
    budget = Budget(max_sql_executions_per_turn=2)
    with pytest.raises(ExecutionError) as exc:
        execute_queries(
            queries,
            _ctx(budget),
            database_path=retail_db,
            dataset_id="ds-1",
            catalog_version="v1",
            period_or_as_of=FEB,
            scope_summary="CN-ALL",
        )
    assert exc.value.code == "BUDGET_EXCEEDED"


def test_an_empty_query_list_is_rejected(retail_db: Path) -> None:
    with pytest.raises(ExecutionError) as exc:
        execute_queries(
            [],
            _ctx(),
            database_path=retail_db,
            dataset_id="ds-1",
            catalog_version="v1",
            period_or_as_of=FEB,
            scope_summary="CN-ALL",
        )
    assert exc.value.code == "EMPTY_QUERIES"


def test_a_query_that_fails_the_guard_never_reaches_the_database(
    retail_db: Path,
) -> None:
    """守卫在执行之前 —— 越界的 SQL 连 SQLite 都看不到。"""
    queries = [
        _compiled(
            "select amount_cent from sqlite_master",
            allowed_tables=("cash_events",),
            query_hash="bad",
        )
    ]
    with pytest.raises(Exception) as exc:
        execute_queries(
            queries,
            _ctx(),
            database_path=retail_db,
            dataset_id="ds-1",
            catalog_version="v1",
            period_or_as_of=FEB,
            scope_summary="CN-ALL",
        )
    assert "未授权表" in str(exc.value)


def test_an_empty_layer_table_is_reported_in_the_result(retail_db: Path) -> None:
    """分层表有列没数据时，结果必须自己承认这件事。"""
    from aiyykf.analysis.compiler import compile_query
    from aiyykf.analysis.query_spec import QuerySpec, validate_spec
    from aiyykf.core.assets import catalog_path
    from aiyykf.analysis.catalog import load_catalog

    catalog = load_catalog(catalog_path())
    spec = validate_spec(
        QuerySpec(metric_ids=["M01"], period=FEB), _ctx(), catalog=catalog
    )
    conn = sqlite3.connect(str(retail_db))
    try:
        fact_columns: dict[str, frozenset[str]] = {}
        for table in (
            "cash_events",
            "inventory_events",
            "ads_cash_metric",
            "ads_inventory_metric",
            "dwd_cash_fact",
            "dwd_inventory_fact",
        ):
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
            fact_columns[table] = frozenset(cols)
    finally:
        conn.close()

    queries = compile_query(spec, fact_columns=fact_columns)
    result = execute_queries(
        queries,
        _ctx(),
        database_path=retail_db,
        dataset_id="ds-1",
        catalog_version="v1",
        period_or_as_of=FEB,
        scope_summary="CN-ALL",
        empty_layer_tables=("ads_cash_metric",),
    )
    assert result.limitations, "分层表空的时候必须有限制说明"
    assert any("ads_cash_metric" in w for w in result.limitations)
    assert any("不等于业务为 0" in w for w in result.limitations)
