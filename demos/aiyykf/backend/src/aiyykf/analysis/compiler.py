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
from ..data.dm_views import DM_CASH_VIEWS, DM_INVENTORY_VIEWS, DM_RECORD_VIEWS

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Fact families for the simplified event schema.
# （物理表常量保留供 sql_guard 通用白名单与管理员验证流程使用；
#   ChatBI 编译路径不再引用它们。）
CASH_TABLE = "cash_events"
INVENTORY_TABLE = "inventory_events"

# --- T40 分层（物理表；仅内部加工/管理验证可读，不进 ChatBI SQL） --------
ADS_CASH_TABLE = "ads_cash_metric"
ADS_INVENTORY_TABLE = "ads_inventory_metric"
DWD_CASH_TABLE = "dwd_cash_fact"
DWD_INVENTORY_TABLE = "dwd_inventory_fact"

# --- D0 Task 3：DM 消费视图（ChatBI 唯一数据消费入口） ---------------------
DM_PAYMENT_VIEW = "dm_payment_daily"
DM_REFUND_VIEW = "dm_refund_daily"
DM_INVENTORY_METRIC_VIEW = "dm_inventory_metric"
DM_SNAPSHOT_VIEW = "dm_inventory_snapshot_events"
DM_CASH_RECORDS_VIEW = "dm_cash_records"

CHATBI_VIEWS: frozenset[str] = frozenset(
    (*DM_CASH_VIEWS, *DM_INVENTORY_VIEWS, *DM_RECORD_VIEWS)
)

# 基础指标 → 现金 DM 视图。支付/退款必须分别聚合：M01/M04 只进支付视图、
# M02 只进退款视图；M03=支付−退款由程序派生，DM 不伪造第三份事实。
_CASH_METRIC_VIEWS: dict[str, str] = {
    "M01": DM_PAYMENT_VIEW,
    "M04": DM_PAYMENT_VIEW,
    "M02": DM_REFUND_VIEW,
}


# metric_id -> 事实层聚合表达式（仅作指标族分类与快照余额口径；
# 现金/库存 flow 的口径已经算在 DM 视图数据里，编译器只负责查）。
CASH_METRICS: dict[str, str] = {
    "M01": "COALESCE(SUM(CASE WHEN event_type = 'payment' THEN amount_cent ELSE 0 END), 0)",
    "M02": "COALESCE(SUM(CASE WHEN event_type = 'refund' THEN amount_cent ELSE 0 END), 0)",
    "M04": "COUNT(DISTINCT CASE WHEN event_type = 'payment' THEN source_ref END)",
}

INVENTORY_FLOW_METRICS: dict[str, str] = {
    "M08": "COALESCE(SUM(CASE WHEN event_type = 'receipt' THEN qty ELSE 0 END), 0)",
    "M09": "COALESCE(SUM(CASE WHEN event_type = 'fulfillment' THEN qty ELSE 0 END), 0)",
    "M12": "COALESCE(SUM(CASE WHEN event_type = 'return_receipt' THEN qty ELSE 0 END), 0)",
    "M20": "COALESCE(SUM(CASE WHEN event_type = 'supplier_return' THEN qty ELSE 0 END), 0)",
    "M21": "COALESCE(SUM(CASE WHEN event_type = 'damage' THEN qty ELSE 0 END), 0)",
}

# Snapshot balance at as_of — 在 dm_inventory_snapshot_events 的事件行上聚合。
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
    DM_PAYMENT_VIEW: {
        "channel": "channel",
        "region": "region_code",
        "branch": "branch_code",
        "store": "store_code",
        "sku": "sku_code",
    },
    DM_REFUND_VIEW: {
        "channel": "channel",
        "region": "region_code",
        "branch": "branch_code",
        "store": "store_code",
        "sku": "sku_code",
    },
    DM_INVENTORY_METRIC_VIEW: {
        "sku": "sku_id",
        "location": "location_id",
        "region": "region_code",
    },
    DM_SNAPSHOT_VIEW: {
        "sku": "sku_id",
        "location": "location_id",
        "region": "region_code",
    },
    DM_CASH_RECORDS_VIEW: {
        "channel": "channel",
        "region": "region_code",
        "branch": "branch_code",
        "store": "store_code",
        "sku": "sku_code",
    },
}

# DM 视图筛选字段 -> 列（标量 + 维度）。
_DM_FILTER_COLUMNS: dict[str, dict[str, str]] = {
    DM_PAYMENT_VIEW: {
        "business_date": "business_date",
        "amount_cent": "metric_value",
    },
    DM_REFUND_VIEW: {
        "business_date": "business_date",
        "amount_cent": "metric_value",
    },
    DM_INVENTORY_METRIC_VIEW: {
        "business_date": "business_date",
        "qty": "metric_value",
    },
    DM_SNAPSHOT_VIEW: {
        "qty": "qty",
        "occurred_at": "occurred_at",
        "business_date": "business_date",
    },
    DM_CASH_RECORDS_VIEW: {
        "amount_cent": "amount_cent",
        "occurred_at": "attributed_date",
        "pay_time": "attributed_date",
        "refund_time": "attributed_date",
        "business_date": "business_date",
    },
}
for _view, _dims in _DM_DIM_COLUMNS.items():
    _DM_FILTER_COLUMNS[_view].update(_dims)

# 每个 DM 视图的**期间列**。业务日期（归属日）与发生日期/归属日期不得混用：
# 现金指标视图的 business_date 是归属日（ADS 语义），下钻视图按 attributed_date
# 对齐同一套归属口径；快照按 occurred_at 时点余额。
_DM_PERIOD_COLUMNS: dict[str, str] = {
    DM_PAYMENT_VIEW: "business_date",
    DM_REFUND_VIEW: "business_date",
    DM_INVENTORY_METRIC_VIEW: "business_date",
    DM_SNAPSHOT_VIEW: "occurred_at",
    DM_CASH_RECORDS_VIEW: "attributed_date",
}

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


def _base_metrics(metric_ids: tuple[str, ...]) -> tuple[list[str], list[str], list[str]]:
    """Split requested metrics into (cash, inventory, derived) with bases expanded."""
    cash: list[str] = []
    inv: list[str] = []
    derived: list[str] = []
    needed: list[str] = list(metric_ids)
    for mid in metric_ids:
        if mid in DERIVED_METRICS:
            derived.append(mid)
            for base in DERIVED_METRICS[mid]:
                if base not in needed:
                    needed.append(base)
    for mid in needed:
        if mid in DERIVED_METRICS:
            continue
        if mid in CASH_METRICS:
            if mid not in cash:
                cash.append(mid)
        elif mid in INVENTORY_FLOW_METRICS or mid in INVENTORY_SNAPSHOT_METRICS:
            if mid not in inv:
                inv.append(mid)
        else:
            raise CompileError(
                "METRIC_NOT_COMPILED",
                f"简化数据模型暂不支持指标 {mid}（缺少对应事实列）",
            )
    return cash, inv, derived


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
) -> list[str]:
    """DM 视图 WHERE：期间（左闭右开）、身份范围、筛选 —— 全参数化，无维表子查询。"""
    conds: list[str] = []

    period_col = _DM_PERIOD_COLUMNS[view]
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

    # C1: enforce identity data scopes at SQL level.
    if spec.scope_data:
        col = "region_code"
        _require_column(view, col, fact_columns)
        scopes = list(spec.scope_data)
        if "CN-ALL" not in scopes and "*" not in scopes:
            # CN-ALL 合成行对任何有范围的身份可见
            all_keys = scopes + ["CN-ALL"]
            keys = []
            for j, s in enumerate(all_keys):
                key = f"scope_{j}"
                params[key] = s
                keys.append(f":{key}")
            conds.append(f"{col} IN ({', '.join(keys)})")

    dim_cols = _DM_DIM_COLUMNS[view]
    for i, f in enumerate(spec.filters):
        field = f["field"]
        op = f["op"]
        value = f["value"]
        col = _DM_FILTER_COLUMNS.get(view, {}).get(field)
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


def _build_dm_metric_query(
    kind: str,
    view: str,
    metric_ids: list[str],
    spec: ValidatedSpec,
    derived_ids: list[str],
    *,
    fact_columns: dict[str, frozenset[str]] | None = None,
    dim_display: dict[str, dict[str, str]] | None = None,
) -> CompiledQuery:
    """编译一条只读 DM 指标视图查询（metric_id 行式：metric_value/event_count）。"""
    params: dict[str, Any] = {}
    dim_cols = _DM_DIM_COLUMNS[view]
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

    metric_phs = []
    for j, mid in enumerate(metric_ids):
        key = f"metric_{j}"
        params[key] = mid
        metric_phs.append(f":{key}")
    select_parts.append("metric_id")
    select_parts.append("SUM(metric_value) AS metric_value")
    select_parts.append("SUM(event_count) AS event_count")

    conds = _dm_where_clause(view, spec, params, fact_columns, dim_display)
    conds.append(f"metric_id IN ({', '.join(metric_phs)})")
    where_sql = f" WHERE {' AND '.join(conds)}" if conds else ""
    group_sql = (
        " GROUP BY metric_id, " + ", ".join(group_parts)
        if group_parts
        else " GROUP BY metric_id"
    )
    order_sql = _dm_order_sql(spec, metric_ids, dim_cols, params)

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
        kind=kind,
        metric_ids=metric_ids,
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
    """编译一条库存快照余额查询（dm_inventory_snapshot_events 事件行上聚合）。

    快照是「截至某时点的余额」，不是期间聚合：DM 只投影只读事件行，
    余额口径（收发方向）留在受控聚合表达式里，SQL 只引用 DM 视图。
    """
    params: dict[str, Any] = {}
    dim_cols = _DM_DIM_COLUMNS[view]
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

    conds = _dm_where_clause(view, spec, params, fact_columns, dim_display)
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

    cash_ids, inv_ids, derived_ids = _base_metrics(spec.metric_ids)
    queries: list[CompiledQuery] = []

    if cash_ids:
        for view in (DM_PAYMENT_VIEW, DM_REFUND_VIEW):
            view_ids = [m for m in cash_ids if _CASH_METRIC_VIEWS[m] == view]
            if not view_ids:
                continue
            _require_view(view, fact_columns)
            queries.append(
                _build_dm_metric_query(
                    "cash",
                    view,
                    view_ids,
                    spec,
                    derived_ids,
                    fact_columns=fact_columns,
                    dim_display=dim_display,
                )
            )

    if inv_ids:
        flow_ids = [m for m in inv_ids if m in INVENTORY_FLOW_METRICS]
        snap_ids = [m for m in inv_ids if m in INVENTORY_SNAPSHOT_METRICS]
        if flow_ids:
            _require_view(DM_INVENTORY_METRIC_VIEW, fact_columns)
            queries.append(
                _build_dm_metric_query(
                    "inventory",
                    DM_INVENTORY_METRIC_VIEW,
                    flow_ids,
                    spec,
                    derived_ids,
                    fact_columns=fact_columns,
                    dim_display=dim_display,
                )
            )
        for mid in snap_ids:
            _require_view(DM_SNAPSHOT_VIEW, fact_columns)
            queries.append(
                _build_dm_snapshot_query(
                    DM_SNAPSHOT_VIEW,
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

    这是 `get_records` 下钻的数据来源，只读 dm_cash_records（D0 Task 3）：
    不再回落 DWD/原始事件表。

    **关键：与主查询共用同一套 WHERE 语义** —— 期间（attributed_date，
    与 DM 现金视图的归属口径对齐）、筛选、身份数据范围一字不差。
    下钻不可能超出授权范围。
    """
    view = DM_CASH_RECORDS_VIEW
    _require_view(view, fact_columns)

    params: dict[str, Any] = {}
    conds = _dm_where_clause(view, spec, params, fact_columns, dim_display)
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
