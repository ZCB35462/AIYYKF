"""M1 S01：两张现金 DM 视图的可运营语义注册。

**语义注册只描述来源与算子**，不创建第二条自由 SQL 路由：

- 绑定 = metric_id → 已发布 DM 视图/列 + **白名单算子**
  （sum/count/distinct_by_key/derived_subtract/derived_divide，全部是已实现算子）；
- 单位/粒度/时间轴/口径版本与生效区间从 metrics-v1.yaml 与
  data-products-v1.yaml **投影**（单一真源），注册文件不复制口径；
- YAML 里的自由公式（formula/未知键）**不执行也不默许** —— 直接拒绝；
- 只为已能安全查询的指标声明（M01/M02/M03/M04/M06），不为 21 个指标造假配置；
  去重人数缺稳定实体键一律拒绝（distinct_by_key 必须有视图内实体键）。

lookup(metric_id, ctx, release) 只返回**已发布且授权**的绑定：
非活动 release/无 release、缺 run_analysis 能力或空数据范围都拿不到，
且一律返回 None —— 不泄漏存在性。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..core.assets import resolve_asset_dir
from ..core.data_products import CHATBI_DM_VIEWS, DataProductRegistry, load_data_products
from ..data.dm_views import _VIEW_COLUMNS, published_view_fingerprints, view_for_metric
from .catalog import MetricCatalog, load_catalog, render_aggregation, render_excludes

__all__ = [
    "SUPPORTED_OPERATORS",
    "DimensionDef",
    "MetricBinding",
    "SemanticModel",
    "SemanticRegistryError",
    "load_semantic_model",
    "semantic_model_path",
]

# 白名单：只认已实现的安全算子。free_sql/avg/表达式一律不认。
SUPPORTED_OPERATORS = frozenset({
    "sum", "count", "distinct_by_key", "derived_subtract", "derived_divide",
})

# 绑定允许声明的键 —— 只描述来源与算子；可选的权威字段仅用于漂移校验。
# 其余键（formula/任意表达式）不是"忽略就好"，是配置在说谎，直接拒绝。
_BINDING_KEYS = frozenset({
    "metric_id",
    "source_view",
    "source_column",
    "operator",
    "supported_dimensions",
    "bases",
    "entity_key",
    "unit",
    "time_axis",
    "caliber_version",
})


class SemanticRegistryError(ValueError):
    """语义注册校验失败 —— 失败关闭，绝不带病注册。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class DimensionDef:
    """公共维度：业务名 → DM 视图列。"""

    name: str
    column: str
    type: str = "string"


@dataclass(frozen=True)
class MetricBinding:
    """一条指标语义绑定：来源 + 算子 + 投影出来的权威定义。"""

    metric_id: str
    operator: str
    source_view: str | None
    source_column: str | None
    # —— 以下从目录/数据产品卡投影（单一真源）——
    unit: str
    grain: str
    time_axis: str
    caliber_version: str
    effective_range: tuple[str, str | None]
    supported_dimensions: tuple[str, ...] = ()
    # derived_subtract / derived_divide：分别聚合后再计算的基础指标
    bases: tuple[str, ...] = ()
    # distinct_by_key：稳定实体键（必须真实存在于来源视图列）
    entity_key: str | None = None
    # 全口径版本链（M02/M03 有两版）
    caliber_chain: tuple[tuple[str, str, str | None, str], ...] = ()
    # 计划 25 R2：查询时聚合表达式（注册时从指标目录 computation 渲染）。
    agg_sql: str = ""
    # 计划 25 R2：结构化排除的 WHERE 片段（注册时从目录 excludes_rules 渲染）。
    excludes_where: str = ""


@dataclass(frozen=True)
class SemanticModel:
    id: str
    revision: int
    subject: str
    view_refs: tuple[str, ...]
    metric_bindings: dict[str, MetricBinding] = field(default_factory=dict)
    dimensions: dict[str, DimensionDef] = field(default_factory=dict)
    terms: dict[str, str] = field(default_factory=dict)
    aggregates: dict[str, dict[str, Any]] = field(default_factory=dict)

    def lookup(self, metric_id: str, ctx: Any, release: Any) -> MetricBinding | None:
        """只返回**已发布且授权**的绑定；其余一律 None（不泄漏存在性）。

        - 已发布：release 存在且 state == "active"；
        - 授权：run_analysis 能力 + 非空数据范围（区域按 region_code 隔离）。
        """
        binding = self.metric_bindings.get(str(metric_id))
        if binding is None:
            return None
        if release is None or getattr(release, "state", None) != "active":
            return None
        identity = getattr(ctx, "identity", None)
        capabilities = frozenset(getattr(identity, "capabilities", ()) or ())
        scopes = frozenset(getattr(identity, "data_scopes", ()) or ())
        if "run_analysis" not in capabilities or not scopes:
            return None
        return binding


def semantic_model_path(name: str = "semantic-model-v1.yaml") -> Path:
    """打包语义模型文件路径。"""
    return resolve_asset_dir("catalogs", name)


def _fail(code: str, message: str) -> None:
    raise SemanticRegistryError(code, message)


def _render_agg_sql(catalog: MetricCatalog, metric_id: str) -> str:
    """计划 25 R2：从指标目录 computation 渲染查询时聚合表达式。

    派生指标（无 computation）返回空串 —— 它们在程序侧合成。
    """
    metric = catalog.metrics.get(metric_id)
    comp = metric.computation if metric else None
    if comp is None or comp.kind == "snapshot_balance":
        return ""
    return render_aggregation(comp)


def _render_excludes_where(catalog: MetricCatalog, metric_id: str) -> str:
    """计划 25 R2：从目录 excludes_rules 渲染结构化排除 WHERE 片段。"""
    metric = catalog.metrics.get(metric_id)
    return render_excludes(metric.excludes_rules if metric else None)


def _project_authority(
    catalog: MetricCatalog, products: DataProductRegistry, metric_id: str
) -> dict[str, Any]:
    """从目录与数据产品卡投影权威定义（单位/粒度/时间轴/口径版本）。"""
    metric = catalog.metrics.get(metric_id)
    if metric is None:
        _fail("UNKNOWN_METRIC", f"指标目录里没有 {metric_id}，语义绑定不能凭空造指标")
    versions = tuple(metric.versions)
    if not versions:
        _fail("UNKNOWN_METRIC", f"指标 {metric_id} 没有口径版本链，无法声明生效区间")
    active = next((v for v in reversed(versions) if v.status == "active"), versions[-1])
    chain = tuple(
        (
            v.semver,
            v.valid_from.isoformat(),
            v.valid_to.isoformat() if v.valid_to else None,
            v.status,
        )
        for v in versions
    )
    serving = products.for_metric(metric_id)
    grain = serving[0].grain if serving else ""
    return {
        "unit": metric.unit,
        "grain": grain,
        "time_axis": metric.time_axis,
        "caliber_version": active.semver,
        "effective_range": (
            active.valid_from.isoformat(),
            active.valid_to.isoformat() if active.valid_to else None,
        ),
        "caliber_chain": chain,
    }


def _published_for_metric(
    products: DataProductRegistry, metric_id: str, source_view: str
) -> bool:
    """该指标是否被某张数据产品卡从这张视图发布出去。"""
    return any(source_view in p.serving_views for p in products.for_metric(metric_id))


def load_semantic_model(
    path: Path | str | None = None,
    *,
    catalog: MetricCatalog | None = None,
    data_products: DataProductRegistry | None = None,
) -> SemanticModel:
    """加载并校验语义模型 —— 任何一项不合法都失败关闭。

    校验（对应 M1-S01 的拒绝清单）：
    来源列不存在 / 非 DM·未发布 / 未支持算子 / 字段漂移 /
    重复权威来源 / 去重人数缺稳定实体键；无授权在 lookup 时拒绝。
    """
    target = Path(path) if path is not None else semantic_model_path()
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    if catalog is None:
        catalog = load_catalog(resolve_asset_dir("catalogs", "metrics-v1.yaml"))
    if data_products is None:
        data_products = load_data_products()

    model_id = str(data.get("id") or "")
    if not model_id:
        _fail("INVALID_BINDING", "语义模型缺 id")
    try:
        revision = int(data.get("revision") or 1)
    except (TypeError, ValueError):
        _fail("INVALID_BINDING", "语义模型 revision 必须是整数")

    # —— 视图引用：必须是已发布的 DM 视图 ——
    published = published_view_fingerprints()
    view_refs = tuple(str(v) for v in (data.get("view_refs") or ()))
    if not view_refs:
        _fail("INVALID_BINDING", "语义模型缺 view_refs")
    for view in view_refs:
        if view not in CHATBI_DM_VIEWS:
            _fail("NON_DM_SOURCE", f"{view} 不是 DM 视图，不能作为语义来源（禁止物理表/自由 SQL 路由）")
        if view not in published:
            _fail("NOT_PUBLISHED", f"{view} 不在已发布 DM 视图定义里")

    # —— 公共维度：列必须真实存在于每个来源视图 ——
    dimensions: dict[str, DimensionDef] = {}
    for name, raw in (data.get("dimensions") or {}).items():
        raw = raw or {}
        column = str(raw.get("column") or "")
        dim = DimensionDef(name=str(name), column=column, type=str(raw.get("type") or "string"))
        if not column:
            _fail("INVALID_BINDING", f"维度 {name} 缺 column")
        for view in view_refs:
            if column not in _VIEW_COLUMNS.get(view, ()):
                _fail("SOURCE_COLUMN_MISSING", f"维度 {name} 的列 {column} 不存在于 {view}")
        dimensions[dim.name] = dim

    # —— 绑定：逐条校验（先重复/存在性，再来源/算子/漂移）——
    raw_bindings = data.get("metric_bindings") or []
    seen: set[str] = set()
    built: dict[str, MetricBinding] = {}
    pending_bases: dict[str, tuple[str, ...]] = {}

    for raw in raw_bindings:
        if not isinstance(raw, dict):
            _fail("INVALID_BINDING", "metric_bindings 条目必须是映射")
        unknown = sorted(set(raw) - _BINDING_KEYS)
        if unknown:
            _fail(
                "INVALID_BINDING",
                f"绑定含未登记键 {unknown}：只描述来源与算子，自由公式/任意键不执行也不默许",
            )
        metric_id = str(raw.get("metric_id") or "")
        if not metric_id or metric_id not in catalog.metrics:
            _fail("UNKNOWN_METRIC", f"绑定的指标 {metric_id!r} 不在指标目录里")
        if metric_id in seen:
            _fail(
                "DUPLICATE_AUTHORITATIVE_SOURCE",
                f"{metric_id} 有两条权威来源绑定 —— 一个指标只能有一个权威来源",
            )
        seen.add(metric_id)

        operator = str(raw.get("operator") or "")
        if operator not in SUPPORTED_OPERATORS:
            _fail(
                "UNSUPPORTED_OPERATOR",
                f"{metric_id} 的算子 {operator!r} 不在白名单 {sorted(SUPPORTED_OPERATORS)}",
            )

        authority = _project_authority(catalog, data_products, metric_id)
        supported = tuple(str(d) for d in (raw.get("supported_dimensions") or ()))
        for dim in supported:
            if dim not in dimensions:
                _fail("INVALID_BINDING", f"{metric_id} 声明了未登记维度 {dim}")

        source_view = raw.get("source_view")
        source_column = raw.get("source_column")
        entity_key = raw.get("entity_key")
        bases = tuple(str(b) for b in (raw.get("bases") or ()))

        if operator in {"derived_subtract", "derived_divide"}:
            # 派生指标：分别聚合后计算，不落 DM、不允许再指定单一来源
            if len(bases) != 2 or source_view or source_column or entity_key:
                _fail(
                    "INVALID_BINDING",
                    f"{metric_id} 是 {operator}：必须给恰好 2 个 bases，"
                    "且不得再指定 source_view/source_column/entity_key",
                )
            if operator == "derived_subtract" and (metric_id != "M03" or bases != ("M01", "M02")):
                _fail("INVALID_BINDING", "derived_subtract 只允许 M03 = M01 - M02")
            if operator == "derived_divide" and (metric_id != "M06" or bases != ("M01", "M04")):
                _fail("INVALID_BINDING", "derived_divide 只允许 M06 = M01 / M04")
            pending_bases[metric_id] = bases
        else:
            if not source_view or not source_column:
                _fail("INVALID_BINDING", f"{metric_id} 必须给出 source_view 与 source_column")
            source_view = str(source_view)
            source_column = str(source_column)
            if source_view not in CHATBI_DM_VIEWS:
                _fail("NON_DM_SOURCE", f"{metric_id} 的来源 {source_view} 不是 DM 视图")
            if source_view not in published:
                _fail("NOT_PUBLISHED", f"{metric_id} 的来源 {source_view} 未发布")
            if source_view not in view_refs:
                _fail("NOT_PUBLISHED", f"{metric_id} 的来源 {source_view} 不在 view_refs 里")
            needed = view_for_metric(metric_id)
            if needed is not None and needed != source_view:
                _fail(
                    "NOT_PUBLISHED",
                    f"{metric_id} 的权威来源是 {needed}，{source_view} 没有发布这个指标",
                )
            if not _published_for_metric(data_products, metric_id, source_view):
                _fail(
                    "NOT_PUBLISHED",
                    f"没有数据产品卡把 {metric_id} 从 {source_view} 发布出去",
                )
            if source_column not in _VIEW_COLUMNS.get(source_view, ()):
                _fail(
                    "SOURCE_COLUMN_MISSING",
                    f"{metric_id} 的来源列 {source_column} 不存在于 {source_view}",
                )
            if operator == "distinct_by_key":
                # 去重人数/实体计数：必须有**稳定实体键**且真实存在于视图列
                key = str(entity_key or "").strip()
                if not key or key not in _VIEW_COLUMNS.get(source_view, ()):
                    _fail(
                        "DISTINCT_REQUIRES_ENTITY_KEY",
                        f"{metric_id} 是去重计数：必须给出存在于 {source_view} 的稳定实体键，"
                        "缺键不得按人数/实体数出数",
                    )
            entity_key = str(entity_key) if entity_key else None

        # 字段漂移：显式声明必须与投影的权威定义一致
        for key in ("unit", "time_axis", "caliber_version"):
            declared = raw.get(key)
            if declared is not None and str(declared) != str(authority[key]):
                _fail(
                    "FIELD_DRIFT",
                    f"{metric_id} 声明 {key}={declared!r} 与目录/产品卡权威定义 "
                    f"{authority[key]!r} 不一致（字段漂移）",
                )

        built[metric_id] = MetricBinding(
            metric_id=metric_id,
            operator=operator,
            source_view=str(source_view) if source_view else None,
            source_column=str(source_column) if source_column else None,
            unit=str(authority["unit"]),
            grain=str(authority["grain"]),
            time_axis=str(authority["time_axis"]),
            caliber_version=str(authority["caliber_version"]),
            effective_range=authority["effective_range"],
            supported_dimensions=supported,
            bases=bases,
            entity_key=entity_key,
            caliber_chain=authority["caliber_chain"],
            agg_sql=_render_agg_sql(catalog, metric_id),
            excludes_where=_render_excludes_where(catalog, metric_id),
        )

    # 派生绑定的 bases 必须都在本模型里注册（分别聚合后再计算）
    for metric_id, bases in pending_bases.items():
        missing = [b for b in bases if b not in built]
        if missing:
            _fail("INVALID_BINDING", f"{metric_id} 的 bases {missing} 未在本模型注册")

    # 术语只能指向已注册绑定（别名碰撞/歧义由 S02 澄清，不在此任意选表）
    terms = {str(k): str(v) for k, v in (data.get("terms") or {}).items()}
    for word, mid in terms.items():
        if mid not in built:
            _fail("INVALID_BINDING", f"术语 {word!r} 指向未注册指标 {mid}")

    aggregates: dict[str, dict[str, Any]] = {}
    for view, raw in (data.get("aggregates") or {}).items():
        if not isinstance(raw, dict):
            _fail("INVALID_AGGREGATE", f"聚合 {view} 必须是映射")
        view = str(view)
        if view not in CHATBI_DM_VIEWS:
            _fail("NON_DM_SOURCE", f"聚合视图 {view} 不是受控 DM 视图")
        source_view = str(raw.get("source_view") or "")
        if source_view not in view_refs:
            _fail("INVALID_AGGREGATE", f"聚合 {view} 的 source_view 不在 view_refs")
        dims = tuple(str(d) for d in (raw.get("dimensions") or ()))
        if set(dims) - set(dimensions):
            _fail("INVALID_AGGREGATE", f"聚合 {view} 声明了未登记维度")
        metrics: dict[str, dict[str, str]] = {}
        for mid, definition in (raw.get("metrics") or {}).items():
            mid = str(mid)
            if mid not in built:
                _fail("INVALID_AGGREGATE", f"聚合 {view} 引用了未注册指标 {mid}")
            if not isinstance(definition, dict):
                _fail("INVALID_AGGREGATE", f"聚合 {view}.{mid} 必须是映射")
            column = str(definition.get("column") or "")
            operator = str(definition.get("operator") or "")
            if not column or column not in _VIEW_COLUMNS.get(view, ()):
                _fail("SOURCE_COLUMN_MISSING", f"聚合 {view} 缺列 {column}")
            if operator not in {"sum", "count"}:
                _fail("UNSUPPORTED_OPERATOR", f"聚合 {view}.{mid} 算子不受支持")
            metrics[mid] = {"column": column, "operator": operator}
        aggregates[view] = {
            "source_view": source_view,
            "dimensions": dims,
            "metrics": metrics,
        }

    return SemanticModel(
        id=model_id,
        revision=revision,
        subject=str(data.get("subject") or ""),
        view_refs=view_refs,
        metric_bindings=built,
        dimensions=dimensions,
        terms=terms,
        aggregates=aggregates,
    )
