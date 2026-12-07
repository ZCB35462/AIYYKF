"""ValidatedSpec → parameterized read-only SQL (T06 → D0 Task 3).

D0 Task 3 起，编译产物只指向已发布 DM 消费视图（dm_*）：ChatBI 的主问数、
反向找数、下钻全部经 DM 执行，绝不在编译器里回退 ADS/DWD/维表/原始事件表。
派生指标（M03=M01−M02、M06=M01//M04）仍由执行器按程序计算，SQL 不伪造第三份事实。

Only controlled identifiers and bound parameters — never free SQL/expressions.
Amounts in integer cents. Period windows are left-closed right-open.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from .query_spec import ValidatedSpec


_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Fact families for the simplified event schema.
# （物理表常量保留供 sql_guard 通用白名单与管理员验证流程使用；
#   ChatBI 编译路径不再引用它们。）
CASH_TABLE = "cash_events"
INVENTORY_TABLE = "inventory_events"

# --- DM 消费视图（ChatBI 唯一数据消费入口；计划 25 R1：行级投影） --------
# dm_cash / dm_inventory 是明细宽表的行级拷贝（裁列 + 计算列），**不聚合**。
# 指标聚合由本编译器按指标目录的 computation 定义**查询时**生成（GROUP BY）；
# 口径的可执行形态在目录（结构化定义 + 结构化排除），渲染随 ValidatedSpec 传入。
DM_CASH_VIEW = "dm_cash"
DM_CASH_DAILY_VIEW = "dm_cash_daily"
DM_INVENTORY_VIEW = "dm_inventory"

CHATBI_VIEWS: frozenset[str] = frozenset(
    {DM_CASH_VIEW, DM_CASH_DAILY_VIEW, DM_INVENTORY_VIEW}
)

# 快照余额口径（M14/M15）：在 dm_inventory 事件行上的带符号累计 ——
# 唯一留在编译器侧的公式（目录标记 kind: snapshot_balance）。
_SNAPSHOT_BALANCE_EXPR = (
    "COALESCE(SUM(CASE "
    "WHEN event_type IN ('receipt', 'return_receipt') THEN qty "
    "WHEN event_type IN ('fulfillment', 'supplier_return', 'count_loss', 'damage') THEN -qty "
    "ELSE 0 END), 0)"
)
INVENTORY_SNAPSHOT_METRICS: dict[str, str] = {
    "M14": _SNAPSHOT_BALANCE_EXPR,
    "M15": _SNAPSHOT_BALANCE_EXPR,
}

# Derived metrics computed in the executor from base aggregates (never SQL).
DERIVED_METRICS: dict[str, tuple[str, ...]] = {
    "M03": ("M01", "M02"),
    "M06": ("M01", "M04"),
}

# DM 视图维度：维度名 -> 视图列。无 DIM LEFT JOIN —— 展示名在查询后
# 由已发布映射（执行器注入的 dim_display）转换，ChatBI SQL 不出现维表。
_DM_DIM_COLUMNS: dict[str, dict[str, str]] = {
    DM_CASH_VIEW: {
        "channel": "channel",
        "region": "region_code",
        "branch": "branch_code",
        "store": "store_code",
        "sku": "sku_code",
    },
    DM_CASH_DAILY_VIEW: {
        "channel": "channel",
        "region": "region_code",
        "branch": "branch_code",
        "store": "store_code",
        "sku": "sku_code",
    },
    DM_INVENTORY_VIEW: {
        "sku": "sku_id",
        "location": "location_id",
        "region": "region_code",
    },
}

# DM 视图筛选字段 -> 列（行级视图：度量列按原列过滤）。
_DM_FILTER_COLUMNS: dict[str, dict[str, str]] = {
    DM_CASH_VIEW: {
        "business_date": "business_date",
        "amount_cent": "amount_cent",
        "occurred_at": "attributed_date",
        "pay_time": "attributed_date",
        "refund_time": "attributed_date",
    },
    DM_CASH_DAILY_VIEW: {
        "business_date": "business_date",
        "amount_cent": "payment_amount_cent",
        "occurred_at": "attributed_date",
        "pay_time": "attributed_date",
        "refund_time": "attributed_date",
    },
    DM_INVENTORY_VIEW: {
        "business_date": "business_date",
        "qty": "qty",
        "occurred_at": "occurred_at",
    },
}
for _view, _dims in _DM_DIM_COLUMNS.items():
    _DM_FILTER_COLUMNS[_view].update(_dims)

# 期间列按查询形态选（视图是行级的，不同查询用不同日期口径）：
# 现金指标/下钻按归属日（attributed_date），库存 flow 按 business_date，
# 快照按时点 occurred_at。
_PERIOD_COL_CASH = "attributed_date"
_PERIOD_COL_INVENTORY = "business_date"
_PERIOD_COL_SNAPSHOT = "occurred_at"

# 指标查询中这些筛选字段作用于**聚合值**（历史语义 = 分组后过滤），
# 渲染进 HAVING 而不是 WHERE；行级查询（下钻/快照）仍按原列过滤。
_METRIC_VALUE_FILTER_FIELDS = frozenset({"amount_cent", "qty"})

# channel 筛选值中文名 → 编码（rows 输出中文，柱图点击带着中文回来）。
# 已发布的 1:1 静态映射 —— 不是维表 JOIN。
_CHANNEL_CN_TO_CODE = {"线上": "online", "线下": "offline", "全部": "all"}

_OP_SQL = {
    "eq": "{col} = {ph}",
    "gte": "{col} >= {ph}",
    "lte": "{col} <= {ph}",
    "gt": "{col} > {ph}",
    "lt": "{col} < {ph}",
}


class CompileError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class CompiledQuery:
    sql: str
    params: dict[str, Any]
    allowed_tables: tuple[str, ...]
    query_hash: str
    metric_ids: tuple[str, ...]
    kind: str  # cash | inventory | record_refs
    derived_metric_ids: tuple[str, ...] = ()
    group_by: tuple[str, ...] = ()
    # D0 Task 3：编译产物一律落在 DM 消费视图层（ChatBI 唯一出口）。
    layer: str = "dm"


def _assert_ident(name: str) -> str:
    if not _IDENT_RE.match(name):
        raise CompileError("BAD_IDENTIFIER", f"非法标识符: {name}")
    return name


def _base_metrics(
    spec: ValidatedSpec,
) -> tuple[list[str], list[str], list[str], list[str], dict[str, tuple[str, str, str, str]]]:
    """Split requested metrics into (cash, inv_flow, inv_snapshot, derived)。

    可编译基础指标的判据 = ValidatedSpec.aggregations 里有渲染好的聚合定义
    （来自指标目录 computation）；快照指标走编译器专用余额公式。
    """
    agg_by_id: dict[str, tuple[str, str, str, str]] = {
        row[0]: row for row in spec.aggregations
    }
    cash: list[str] = []
    inv_flow: list[str] = []
    inv_snap: list[str] = []
    derived: list[str] = []
    needed: list[str] = list(spec.metric_ids)
    for mid in spec.metric_ids:
        if mid in DERIVED_METRICS:
            derived.append(mid)
            for base in DERIVED_METRICS[mid]:
                if base not in needed:
                    needed.append(base)
    for mid in needed:
        if mid in DERIVED_METRICS:
            continue
        row = agg_by_id.get(mid)
        if row is not None:
            target = cash if row[1] == DM_CASH_VIEW else inv_flow
            if mid not in target:
                target.append(mid)
        elif mid in INVENTORY_SNAPSHOT_METRICS:
            if mid not in inv_snap:
                inv_snap.append(mid)
        else:
            raise CompileError(
                "METRIC_NOT_COMPILED",
                f"简化数据模型暂不支持指标 {mid}（缺少对应事实列）",
            )
    return cash, inv_flow, inv_snap, derived, agg_by_id


def _select_alias(metric_id: str) -> str:
    # M01 -> m01 — controlled because metric ids are validated against catalog
    if not re.match(r"^M\d{2}$", metric_id):
        raise CompileError("BAD_IDENTIFIER", f"非法指标标识: {metric_id}")
    return metric_id.lower()


def _name_to_code(
    dim: str, value: Any, dim_display: dict[str, dict[str, str]] | None
) -> Any:
    """筛选值 -> 业务编码（已发布映射转换）；中文名与编码双兼容。"""
    if dim == "channel":
        return _CHANNEL_CN_TO_CODE.get(str(value), value)
    if not dim_display:
        return value
    inverse = {name: code for code, name in dim_display.get(dim, {}).items()}
    return inverse.get(str(value), value)


def _require_column(
    view: str, col: str, fact_columns: dict[str, frozenset[str]] | None
) -> None:
    """执行器探测的视图实际列（缺列/缺视图 → 编译期拒绝，不留到执行期 500）。"""
    if fact_columns is not None and col not in fact_columns.get(view, frozenset()):
        raise CompileError(
            "DIM_UNAVAILABLE",
            f"当前数据集 {view} 无 {col} 列，拒绝编译",
        )


def _require_view(view: str, fact_columns: dict[str, frozenset[str]] | None) -> None:
    """缺 DM 视图必须失败关闭 —— 显式 DM_UNAVAILABLE，绝不回退物理表。"""
    if fact_columns is not None and not fact_columns.get(view):
        raise CompileError(
            "DM_UNAVAILABLE",
            f"缺 DM 视图 {view}，ChatBI 查询不可用（不回退物理表）",
        )


def _dm_where_clause(
    view: str,
    spec: ValidatedSpec,
    params: dict[str, Any],
    fact_columns: dict[str, frozenset[str]] | None = None,
    dim_display: dict[str, dict[str, str]] | None = None,
    *,
    period_col: str,
    skip_fields: frozenset[str] = frozenset(),
) -> list[str]:
    """DM 视图 WHERE：期间（左闭右开）、身份范围、筛选 —— 全参数化，无维表子查询。

    skip_fields：由调用方另行渲染的筛选字段（指标查询的度量值筛选走 HAVING）。
    """
    conds: list[str] = []

    _assert_ident(period_col)
    _require_column(view, period_col, fact_columns)
    if spec.period is not None:
        start = spec.period.get("start")
        end = spec.period.get("end")
        params["period_start"] = start
        params["period_end"] = end
        # left-closed right-open
        conds.append(f"{period_col} >= :period_start")
        conds.append(f"{period_col} < :period_end")
    elif spec.as_of is not None:
        params["as_of"] = spec.as_of
        conds.append(f"{period_col} <= :as_of")

    from .catalog import scope_predicate
    for group in spec.scope_conditions:
        for col, _values in group:
            _assert_ident(col)
            _require_column(view, col, fact_columns)
    scope_where = scope_predicate(spec.scope_conditions, spec.scope_denied, params)
    if scope_where:
        conds.append(scope_where)

    dim_cols = {**_DM_DIM_COLUMNS[view], **dict(spec.dimension_columns)}
    for i, f in enumerate(spec.filters):
        field = f["field"]
        if field in skip_fields:
            continue
        op = f["op"]
        value = f["value"]
        col = dim_cols.get(field) or _DM_FILTER_COLUMNS.get(view, {}).get(field)
        if col is None:
            raise CompileError(
                "DIM_UNAVAILABLE",
                f"DM 视图 {view} 无字段 {field}，拒绝编译",
            )
        _assert_ident(col)
        _require_column(view, col, fact_columns)
        is_dim = field in dim_cols

        def _dim_eq_cond(ph: str) -> str:
            if not is_dim:
                return f"{col} = :{ph}"
            code = _name_to_code(field, value, dim_display)
            if str(code) == str(value):
                return f"{col} = :{ph}"
            # 中文名/编码双兼容：原值 + 已发布映射转换值都绑定，绝不拼进 SQL
            params[f"{ph}_code"] = code
            return f"({col} = :{ph} OR {col} = :{ph}_code)"

        if op == "in":
            if not isinstance(value, (list, tuple)) or not value:
                raise CompileError("BAD_FILTER", "in 操作符需要非空列表值")
            raw_phs: list[str] = []
            code_phs: list[str] = []
            needs_code = False
            for j, item in enumerate(value):
                key = f"f{i}_{j}"
                params[key] = item
                raw_phs.append(f":{key}")
                code = _name_to_code(field, item, dim_display) if is_dim else item
                params[f"{key}_code"] = code
                code_phs.append(f":{key}_code")
                if str(code) != str(item):
                    needs_code = True
            if is_dim and needs_code:
                conds.append(
                    f"({col} IN ({', '.join(raw_phs)}) OR {col} IN ({', '.join(code_phs)}))"
                )
            else:
                for j in range(len(value)):
                    params.pop(f"f{i}_{j}_code", None)
                conds.append(f"{col} IN ({', '.join(raw_phs)})")
        elif op in _OP_SQL:
            key = f"f{i}"
            params[key] = value
            cond = _OP_SQL[op].format(col=col, ph=f":{key}")
            if op == "eq":
                cond = _dim_eq_cond(key)
                if f":{key}_code" not in cond:
                    params.pop(f"{key}_code", None)
            conds.append(cond)
        else:
            raise CompileError("UNSUPPORTED_OP", f"不支持的操作符: {op}")
    return conds


def _dm_order_sql(
    spec: ValidatedSpec,
    metric_ids: list[str],
    dim_cols: dict[str, str],
    params: dict[str, Any],
) -> str:
    if not spec.order_by:
        return ""
    bits: list[str] = []
    for o in spec.order_by:
        field = o["field"]
        direction = "DESC" if o["direction"] == "desc" else "ASC"
        if field in DERIVED_METRICS:
            # I2: derived metrics are never SQL columns — reject always
            raise CompileError("BAD_ORDER", f"派生指标 {field} 不可直接用于 SQL 排序")
        if field in metric_ids:
            bits.append(f"metric_value {direction}")
        elif field in dim_cols:
            bits.append(f"{_assert_ident(field)} {direction}")
        else:
            raise CompileError("BAD_ORDER", f"无法排序字段: {field}")
    return f" ORDER BY {', '.join(bits)}" if bits else ""


def _finish_query(
    *,
    sql: str,
    params: dict[str, Any],
    table: str,
    kind: str,
    metric_ids: list[str],
    spec: ValidatedSpec,
    derived_ids: list[str],
    hash_extra: dict[str, Any],
) -> CompiledQuery:
    payload = json.dumps(
        {"sql": sql, "params": params, "kind": kind, "metrics": metric_ids, **hash_extra},
        sort_keys=True,
        default=str,
    )
    return CompiledQuery(
        sql=sql,
        params=params,
        allowed_tables=(table,),
        query_hash=hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        metric_ids=tuple(metric_ids),
        kind=kind,
        derived_metric_ids=tuple(m for m in derived_ids),
        group_by=tuple(str(g) for g in spec.group_by),
        layer="dm",
    )


def _metric_value_having(
    spec: ValidatedSpec, agg_sql: str, params: dict[str, Any]
) -> list[str]:
    """度量值筛选（amount_cent/qty）作用于**聚合值** —— 渲染成 HAVING 片段。

    历史语义：指标视图上的 WHERE metric_value 过滤的是分组后的聚合行；
    查询时聚合下等价于 HAVING。行级查询（下钻/快照）不走这里。
    """
    having: list[str] = []
    for i, f in enumerate(spec.filters):
        field = f["field"]
        if field not in _METRIC_VALUE_FILTER_FIELDS:
            continue
        op = f["op"]
        value = f["value"]
        if op == "in":
            if not isinstance(value, (list, tuple)) or not value:
                raise CompileError("BAD_FILTER", "in 操作符需要非空列表值")
            phs: list[str] = []
            for j, item in enumerate(value):
                key = f"f{i}_{j}"
                params[key] = item
                phs.append(f":{key}")
            having.append(f"({agg_sql}) IN ({', '.join(phs)})")
        elif op in _OP_SQL:
            key = f"f{i}"
            params[key] = value
            having.append(_OP_SQL[op].format(col=f"({agg_sql})", ph=f":{key}"))
        else:
            raise CompileError("UNSUPPORTED_OP", f"不支持的操作符: {op}")
    return having


def _build_dm_metric_query(
    kind: str,
    view: str,
    metric_id: str,
    spec: ValidatedSpec,
    derived_ids: list[str],
    agg_by_id: dict[str, tuple[str, str, str, str]],
    *,
    fact_columns: dict[str, frozenset[str]] | None = None,
    dim_display: dict[str, dict[str, str]] | None = None,
) -> CompiledQuery:
    """编译**一个指标**的查询时聚合查询（GROUP BY，单条 SELECT）。

    聚合表达式与结构化排除来自指标目录（经 ValidatedSpec.aggregations 渲染）——
    口径在查询时生效；DM 行级视图只提供明细，不做任何预聚合。
    每指标一条 SELECT（不做 UNION）—— sql_guard 的「单条 SELECT」不变量不动。
    """
    params: dict[str, Any] = {}
    dim_cols = {**_DM_DIM_COLUMNS[view], **dict(spec.dimension_columns)}
    select_dims: list[str] = []
    group_parts: list[str] = []
    for dim in spec.group_by:
        col = dim_cols.get(dim)
        if col is None:
            raise CompileError(
                "DIM_UNAVAILABLE",
                f"DM 视图 {view} 不支持维度 {dim}，拒绝编译",
            )
        _assert_ident(col)
        _require_column(view, col, fact_columns)
        group_parts.append(col)
        select_dims.append(f"{col} AS {_assert_ident(dim)}")

    period_col = (
        _PERIOD_COL_CASH
        if view in {DM_CASH_VIEW, DM_CASH_DAILY_VIEW}
        else _PERIOD_COL_INVENTORY
    )
    conds = _dm_where_clause(
        view,
        spec,
        params,
        fact_columns,
        dim_display,
        period_col=period_col,
        skip_fields=_METRIC_VALUE_FILTER_FIELDS,
    )
    _m, _v, agg_sql, excl = agg_by_id[metric_id]
    if excl:
        conds.append(f"({excl})")
    having = _metric_value_having(spec, agg_sql, params)
    where_sql = f" WHERE {' AND '.join(conds)}" if conds else ""
    having_sql = f" HAVING {' AND '.join(having)}" if having else ""
    group_sql = f" GROUP BY {', '.join(group_parts)}" if group_parts else ""
    params["metric_0"] = metric_id
    prefix = ", ".join(select_dims)
    prefix = f"{prefix}, " if prefix else ""
    order_sql = _dm_order_sql(spec, [metric_id], dim_cols, params)
    params["row_limit"] = int(spec.limit)
    sql = (
        f"SELECT {prefix}:metric_0 AS metric_id, {agg_sql} AS metric_value, "
        f"COUNT(*) AS event_count FROM {_assert_ident(view)}"
        f"{where_sql}{group_sql}{having_sql}{order_sql} LIMIT :row_limit"
    )
    return _finish_query(
        sql=sql,
        params=params,
        table=view,
        kind=kind,
        metric_ids=[metric_id],
        spec=spec,
        derived_ids=derived_ids,
        hash_extra={"layer": "dm", "view": view},
    )


def _build_dm_snapshot_query(
    view: str,
    metric_id: str,
    spec: ValidatedSpec,
    derived_ids: list[str],
    *,
    fact_columns: dict[str, frozenset[str]] | None = None,
    dim_display: dict[str, dict[str, str]] | None = None,
) -> CompiledQuery:
    """编译一条库存快照余额查询（dm_inventory 事件行上聚合）。

    快照是「截至某时点的余额」，不是期间聚合：DM 只投影只读事件行，
    余额口径（收发方向）留在受控聚合表达式里，SQL 只引用 DM 视图。
    """
    params: dict[str, Any] = {}
    dim_cols = {**_DM_DIM_COLUMNS[view], **dict(spec.dimension_columns)}
    select_parts: list[str] = []
    group_parts: list[str] = []

    for dim in spec.group_by:
        col = dim_cols.get(dim)
        if col is None:
            raise CompileError(
                "DIM_UNAVAILABLE",
                f"DM 视图 {view} 不支持维度 {dim}，拒绝编译",
            )
        _assert_ident(col)
        _require_column(view, col, fact_columns)
        group_parts.append(col)
        select_parts.append(f"{col} AS {_assert_ident(dim)}")

    params["metric_0"] = metric_id
    select_parts.append(":metric_0 AS metric_id")
    select_parts.append(f"{_SNAPSHOT_BALANCE_EXPR} AS metric_value")
    select_parts.append("COUNT(*) AS event_count")

    conds = _dm_where_clause(
        view,
        spec,
        params,
        fact_columns,
        dim_display,
        period_col=_PERIOD_COL_SNAPSHOT,
    )
    where_sql = f" WHERE {' AND '.join(conds)}" if conds else ""
    group_sql = f" GROUP BY {', '.join(group_parts)}" if group_parts else ""
    order_sql = _dm_order_sql(spec, [metric_id], dim_cols, params)

    params["row_limit"] = int(spec.limit)
    sql = (
        f"SELECT {', '.join(select_parts)} "
        f"FROM {_assert_ident(view)}"
        f"{where_sql}{group_sql}{order_sql} LIMIT :row_limit"
    )
    return _finish_query(
        sql=sql,
        params=params,
        table=view,
        kind="inventory",
        metric_ids=[metric_id],
        spec=spec,
        derived_ids=derived_ids,
        hash_extra={"layer": "dm", "view": view},
    )


def compile_query(
    spec: ValidatedSpec,
    *,
    fact_columns: dict[str, frozenset[str]] | None = None,
    dim_display: dict[str, dict[str, str]] | None = None,
    aggregate_routes: dict[str, dict[str, str]] | None = None,
) -> list[CompiledQuery]:
    """Compile a validated spec into one or more parameterized SELECTs over DM views.

    Never interpolates user values; identifiers come only from whitelists.
    Derived metrics (M03/M06/...) are computed in the executor from bases.

    D0 Task 3：产物 layer='dm'，SQL 只含已发布 DM 视图。缺视图/缺列时
    显式 DM_UNAVAILABLE / DIM_UNAVAILABLE，绝不回退物理表。
    fact_columns：执行器对 DM 视图的列探测（key 缺失 = 视图不存在）。
    dim_display：已发布维度映射 {dim: {code: name}}，只用于筛选值的
    中文名→编码转换（展示名转换在执行器查询后进行）。
    """
    if not spec.metric_ids:
        raise CompileError("EMPTY_METRICS", "metric_ids 不能为空")

    cash_ids, flow_ids, snap_ids, derived_ids, agg_by_id = _base_metrics(spec)
    queries: list[CompiledQuery] = []
    routes = aggregate_routes or {}

    if cash_ids:
        for mid in cash_ids:
            route = routes.get(mid)
            if route and _aggregate_route_usable(route, spec, fact_columns):
                queries.append(
                    _build_aggregate_metric_query(route, mid, spec, derived_ids)
                )
                continue
            _require_view(DM_CASH_VIEW, fact_columns)
            queries.append(
                _build_dm_metric_query(
                    "cash",
                    DM_CASH_VIEW,
                    mid,
                    spec,
                    derived_ids,
                    agg_by_id,
                    fact_columns=fact_columns,
                    dim_display=dim_display,
                )
            )

    if flow_ids:
        _require_view(DM_INVENTORY_VIEW, fact_columns)
        for mid in flow_ids:
            queries.append(
                _build_dm_metric_query(
                    "inventory",
                    DM_INVENTORY_VIEW,
                    mid,
                    spec,
                    derived_ids,
                    agg_by_id,
                    fact_columns=fact_columns,
                    dim_display=dim_display,
                )
            )
    for mid in snap_ids:
        _require_view(DM_INVENTORY_VIEW, fact_columns)
        queries.append(
            _build_dm_snapshot_query(
                DM_INVENTORY_VIEW,
                mid,
                spec,
                derived_ids,
                fact_columns=fact_columns,
                dim_display=dim_display,
            )
        )

    if not queries and derived_ids:
        raise CompileError(
            "MISSING_BASE", f"派生指标 {derived_ids} 缺少基础指标查询"
        )
    return queries


# --- T36/D0: record_refs 下钻查询 ---------------------------------------

def compile_record_ref_query(
    spec: ValidatedSpec,
    *,
    fact_columns: dict[str, frozenset[str]] | None = None,
    dim_display: dict[str, dict[str, str]] | None = None,
) -> CompiledQuery:
    """Compile a query that returns the **event ids** behind a query result.

    这是 `get_records` 下钻的数据来源，只读 dm_cash（D0 Task 3 起的
    DM 行级视图，计划 25 R1）：不回落任何物理表。

    **关键：与主查询共用同一套 WHERE 语义** —— 期间（attributed_date，
    与现金指标的归属口径对齐）、筛选、身份数据范围一字不差。
    下钻不可能超出授权范围。
    """
    view = DM_CASH_VIEW
    _require_view(view, fact_columns)

    params: dict[str, Any] = {}
    conds = _dm_where_clause(
        view,
        spec,
        params,
        fact_columns,
        dim_display,
        period_col=_PERIOD_COL_CASH,
    )
    where_sql = f" WHERE {' AND '.join(conds)}" if conds else ""
    params["row_limit"] = 200
    sql = (
        f"SELECT event_id FROM {_assert_ident(view)}"
        f"{where_sql} ORDER BY event_id LIMIT :row_limit"
    )
    return _finish_query(
        sql=sql,
        params=params,
        table=view,
        kind="record_refs",
        metric_ids=[],
        spec=spec,
        derived_ids=[],
        hash_extra={"layer": "dm", "view": view},
    )


def _aggregate_route_usable(
    route: dict[str, str],
    spec: ValidatedSpec,
    fact_columns: dict[str, frozenset[str]] | None,
) -> bool:
    """Aggregate route is usable only if the view exists and covers every requested dimension."""
    view = str(route.get("view") or "")
    if view not in {DM_CASH_VIEW, DM_CASH_DAILY_VIEW}:
        return False
    if fact_columns is not None and view not in fact_columns:
        return False
    dims = {**_DM_DIM_COLUMNS.get(view, {}), **dict(spec.dimension_columns)}
    if not all(dim in dims for dim in spec.group_by):
        return False
    # A re-bound dimension column must exist on the aggregate view, otherwise the
    # aggregate cannot answer this query and the wide table has to take over.
    return all(
        _column_exists(_assert_ident(dims[dim]), view, fact_columns)
        for dim in spec.group_by
    )


def _column_exists(
    column: str,
    view: str,
    fact_columns: dict[str, frozenset[str]] | None,
) -> bool:
    if fact_columns is None or view not in fact_columns:
        return True
    return column in fact_columns[view]


def _build_aggregate_metric_query(
    route: dict[str, str],
    metric_id: str,
    spec: ValidatedSpec,
    derived_ids: list[str],
) -> CompiledQuery:
    """Compile one metric against a pre-aggregated daily view.

    The aggregate is rebuilt from the event wide table with the metric exclusion
    already applied, so source_ref / event_type predicates are not re-applied
    (the columns do not exist on that view).
    """
    view = str(route["view"])
    column = _assert_ident(str(route["column"]))
    agg_sql = f"SUM({column})"
    # Published dimension bindings win over the view defaults: an operator may
    # have re-bound a dimension to a different column since the packaged view.
    dim_cols = {**_DM_DIM_COLUMNS[view], **dict(spec.dimension_columns)}
    params: dict[str, Any] = {}
    select_dims: list[str] = []
    group_parts: list[str] = []
    for dim in spec.group_by:
        col = dim_cols[dim]
        _assert_ident(col)
        group_parts.append(col)
        select_dims.append(f"{col} AS {_assert_ident(dim)}")
    conds = _dm_where_clause(
        view,
        spec,
        params,
        None,
        None,
        period_col=_PERIOD_COL_CASH,
        skip_fields=_METRIC_VALUE_FILTER_FIELDS,
    )
    params["metric_0"] = metric_id
    params["row_limit"] = int(spec.limit)
    prefix = ", ".join(select_dims)
    prefix = f"{prefix}, " if prefix else ""
    group_sql = f" GROUP BY {', '.join(group_parts)}" if group_parts else ""
    where_sql = f" WHERE {' AND '.join(conds)}" if conds else ""
    sql = (
        f"SELECT {prefix}:metric_0 AS metric_id, {agg_sql} AS metric_value, "
        f"COALESCE(SUM(event_count), 0) AS event_count FROM {_assert_ident(view)}"
        f"{where_sql}{group_sql}"
        f" ORDER BY metric_value DESC LIMIT :row_limit"
    )
    return _finish_query(
        sql=sql,
        params=params,
        table=view,
        kind="cash",
        metric_ids=[metric_id],
        spec=spec,
        derived_ids=derived_ids,
        hash_extra={"layer": "dm", "view": view, "aggregate": "1"},
    )
