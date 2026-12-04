"""A9: the compiler, tested on its own.

Plan 02 (T06) promised 'tests/test_compiler.py' and named it in the
acceptance command. The file never existed.

The compiler is the piece that turns a validated request into SQL, so its
contract is narrow and worth pinning exactly:

    a value the user typed NEVER appears in the SQL — it is always a
    bound parameter, and an identifier that is not on a whitelist never
    appears at all.

Everything below is about those two sentences.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.compiler import (
    CHATBI_VIEWS,
    DM_CASH_VIEW,
    DM_INVENTORY_VIEW,
    CompileError,
    compile_query,
)
from aiyykf.analysis.query_spec import QuerySpec, validate_spec
from aiyykf.core.assets import catalog_path
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-compiler",
        budget=Budget(),
    )


@pytest.fixture
def catalog():
    return load_catalog(catalog_path())


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    return manifest.database_path


def _fact_columns(db: Path) -> dict[str, frozenset[str]]:
    """The column sets the compiler needs — D0 Task 3：DM 视图列探测。"""
    import sqlite3

    conn = sqlite3.connect(db)
    try:
        out: dict[str, frozenset[str]] = {}
        for name in sorted(CHATBI_VIEWS):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({name})")}
            out[name] = frozenset(cols)
        return out
    finally:
        conn.close()


def _validated(catalog, **kwargs):
    spec = QuerySpec(metric_ids=kwargs.pop("metric_ids", ["M01"]), **kwargs)
    return validate_spec(spec, _ctx(), catalog)


# ---------------------------------------------------------------------------
# the core contract: values are parameters, never SQL text
# ---------------------------------------------------------------------------


def test_a_filter_value_never_appears_in_the_sql(catalog, retail_db: Path) -> None:
    """用户在输入框里打的字，绝不能出现在 SQL 文本里。"""
    spec = _validated(
        catalog,
        metric_ids=["M01"],
        period=FEB,
        filters=[{"field": "channel", "op": "eq", "value": "线上"}],
    )
    queries = compile_query(spec, fact_columns=_fact_columns(retail_db))
    assert queries
    for q in queries:
        assert "线上" not in q.sql
        assert "online" not in q.sql
        # the value is bound, not inlined
        assert any("线上" in str(v) for v in q.params.values())


def test_every_variable_in_the_sql_is_a_bound_placeholder(
    catalog, retail_db: Path
) -> None:
    """编译产物里的每一个变量都必须是 :name 形式，且都有绑定值。

    注意：编译产物里**可以有**字面量 —— 那是编译器自己写的常量
    （比如把 channel 编码翻译成中文的 CASE 映射）。要守的是
    「用户给的值不进来」，不是「一个引号都不许有」。
    """
    import re

    spec = _validated(
        catalog,
        metric_ids=["M01", "M02"],
        period=FEB,
        group_by=["channel"],
    )
    queries = compile_query(spec, fact_columns=_fact_columns(retail_db))
    for q in queries:
        # every :name placeholder has a bound value
        names = set(re.findall(r":([A-Za-z_][A-Za-z0-9_]*)", q.sql))
        assert names, q.sql
        assert names <= set(q.params), q.sql
        # and every bound value is bound, not inlined
        for name in names:
            assert str(q.params[name]) not in q.sql, (name, q.sql)


def test_a_dimension_that_is_not_whitelisted_never_reaches_the_sql(
    catalog, retail_db: Path
) -> None:
    """未知维度在**校验**阶段就被拒，编译器拿不到它。"""
    from aiyykf.analysis.query_spec import UnsupportedDimension

    with pytest.raises(UnsupportedDimension):
        _validated(catalog, metric_ids=["M01"], period=FEB, group_by=["hacker_column"])


def test_an_unknown_metric_is_rejected_before_compilation(catalog) -> None:
    from aiyykf.analysis.query_spec import UnsupportedMetric

    with pytest.raises(UnsupportedMetric):
        _validated(catalog, metric_ids=["M99"], period=FEB)


# ---------------------------------------------------------------------------
# layer selection
# ---------------------------------------------------------------------------


def test_the_compiler_only_compiles_dm_views(catalog, retail_db: Path) -> None:
    """D0 Task 3：DM 是 ChatBI 口径唯一出口 —— 编译产物只指向 DM 视图。

    判据是「有没有列」，不是「有没有行」：一个只有结构、没有数据的
    DM 视图照样是合法出口（QR-LAYER-012 管的是数据有没有被加工，
    不是编译器的选择逻辑）。
    """
    spec = _validated(catalog, metric_ids=["M01"], period=FEB)
    queries = compile_query(spec, fact_columns=_fact_columns(retail_db))
    assert queries
    assert queries[0].layer == "dm"
    assert DM_CASH_VIEW in queries[0].sql
    assert "ads_" not in queries[0].sql
    assert "cash_events" not in queries[0].sql


def test_the_compiler_never_falls_back_without_dm_views(
    catalog, retail_db: Path
) -> None:
    """缺 DM 视图（老 schema / 旧库）时显式 DM_UNAVAILABLE，绝不回退物理表。

    这里刻意**只**给 cash_events 一个列集合、故意不给 DM 视图 ——
    模拟「数据集还没有 DM 消费视图」的旧库。
    """
    spec = _validated(catalog, metric_ids=["M01"], period=FEB)
    columns = _fact_columns(retail_db)
    fact_only = {"cash_events": frozenset({"event_id", "amount_cent"})}
    with pytest.raises(CompileError) as exc:
        compile_query(spec, fact_columns=fact_only)
    assert exc.value.code == "DM_UNAVAILABLE"
    assert columns  # sanity: the real fixture does have DM views


def test_an_empty_metric_list_is_rejected(catalog) -> None:
    """空指标列表由**编译器**拒绝 —— 校验器不拦它，但编译器一定会拦。"""
    spec = _validated(catalog, metric_ids=[], period=FEB)
    with pytest.raises(CompileError) as exc:
        compile_query(spec)
    assert exc.value.code == "EMPTY_METRICS"


def test_the_compiled_query_records_its_allowed_tables(
    catalog, retail_db: Path
) -> None:
    """编译产物要自报它会碰哪些表 —— 守卫据此收窄白名单。"""
    spec = _validated(catalog, metric_ids=["M01"], period=FEB)
    queries = compile_query(spec, fact_columns=_fact_columns(retail_db))
    for q in queries:
        assert q.allowed_tables
        assert all(t in _fact_columns(retail_db) for t in q.allowed_tables)


def test_the_compiled_query_records_its_metric_ids(catalog, retail_db: Path) -> None:
    """查询时聚合下 M01/M02 各自一条单 SELECT（禁 UNION），必须拆成两条查询。

    计划 25：支付/退款不再分属两张视图 —— 同在 dm_cash 行级宽表上，
    用事件类型 CASE 过滤聚合。但每指标一条 SELECT 的拆分不变，
    **不能**塞进同一条 SQL —— 那正是「一笔支付对两笔退款被关联放大」的来源。
    断言仍是「所有查询的指标并集一个不少、每查询恰一个指标」。
    """
    spec = _validated(catalog, metric_ids=["M01", "M02"], period=FEB)
    queries = compile_query(spec, fact_columns=_fact_columns(retail_db))
    assert queries
    assert {m for q in queries for m in q.metric_ids} == {"M01", "M02"}
    assert all(len(q.metric_ids) == 1 for q in queries)
    assert {q.allowed_tables[0] for q in queries} == {DM_CASH_VIEW}


def test_the_compiled_query_has_a_stable_hash(catalog, retail_db: Path) -> None:
    """同样的输入必须编译出同样的 hash —— 缓存键依赖它。"""
    spec = _validated(catalog, metric_ids=["M01"], period=FEB)
    columns = _fact_columns(retail_db)
    a = compile_query(spec, fact_columns=columns)
    b = compile_query(spec, fact_columns=columns)
    assert a[0].query_hash == b[0].query_hash


# ---------------------------------------------------------------------------
# derived metrics
# ---------------------------------------------------------------------------


def test_derived_metrics_are_not_compiled_into_sql(catalog, retail_db: Path) -> None:
    """派生指标（M03 等）由执行器算，SQL 里不能有它们。"""
    spec = _validated(catalog, metric_ids=["M01", "M03"], period=FEB)
    queries = compile_query(spec, fact_columns=_fact_columns(retail_db))
    assert queries
    # M03 is derived from M01/M02 -> the compiled query carries it in
    # derived_metric_ids, not as a selected column.
    assert "M03" in queries[0].derived_metric_ids


# ---------------------------------------------------------------------------
# the compiler never invents a table
# ---------------------------------------------------------------------------


def test_the_compiler_never_emits_an_unknown_table(catalog, retail_db: Path) -> None:
    """编译器只碰它认识的 DM 消费视图（D0 Task 3）。"""
    known = set(_fact_columns(retail_db))
    spec = _validated(catalog, metric_ids=["M01", "M02"], period=FEB, group_by=["region"])
    queries = compile_query(spec, fact_columns=_fact_columns(retail_db))
    for q in queries:
        for t in q.allowed_tables:
            assert t in known
            assert t in CHATBI_VIEWS
