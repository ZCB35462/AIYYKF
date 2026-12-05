"""M1 S01 语义注册测试 —— DM 行级视图上的可运营语义绑定（计划 25 重钉）。

Global Constraints（20 计划）：只有已发布 DM 视图是查询来源；语义注册不创建
第二条自由 SQL 路由；金额整数分、退款从自己的来源独立聚合；无源/冲突/无权
与真实 0 分开；不为 21 个指标造假配置。

计划 25：绑定 source_view=dm_cash（行级视图）、source_column=amount_cent；
MetricBinding.agg_sql / .excludes_where 从指标目录 computation / excludes_rules
渲染（查询时聚合的口径真源）。

独立期望：下面的 EXPECTED 表按 metrics-v1.yaml / data-products-v1.yaml /
schema.sql DM 段手工推导，不从被测代码反推。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.semantic_registry import (
    SUPPORTED_OPERATORS,
    SemanticRegistryError,
    load_semantic_model,
)
from aiyykf.core.assets import catalog_path
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget

ASSETS = Path(__file__).resolve().parents[2] / "assets"


def _ctx(*, scopes: tuple[str, ...] = ("CN-ALL",), caps: frozenset[str] | None = None):
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=caps if caps is not None else frozenset({"run_analysis"}),
            data_scopes=frozenset(scopes),
        ),
        release_id="rel-1",
        trace_id="t-s01",
        budget=Budget(),
    )


def _release(state: str | None = "active"):
    return SimpleNamespace(state=state) if state is not None else None


def _model(tmp_path: Path, yaml_text: str):
    path = tmp_path / "semantic-model-test.yaml"
    path.write_text(yaml_text, encoding="utf-8")
    return load_semantic_model(path)


# 独立期望：来自指标目录/数据产品卡/schema.sql DM 段的手工推导
# （计划 25：source_view=dm_cash 行级视图、source_column=amount_cent；
#   agg_sql 从指标目录 computation 渲染、excludes_where 从 excludes_rules 渲染）。
EXPECTED = {
    "M01": {
        "source_view": "dm_cash",
        "source_column": "amount_cent",
        "operator": "sum",
        "unit": "cent",
        "time_axis": "payment",
        "supported_dimensions": ("date", "region", "channel", "branch", "store", "sku"),
        "caliber_version": "1.0.0",
        "effective_range": ("1970-01-01", None),
        "agg_sql": (
            "COALESCE(SUM(CASE WHEN event_type IN ('payment') "
            "THEN amount_cent ELSE 0 END), 0)"
        ),
        "excludes_where": "source_ref NOT LIKE 'test-%'",
    },
    "M02": {
        "source_view": "dm_cash",
        "source_column": "amount_cent",
        "operator": "sum",
        "unit": "cent",
        "time_axis": "refund",
        "supported_dimensions": ("date", "region", "channel", "branch", "store", "sku"),
        "caliber_version": "2.0.0",
        "effective_range": ("2026-02-01", None),
        "agg_sql": (
            "COALESCE(SUM(CASE WHEN event_type IN ('refund') "
            "THEN amount_cent ELSE 0 END), 0)"
        ),
        "excludes_where": "source_ref NOT LIKE 'test-%'",
    },
    "M03": {
        "source_view": None,
        "source_column": None,
        "operator": "derived_subtract",
        "unit": "cent",
        "time_axis": "payment",
        "supported_dimensions": ("date", "region", "channel", "branch", "store", "sku"),
        "caliber_version": "2.0.0",
        "effective_range": ("2026-02-01", None),
        "agg_sql": "",
        "excludes_where": "",
    },
}


# ---------------------------------------------------------------------------
# 正向：M01/M02/M03 + 日期/地区/渠道 + 金额整数分（独立期望）
# ---------------------------------------------------------------------------


def test_registers_exactly_the_safely_queryable_metrics() -> None:
    model = load_semantic_model()
    # 只登记两张现金 DM 已能安全查询的指标 —— 不为 21 个指标造假配置
    assert set(model.metric_bindings) == {"M01", "M02", "M03", "M04", "M06"}
    assert "M05" not in model.metric_bindings  # 去重人数缺稳定实体键，不注册


def test_bindings_match_independent_expectations() -> None:
    model = load_semantic_model()
    for mid, expected in EXPECTED.items():
        b = model.metric_bindings[mid]
        for key, value in expected.items():
            assert getattr(b, key) == value, (mid, key, getattr(b, key), value)
        assert b.grain == "business_date × region × channel × branch × store × sku"
    # M03：退款从自己的来源独立聚合后相减（derived_subtract），DM 不伪造第三份事实
    m03 = model.metric_bindings["M03"]
    assert m03.bases == ("M01", "M02")
    assert m03.source_view is None and m03.source_column is None
    m04 = model.metric_bindings["M04"]
    assert m04.operator == "distinct_by_key"
    assert m04.source_view == "dm_cash" and m04.source_column == "source_ref"
    assert m04.entity_key == "source_ref"
    m06 = model.metric_bindings["M06"]
    assert m06.operator == "derived_divide"
    assert m06.bases == ("M01", "M04")
    assert m06.source_view is None and m06.source_column is None
    assert m06.unit == "cent"
    # 金额整数分：三个指标的存储单位都是 cent
    assert all(model.metric_bindings[m].unit == "cent" for m in EXPECTED)


def test_declares_cash_dimensions() -> None:
    model = load_semantic_model()
    assert set(model.dimensions) == {"date", "region", "channel", "branch", "store", "sku"}
    assert model.dimensions["date"].column == "business_date"
    assert model.dimensions["region"].column == "region_code"
    assert model.dimensions["channel"].column == "channel"
    assert model.dimensions["branch"].column == "branch_code"
    assert model.dimensions["store"].column == "store_code"
    assert model.dimensions["sku"].column == "sku_code"
    for b in model.metric_bindings.values():
        assert set(b.supported_dimensions) == {
            "date", "region", "channel", "branch", "store", "sku"
        }


def test_lookup_returns_published_and_authorized_binding() -> None:
    model = load_semantic_model()
    binding = model.lookup("M01", _ctx(), _release())
    assert binding is model.metric_bindings["M01"]
    assert model.lookup("M03", _ctx(), _release()) is not None


# ---------------------------------------------------------------------------
# 拒绝：来源列不存在 / 非 DM·未发布 / 未支持算子 / 字段漂移
# ---------------------------------------------------------------------------


def test_rejects_source_column_missing(tmp_path: Path) -> None:
    model_yaml = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M01
    source_view: dm_cash
    source_column: metric_value
    operator: sum
    supported_dimensions: [date]
"""
    with pytest.raises(SemanticRegistryError) as exc:
        _model(tmp_path, model_yaml)
    assert exc.value.code == "SOURCE_COLUMN_MISSING"


def test_rejects_non_dm_or_unpublished_source(tmp_path: Path) -> None:
    # 非 DM：物理表不是合法来源
    physical = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [ads_cash_metric]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M01
    source_view: ads_cash_metric
    source_column: amount_cent
    operator: sum
    supported_dimensions: [date]
"""
    with pytest.raises(SemanticRegistryError) as exc:
        _model(tmp_path, physical)
    assert exc.value.code == "NON_DM_SOURCE"

    # 未发布：M08 的权威来源是 dm_inventory，挂到 dm_cash 上没有产品卡发布它
    unpublished = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M08
    source_view: dm_cash
    source_column: amount_cent
    operator: sum
    supported_dimensions: [date]
"""
    with pytest.raises(SemanticRegistryError) as exc2:
        _model(tmp_path, unpublished)
    assert exc2.value.code == "NOT_PUBLISHED"


def test_rejects_unsupported_operator(tmp_path: Path) -> None:
    model_yaml = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M01
    source_view: dm_cash
    source_column: amount_cent
    operator: free_sql
    supported_dimensions: [date]
"""
    with pytest.raises(SemanticRegistryError) as exc:
        _model(tmp_path, model_yaml)
    assert exc.value.code == "UNSUPPORTED_OPERATOR"
    assert "free_sql" not in SUPPORTED_OPERATORS


def test_rejects_free_formula_binding(tmp_path: Path) -> None:
    """YAML 自由公式不执行也不默许 —— 声明了就拒绝。"""
    model_yaml = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M01
    source_view: dm_cash
    source_column: amount_cent
    operator: sum
    supported_dimensions: [date]
    formula: "SUM(amount_cent) / 100"
"""
    with pytest.raises(SemanticRegistryError) as exc:
        _model(tmp_path, model_yaml)
    assert exc.value.code == "INVALID_BINDING"


def test_rejects_field_drift_against_catalog(tmp_path: Path) -> None:
    """声明的单位/时间轴与目录权威定义漂移 → 拒绝。"""
    model_yaml = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M01
    source_view: dm_cash
    source_column: amount_cent
    operator: sum
    supported_dimensions: [date]
    unit: 件
"""
    with pytest.raises(SemanticRegistryError) as exc:
        _model(tmp_path, model_yaml)
    assert exc.value.code == "FIELD_DRIFT"


# ---------------------------------------------------------------------------
# 拒绝：无授权 / 重复权威来源 / 去重人数缺稳定实体键
# ---------------------------------------------------------------------------


def test_lookup_refuses_unauthorized_or_unpublished() -> None:
    model = load_semantic_model()
    # 无授权：空数据范围
    assert model.lookup("M01", _ctx(scopes=()), _release()) is None
    # 无授权：缺 run_analysis 能力
    assert (
        model.lookup("M01", _ctx(caps=frozenset({"view_history"})), _release()) is None
    )
    # 未发布：没有活动 release 或 release 非 active
    assert model.lookup("M01", _ctx(), None) is None
    assert model.lookup("M01", _ctx(), _release("rolled_back")) is None


def test_rejects_duplicate_authoritative_source(tmp_path: Path) -> None:
    model_yaml = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M01
    source_view: dm_cash
    source_column: amount_cent
    operator: sum
    supported_dimensions: [date]
  - metric_id: M01
    source_view: dm_cash
    source_column: amount_cent
    operator: sum
    supported_dimensions: [date]
"""
    with pytest.raises(SemanticRegistryError) as exc:
        _model(tmp_path, model_yaml)
    assert exc.value.code == "DUPLICATE_AUTHORITATIVE_SOURCE"


def test_rejects_distinct_people_without_stable_entity_key(tmp_path: Path) -> None:
    """去重人数（distinct_by_key）缺稳定实体键 → 拒绝；实体键不在视图列里也拒绝。"""
    no_key = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M05
    source_view: dm_cash
    source_column: amount_cent
    operator: distinct_by_key
    supported_dimensions: [date]
"""
    with pytest.raises(SemanticRegistryError) as exc:
        _model(tmp_path, no_key)
    assert exc.value.code == "DISTINCT_REQUIRES_ENTITY_KEY"

    ghost_key = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M05
    source_view: dm_cash
    source_column: amount_cent
    operator: distinct_by_key
    entity_key: customer_id
    supported_dimensions: [date]
"""
    with pytest.raises(SemanticRegistryError) as exc2:
        _model(tmp_path, ghost_key)
    assert exc2.value.code == "DISTINCT_REQUIRES_ENTITY_KEY"


# ---------------------------------------------------------------------------
# 门禁：派生绑定约束 + 同型指标只改注册文件（无硬编码 ID）
# ---------------------------------------------------------------------------


def test_derived_subtract_needs_bases_and_no_source(tmp_path: Path) -> None:
    no_bases = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M03
    operator: derived_subtract
    supported_dimensions: [date]
"""
    with pytest.raises(SemanticRegistryError) as exc:
        _model(tmp_path, no_bases)
    assert exc.value.code == "INVALID_BINDING"

    with_source = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M01
    source_view: dm_cash
    source_column: amount_cent
    operator: sum
    supported_dimensions: [date]
  - metric_id: M02
    source_view: dm_cash
    source_column: amount_cent
    operator: sum
    supported_dimensions: [date]
  - metric_id: M03
    operator: derived_subtract
    bases: [M01, M02]
    source_view: dm_cash
    source_column: amount_cent
    supported_dimensions: [date]
"""
    with pytest.raises(SemanticRegistryError) as exc2:
        _model(tmp_path, with_source)
    assert exc2.value.code == "INVALID_BINDING"


def test_same_shape_metric_needs_only_a_registry_change(tmp_path: Path) -> None:
    """新/同型指标（如 M04）只改注册文件即可生效 —— registry 无硬编码 ID、无 prompt 分支。"""
    model_yaml = """
version: v1
id: semantic-test
revision: 1
subject: 测试
view_refs: [dm_cash]
dimensions:
  date: {column: business_date, type: date}
metric_bindings:
  - metric_id: M04
    source_view: dm_cash
    source_column: amount_cent
    operator: sum
    supported_dimensions: [date]
"""
    model = _model(tmp_path, model_yaml)
    binding = model.lookup("M04", _ctx(), _release())
    assert binding is not None
    assert binding.unit == "单"  # 权威定义照常从目录投影
    assert binding.source_view == "dm_cash"
