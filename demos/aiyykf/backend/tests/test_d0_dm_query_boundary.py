"""D0 Task 3：ChatBI 数据库执行入口只允许经授权的已发布 DM 视图。

验收锚点（对应 18-D0 计划 Task 3）：

- 主问数（query_metrics）的每条实际 CompiledQuery 用 SQLGlot AST 收集表名，
  非空且全部属于已发布 DM 视图（dm_*）；不出现 ADS/DWD/DIM/原始物理表。
- 现金的支付/退款分别落在 dm_payment_daily 与 dm_refund_daily；
  M03=支付−退款由程序派生，SQL 里不伪造第三份事实。
- 库存 flow 走 dm_inventory_metric，快照只引用 dm_inventory_snapshot_events；
  record_refs / get_records 下钻只读 dm_cash_records。
- 调用方递入指向物理表的 CompiledQuery（即使 allowed_tables 自己放宽）
  在 execute_queries 公共执行点被拒绝 —— caller 不能放宽白名单。
- 旧库缺 DM：显式 DM_UNAVAILABLE，绝不在 ChatBI 请求中回退物理表。
- 通用 guard_sql/guard_compiled 语义保留（内部测试/管理流程用）；
  guard_chatbi_compiled 在公共执行点强制 DM 集合与 caller 列表交集。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.compiler import (
    CompileError,
    CompiledQuery,
    compile_query,
    compile_record_ref_query,
)
from aiyykf.analysis.executor import ExecutionError, execute_queries, query_metrics
from aiyykf.analysis.query_spec import QuerySpec, validate_spec
from aiyykf.analysis.sql_guard import guard_sql
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.dm_views import DM_CASH_VIEWS, DM_INVENTORY_VIEWS, DM_RECORD_VIEWS
from aiyykf.data.fixtures import build_fixture
from aiyykf.data.generator import GeneratorConfig, generate

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}

DM_VIEWS = frozenset(DM_CASH_VIEWS + DM_INVENTORY_VIEWS + DM_RECORD_VIEWS)


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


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
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-dm-boundary",
        budget=Budget(),
    )


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    return manifest.database_path


@pytest.fixture
def toy_db(tmp_path: Path) -> Path:
    manifest = build_fixture("toy-lifecycle-v1", tmp_path)
    return manifest.database_path


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _ast_tables(sql: str) -> set[str]:
    """SQLGlot AST 里所有表名 —— 判据是解析出的 Table 节点，不是字符串包含。"""
    import sqlglot
    from sqlglot import exp

    names: set[str] = set()
    for stmt in sqlglot.parse(sql, read="sqlite"):
        if stmt is None:
            continue
        for table in stmt.find_all(exp.Table):
            names.add(table.name)
    return names


def _dm_view_columns(db: Path) -> dict[str, frozenset[str]]:
    """探测 DM 视图的真实列（PRAGMA 对视图同样有效）。"""
    out: dict[str, frozenset[str]] = {}
    conn = sqlite3.connect(db)
    try:
        for view in sorted(DM_VIEWS):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({view})")}
            out[view] = frozenset(cols)
    finally:
        conn.close()
    return out


def _validated(metric_ids, catalog, **kw):
    if "as_of" in kw:
        spec = QuerySpec(metric_ids=metric_ids, **kw)
    else:
        spec = QuerySpec(metric_ids=metric_ids, period=FEB, **kw)
    return validate_spec(spec, RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-dm-boundary",
        budget=Budget(),
    ), catalog=catalog)


def _compiled_queries(retail_db: Path, catalog, metric_ids, **kw):
    validated = _validated(metric_ids, catalog, **kw)
    return compile_query(validated, fact_columns=_dm_view_columns(retail_db))


# ---------------------------------------------------------------------------
# Step 1 样例：主问数只编译 DM；旧库缺 DM 绝不回退
# ---------------------------------------------------------------------------


def test_query_compiles_only_dm(retail_db, ctx, catalog):
    spec = QuerySpec(metric_ids=["M01", "M02", "M03"],
                     period={"start": "2026-02-01", "end": "2026-03-01",
                             "tz": "Asia/Shanghai"})
    result = query_metrics(spec, ctx, database_path=retail_db, dataset_id="retail", catalog=catalog)
    assert result.status in {"completed", "no_data"}
    assert result.compiled_sql is not None
    assert "dm_payment_daily" in result.compiled_sql.lower()
    assert "dm_refund_daily" in result.compiled_sql.lower()
    tables = _ast_tables(result.compiled_sql)
    assert tables, "AST 未收集到表名"
    assert tables <= DM_VIEWS, tables


def test_old_dataset_never_falls_back_to_fact(retail_db, tmp_path, ctx, catalog):
    # 将零售库复制到隔离候选，剥离视图，活动库完全不动。
    legacy = tmp_path / "legacy.sqlite"
    with sqlite3.connect(retail_db) as src, sqlite3.connect(legacy) as dst:
        src.backup(dst)
    with sqlite3.connect(legacy) as db:
        db.execute("DROP VIEW dm_payment_daily")
    spec = QuerySpec(metric_ids=["M01"],
                     period={"start": "2026-02-01", "end": "2026-03-01",
                             "tz": "Asia/Shanghai"})
    with pytest.raises((CompileError, ExecutionError)) as exc:
        query_metrics(spec, ctx, database_path=legacy, dataset_id="legacy", catalog=catalog)
    assert exc.value.code == "DM_UNAVAILABLE"
    # 活动库完全不动
    with sqlite3.connect(retail_db) as db:
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='view'")}
    assert "dm_payment_daily" in names


# ---------------------------------------------------------------------------
# 每条实际 CompiledQuery：AST 表名非空且全属已发布 DM 视图
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "metric_ids,kwargs,expected_view",
    [
        (["M01"], {}, "dm_payment_daily"),
        (["M02"], {}, "dm_refund_daily"),
        (["M01", "M02", "M03"], {}, None),
        (["M08"], {}, "dm_inventory_metric"),
        (["M14"], {"as_of": "2026-02-28"}, "dm_inventory_snapshot_events"),
        (["M01"], {"group_by": ["channel"]}, "dm_payment_daily"),
    ],
)
def test_every_compiled_query_reads_only_dm_views(
    retail_db, catalog, metric_ids, kwargs, expected_view
):
    queries = _compiled_queries(retail_db, catalog, metric_ids, **kwargs)
    assert queries, "编译结果为空"
    seen: set[str] = set()
    for query in queries:
        assert query.layer == "dm", query.layer
        tables = _ast_tables(query.sql)
        assert tables, query.sql
        assert tables <= DM_VIEWS, (tables, query.sql)
        seen |= tables
    if expected_view is not None:
        assert expected_view in seen


def test_record_ref_query_reads_only_dm_cash_records(retail_db, catalog):
    validated = _validated(["M01"], catalog)
    ref = compile_record_ref_query(validated, fact_columns=_dm_view_columns(retail_db))
    assert ref is not None
    tables = _ast_tables(ref.sql)
    assert tables == {"dm_cash_records"}, (tables, ref.sql)


def test_derived_m03_is_computed_in_program_not_sql(retail_db, ctx, catalog):
    result = query_metrics(
        QuerySpec(metric_ids=["M01", "M02", "M03"], period=FEB),
        ctx,
        database_path=retail_db,
        dataset_id="retail",
        catalog=catalog,
    )
    # M03 仍是程序算：支付 − 退款，SQL 里没有第三份事实
    assert result.totals["M03"] == result.totals["M01"] - result.totals["M02"]
    assert "M03" not in result.compiled_sql
    assert _ast_tables(result.compiled_sql) <= DM_VIEWS


def test_inventory_queries_stay_on_dm_views(retail_db, catalog):
    flow = _compiled_queries(retail_db, catalog, ["M08"])
    assert all("dm_inventory_metric" in q.sql for q in flow)
    snap = _compiled_queries(retail_db, catalog, ["M14"], as_of="2026-02-28")
    assert all("dm_inventory_snapshot_events" in q.sql for q in snap)
    for query in flow + snap:
        assert _ast_tables(query.sql) <= DM_VIEWS, query.sql


# ---------------------------------------------------------------------------
# 物理 CompiledQuery 在公共执行点被拒；caller 不能放宽
# ---------------------------------------------------------------------------


def _physical_query() -> CompiledQuery:
    return CompiledQuery(
        sql="SELECT metric_value FROM ads_cash_metric",
        params={},
        allowed_tables=("ads_cash_metric",),
        query_hash="physical",
        metric_ids=("M01",),
        kind="cash",
    )


def test_execute_queries_rejects_physical_compiled_query(retail_db, ctx):
    with pytest.raises((CompileError, ExecutionError)) as exc:
        execute_queries(
            [_physical_query()],
            ctx,
            database_path=retail_db,
            dataset_id="retail",
            catalog_version="v1",
            period_or_as_of=FEB,
            scope_summary="CN-ALL",
        )
    assert exc.value.code in {"SQL_GUARD", "DM_UNAVAILABLE"}, exc.value.code


def test_guard_chatbi_compiled_rejects_caller_widening():
    from aiyykf.analysis.sql_guard import guard_chatbi_compiled

    # caller 白名单只能收窄 DM 集合，不能把物理表放进来
    with pytest.raises(CompileError):
        guard_chatbi_compiled(
            "SELECT metric_value FROM ads_cash_metric",
            {},
            ("ads_cash_metric", "dm_payment_daily"),
        )
    with pytest.raises(CompileError):
        guard_chatbi_compiled(
            "SELECT metric_value FROM dm_refund_daily",
            {},
            ("dm_payment_daily",),
        )
    # 合法 DM 视图 + caller 交集内 → 通过
    guard_chatbi_compiled(
        "SELECT metric_value FROM dm_payment_daily WHERE metric_id = :m0",
        {"m0": "M01"},
        ("dm_payment_daily",),
    )


def test_general_guard_keeps_legacy_semantics_for_internal_use():
    """通用守卫语义不变：内部测试/管理流程仍可用物理表白名单。"""
    guard_sql("SELECT amount_cent FROM cash_events")


# ---------------------------------------------------------------------------
# 旧 toy/legacy 缺 DM：显式 DM_UNAVAILABLE，无物理回退
# ---------------------------------------------------------------------------


def test_legacy_toy_without_dm_is_dm_unavailable(toy_db, tmp_path, ctx, catalog):
    legacy = tmp_path / "legacy-toy.sqlite"
    with sqlite3.connect(toy_db) as src, sqlite3.connect(legacy) as dst:
        src.backup(dst)
    with sqlite3.connect(legacy) as db:
        for view in sorted(DM_VIEWS):
            db.execute(f"DROP VIEW IF EXISTS {view}")
        for table in ("ads_cash_metric", "ads_inventory_metric",
                      "dwd_cash_fact", "dwd_inventory_fact"):
            db.execute(f"DROP TABLE IF EXISTS {table}")
        db.commit()
    with pytest.raises((CompileError, ExecutionError)) as exc:
        query_metrics(
            QuerySpec(metric_ids=["M01"], period=FEB),
            ctx,
            database_path=legacy,
            dataset_id="legacy-toy",
            catalog=catalog,
        )
    assert exc.value.code == "DM_UNAVAILABLE"


def test_unprocessed_ads_reports_limitation_not_silent_zero(retail_db, tmp_path, ctx, catalog):
    """视图在但没加工：结果必须自己承认，不得当 0 业务或回退物理表。"""
    isolated = tmp_path / "unprocessed.sqlite"
    with sqlite3.connect(retail_db) as src, sqlite3.connect(isolated) as dst:
        src.backup(dst)
    with sqlite3.connect(isolated) as db:
        db.execute("DELETE FROM ads_cash_metric")
        db.commit()
    result = query_metrics(
        QuerySpec(metric_ids=["M01"], period=FEB),
        ctx,
        database_path=isolated,
        dataset_id="unprocessed",
        catalog=catalog,
    )
    assert result.totals.get("M01") in (0, None)
    joined = " | ".join(result.limitations)
    assert "不等于业务为 0" in joined or "未加工" in joined


# ---------------------------------------------------------------------------
# get_records 下钻：只读 dm_cash_records
# ---------------------------------------------------------------------------


def test_records_table_is_dm_cash_records_only(retail_db, tmp_path, toy_db):
    from aiyykf.analysis.compare import _records_table

    assert _records_table(retail_db) == "dm_cash_records"
    # 旧库缺 DM 也不允许回落物理表
    legacy = tmp_path / "legacy-rec.sqlite"
    with sqlite3.connect(toy_db) as src, sqlite3.connect(legacy) as dst:
        src.backup(dst)
    with sqlite3.connect(legacy) as db:
        db.execute("DROP VIEW dm_cash_records")
        db.commit()
    assert _records_table(legacy) == "dm_cash_records"


def test_get_records_returns_explicit_dm_unavailable_without_dm(retail_db, tmp_path, ctx):
    from aiyykf.analysis.compare import make_get_records_tool
    from aiyykf.core.contracts import AnalysisResult

    legacy = tmp_path / "legacy-getrec.sqlite"
    with sqlite3.connect(retail_db) as src, sqlite3.connect(legacy) as dst:
        src.backup(dst)
    with sqlite3.connect(legacy) as db:
        db.execute("DROP VIEW dm_cash_records")
        db.commit()

    result = AnalysisResult(
        result_id="res-test",
        run_id=ctx.trace_id,
        query_hash="h",
        dataset_id="legacy",
        catalog_version="v1",
        metric_definitions={},
        rows=[],
        totals={},
        period_or_as_of=FEB,
        scope_summary="CN-ALL",
        data_cutoff="2026-11-09T00:00:00+00:00",
        status="completed",
        limitations=[],
        record_refs=["cash-0001"],
    )
    tool = make_get_records_tool(ctx=ctx, database_path=legacy, results={"res-test": result})
    out = tool(result_id="res-test")
    assert out.get("code") == "DM_UNAVAILABLE" or "DM_UNAVAILABLE" in str(out.get("note", ""))
    assert out.get("records", []) == []
