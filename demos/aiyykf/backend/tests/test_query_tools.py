"""T06 query tools: compile → read-only execute → business projection.

Oracle rule: expected totals come from test-side SQL over raw events only.
Do NOT import the compiler/executor (or generator formulas) to compute expected.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.compiler import CHATBI_VIEWS, CompileError, CompiledQuery, compile_query
from aiyykf.analysis.executor import execute_queries, query_metrics
from aiyykf.analysis.query_spec import QuerySpec, ValidationException, validate_spec
from aiyykf.core.contracts import RequestContext, project_business_result
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.fixtures import build_fixture


# ---------------------------------------------------------------------------
# independent oracle (test-side SQL only)
# ---------------------------------------------------------------------------

def independent_cash_totals(database_path: Path) -> dict[str, int]:
    """M01/M02/M03 from raw cash_events — independent of compiler/executor."""
    conn = sqlite3.connect(database_path)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT COALESCE(SUM(amount_cent), 0) FROM cash_events "
            "WHERE event_type = 'payment'"
        )
        m01 = int(cur.fetchone()[0])
        cur.execute(
            "SELECT COALESCE(SUM(amount_cent), 0) FROM cash_events "
            "WHERE event_type = 'refund'"
        )
        m02 = int(cur.fetchone()[0])
        return {"M01": m01, "M02": m02, "M03": m01 - m02}
    finally:
        conn.close()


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
        trace_id="t-query-1",
        budget=Budget(),
    )


@pytest.fixture
def toy_db(tmp_path) -> Path:
    manifest = build_fixture("toy-lifecycle-v1", tmp_path)
    return manifest.database_path


def _period_spec(metric_ids, start="2026-02-01", end="2026-03-01", **kw) -> QuerySpec:
    return QuerySpec(
        metric_ids=metric_ids,
        period={"start": start, "end": end, "tz": "Asia/Shanghai"},
        **kw,
    )


# ---------------------------------------------------------------------------
# independent oracle alignment
# ---------------------------------------------------------------------------

def test_oracle_toy_cash_m01_m02_m03(toy_db: Path) -> None:
    expected = independent_cash_totals(toy_db)
    # hand-checked toy-lifecycle-v1 constants (cents)
    assert expected == {"M01": 30000, "M02": 10000, "M03": 20000}


def test_query_metrics_matches_independent_oracle(toy_db, ctx, catalog) -> None:
    expected = independent_cash_totals(toy_db)
    result = query_metrics(
        _period_spec(["M01", "M02", "M03"]),
        ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    assert result.totals["M01"] == expected["M01"] == 30000
    assert result.totals["M02"] == expected["M02"] == 10000
    assert result.totals["M03"] == expected["M03"] == 20000
    # integer cents, not yuan floats
    assert isinstance(result.totals["M01"], int)


# ---------------------------------------------------------------------------
# success path: AnalysisResult shape
# ---------------------------------------------------------------------------

def test_query_metrics_success_toy_fields(toy_db, ctx, catalog) -> None:
    result = query_metrics(
        _period_spec(["M01", "M02", "M03"]),
        ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    assert result.result_id
    assert result.query_hash
    assert result.dataset_id == "toy-lifecycle-v1"
    assert result.catalog_version == catalog.version
    assert "CN-ALL" in result.scope_summary
    # 2026-10-24 scope 语义：CN-ALL 为全局范围，不加 region 过滤
    assert "enforced" not in result.scope_summary or "IN [" in result.scope_summary
    assert result.status == "completed"
    assert result.totals["M01"] == 30000
    assert result.period_or_as_of["start"] == "2026-02-01"
    assert result.period_or_as_of["end"] == "2026-03-01"


def test_period_left_closed_right_open(toy_db, ctx, catalog) -> None:
    # payment at 2026-02-05T12:05:00; refund at 2026-02-08T12:10:00
    only_feb5 = query_metrics(
        _period_spec(["M01"], start="2026-02-05", end="2026-02-06"),
        ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    assert only_feb5.totals["M01"] == 30000

    # end boundary is exclusive: [2026-02-05, 2026-02-05) is empty
    empty_same_day = query_metrics(
        _period_spec(["M01"], start="2026-02-05", end="2026-02-05"),
        ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    assert empty_same_day.totals["M01"] == 0

    # refund is on refund axis, not filtered by payment period alone
    refund_only = query_metrics(
        _period_spec(["M02"], start="2026-02-08", end="2026-02-09"),
        ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    assert refund_only.totals["M02"] == 10000


# ---------------------------------------------------------------------------
# no data vs actual zero
# ---------------------------------------------------------------------------

def test_query_metrics_no_data(toy_db, ctx, catalog) -> None:
    result = query_metrics(
        _period_spec(["M01", "M02"], start="2026-03-01", end="2026-04-01"),
        ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    assert result.status == "no_data"
    assert result.totals["M01"] == 0
    assert result.rows == []


# ---------------------------------------------------------------------------
# illegal spec rejected
# ---------------------------------------------------------------------------

def test_illegal_spec_unknown_metric_rejected(toy_db, ctx, catalog) -> None:
    with pytest.raises(ValidationException):
        query_metrics(
            _period_spec(["M99"]),
            ctx,
            database_path=toy_db,
            dataset_id="toy-lifecycle-v1",
            catalog=catalog,
        )


def test_illegal_spec_injection_field_rejected(toy_db, ctx, catalog) -> None:
    spec = QuerySpec(
        metric_ids=["M01"],
        period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
        filters=[{"field": "1=1; DROP TABLE cash_events;--", "op": "eq", "value": "x"}],
    )
    with pytest.raises(ValidationException):
        query_metrics(
            spec,
            ctx,
            database_path=toy_db,
            dataset_id="toy-lifecycle-v1",
            catalog=catalog,
        )


def test_compile_binds_injection_value_as_parameter(toy_db, ctx, catalog) -> None:
    # value is always a bound parameter — SQL metacharacters must not become SQL
    validated = validate_spec(
        _period_spec(
            ["M08"],
            filters=[{"field": "sku", "op": "eq", "value": "x' OR '1'='1"}],
        ),
        ctx,
        catalog=catalog,
    )
    queries = compile_query(validated)
    assert queries
    for q in queries:
        assert "OR '1'='1'" not in q.sql
        assert "DROP" not in q.sql.upper()
        assert "x' OR '1'='1" not in q.sql
        # parameterized placeholders only
        assert ":" in q.sql
        assert any("x' OR '1'='1" in str(v) for v in q.params.values())


def test_compile_accepts_v2_dims_and_rejects_missing_fact_columns(toy_db, ctx, catalog) -> None:
    # schema v2（2026-10-24 维度表扩充）：cash 有 store_code/branch_code/sku_code，
    # 编译器映射这些维度；未探测 fact_columns 时直接编译通过。
    validated = validate_spec(
        _period_spec(["M01"], filters=[{"field": "channel", "op": "eq", "value": "online"}]),
        ctx,
        catalog=catalog,
    )
    compiled = compile_query(validated)
    assert compiled
    assert any("channel" in q.sql for q in compiled)

    # toy 库实际无 store_code 列 → 执行器探测 fact_columns 后编译期拒绝（400 契约）
    unmapped = validate_spec(
        _period_spec(["M01"], filters=[{"field": "store", "op": "eq", "value": "LOC-C"}]),
        ctx,
        catalog=catalog,
    )
    toy_cols = {"cash_events": frozenset({"event_id", "event_type", "amount_cent", "occurred_at", "source_ref", "region_code", "channel"})}
    with pytest.raises(CompileError):
        compile_query(unmapped, fact_columns=toy_cols)


def test_compile_rejects_unknown_metric_not_in_schema(toy_db, ctx, catalog) -> None:
    # M05 needs customer_id which the simplified schema does not carry
    validated = validate_spec(
        _period_spec(["M05"]),
        ctx,
        catalog=catalog,
    )
    with pytest.raises(CompileError):
        compile_query(validated)


# ---------------------------------------------------------------------------
# compiled SQL is controlled, read-only, parameterized
# ---------------------------------------------------------------------------

def test_compiled_sql_is_select_only_with_whitelist(toy_db, ctx, catalog) -> None:
    validated = validate_spec(_period_spec(["M01", "M02"]), ctx, catalog=catalog)
    queries = compile_query(validated)
    assert queries, "expected at least one compiled query"
    for q in queries:
        assert isinstance(q, CompiledQuery)
        sql = q.sql.strip().upper()
        assert sql.startswith("SELECT") or sql.startswith("WITH")
        assert "ATTACH" not in sql
        assert "PRAGMA" not in sql
        assert "INSERT" not in sql
        assert "UPDATE" not in sql
        assert "DELETE" not in sql
        # D0 Task 3：ChatBI 编译产物只允许已发布 DM 消费视图
        assert set(q.allowed_tables) <= CHATBI_VIEWS
        assert q.query_hash


# ---------------------------------------------------------------------------
# business projection must not leak SQL
# ---------------------------------------------------------------------------

def test_business_projection_excludes_sql(toy_db, ctx, catalog) -> None:
    result = query_metrics(
        _period_spec(["M01", "M03"]),
        ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    projected = project_business_result(result, ctx.identity)
    assert "compiled_sql" not in projected
    assert "sql_params" not in projected
    assert "system_prompt" not in projected
    # still carries the business fields required by contract
    for key in (
        "result_id",
        "totals",
        "rows",
        "query_hash",
        "dataset_id",
        "catalog_version",
        "scope_summary",
    ):
        assert key in projected
    # raw result may hold internal sql for ops, projection strips it
    assert result.compiled_sql is None or isinstance(result.compiled_sql, str)


def test_execute_queries_returns_analysis_result(toy_db, ctx, catalog) -> None:
    validated = validate_spec(_period_spec(["M01", "M02", "M03"]), ctx, catalog=catalog)
    queries = compile_query(validated)
    result = execute_queries(
        queries,
        ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog_version=validated.catalog_version,
        period_or_as_of=validated.period or {},
        scope_summary="CN-EAST",
        metric_names={"M01": "支付成功金额", "M02": "成功退款金额", "M03": "期间净收款"},
    )
    assert result.totals["M03"] == 20000
    assert result.result_id


# --- find_metric_periods (2026-10-23): reverse value→period lookup ----------
# Motivation: holdout-002 (「M03 20000 分对应哪个会计期间？」) burned the whole
# tool budget on blind window probing. The agent needs a bounded tool that
# answers reverse lookups in ONE call.


def _reverse_ctx(
    capabilities: frozenset = frozenset({"run_analysis"}),
) -> tuple[RequestContext, Path]:
    import tempfile

    tmp = Path(tempfile.mkdtemp())
    db = build_fixture("toy-lifecycle-v1", tmp).database_path
    ident = Identity(
        user_id="ops_east",
        capabilities=capabilities,
        data_scopes=frozenset({"CN-ALL"}),
    )
    c = RequestContext(identity=ident, release_id=None, trace_id="t", budget=Budget())
    return c, db


def test_find_metric_periods_matches_feb_for_m03_20000() -> None:
    from aiyykf.analysis.tools import make_find_metric_periods_tool

    ctx, db = _reverse_ctx()
    tool = make_find_metric_periods_tool(ctx=ctx, database_path=db, dataset_id="toy")
    out = tool(metric_id="M03", target_cents=20000)
    assert out["status"] == "ok", out
    assert out["months_scanned"] >= 1
    assert [(m["month"], m["value_cents"]) for m in out["matches"]] == [
        ("2026-02", 20000)
    ], out["matches"]


def test_find_metric_periods_tolerance_and_no_match() -> None:
    from aiyykf.analysis.tools import make_find_metric_periods_tool

    ctx, db = _reverse_ctx()
    tool = make_find_metric_periods_tool(ctx=ctx, database_path=db, dataset_id="toy")
    near = tool(metric_id="M03", target_cents=19999, tolerance_cents=1)
    assert [(m["month"]) for m in near["matches"]] == ["2026-02"]
    none = tool(metric_id="M03", target_cents=999999)
    assert none["matches"] == []


def test_find_metric_periods_rejects_unknown_metric_as_error_dict() -> None:
    from aiyykf.analysis.tools import make_find_metric_periods_tool

    ctx, db = _reverse_ctx()
    tool = make_find_metric_periods_tool(ctx=ctx, database_path=db, dataset_id="toy")
    out = tool(metric_id="M99", target_cents=1)
    assert out["status"] == "error"
    assert out["error_code"] == "UNSUPPORTED_METRIC"


def test_find_metric_periods_requires_capability() -> None:
    from aiyykf.analysis.tools import make_find_metric_periods_tool

    ctx, db = _reverse_ctx(capabilities=frozenset())
    tool = make_find_metric_periods_tool(ctx=ctx, database_path=db, dataset_id="toy")
    with pytest.raises(RuntimeError, match="ACCESS_DENIED"):
        tool(metric_id="M03", target_cents=20000)


def test_register_analysis_tools_includes_reverse_lookup() -> None:
    from aiyykf.agents.registry import ToolRegistry
    from aiyykf.analysis.tools import register_analysis_tools

    ctx, db = _reverse_ctx()
    registry = ToolRegistry()
    register_analysis_tools(registry, ctx=ctx, database_path=db, dataset_id="toy")
    names = [t["name"] for t in registry.schemas()]
    assert "find_metric_periods" in names
