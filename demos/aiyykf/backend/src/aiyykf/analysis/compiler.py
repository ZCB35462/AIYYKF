"""ValidatedSpec → parameterized read-only SQL (T06).

Only controlled identifiers and bound parameters — never free SQL/expressions.
Simplified schema (T03): cash_events / inventory_events. Amounts in integer cents.
Period windows are left-closed right-open: occurred_at >= start AND occurred_at < end.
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
CASH_TABLE = "cash_events"
INVENTORY_TABLE = "inventory_events"

# --- T40 分层 ---------------------------------------------------------------
# ADS 应用层是口径的唯一出口。编译器只允许查 ads_ 表 —— 这是数仓分层
# 最直接的价值：LLM 不直接扫 ODS/明细，口径的正确性由数据侧闭环。
ADS_CASH_TABLE = "ads_cash_metric"
ADS_INVENTORY_TABLE = "ads_inventory_metric"
DWD_CASH_TABLE = "dwd_cash_fact"
DWD_INVENTORY_TABLE = "dwd_inventory_fact"

# ADS 表的维度列 -> 输出别名（编译器按需取列）
ADS_CASH_DIM_COLUMNS: dict[str, str] = {
    "region": "region_code",
    "channel": "channel",
    "branch": "branch_code",
    "store": "store_code",
    "sku": "sku_code",
}
ADS_INVENTORY_DIM_COLUMNS: dict[str, str] = {
    "region": "region_code",
    "sku": "sku_id",
    "location": "location_id",
}



# metric_id -> (fact kind, select expression over the fact table)
# Expressions are templates with only whitelisted identifiers.
#
# T40: 这些模板**降级为 ADS 的兜底实现** —— 只在数据集里没有 ads_ 表时
# （老 schema / toy 模板）才使用，且必须留 warning（见 executor 的降级提示）。
# 正常路径下口径在 ADS 层的数据里，编译器不参与口径计算。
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

# Snapshot balance at as_of (simplified schema has no inventory_status split).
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

# Dimension registry: dim -> (fact column, dim table, code col, name col)。
# dim table 为 None 表示无维表（channel 用 CASE 出中文；location 编码即业务名）。
# 编译器仅当执行器确认 dim 表存在时才 JOIN（toy/老库无维表 → COALESCE 透传编码）。
_DIM_META: dict[str, dict[str, tuple[str, str | None, str | None, str | None]]] = {
    CASH_TABLE: {
        "channel": ("channel", None, None, None),
        "region": ("region_code", "dim_region", "region_code", "region_name"),
        "branch": ("branch_code", "dim_branch", "branch_code", "branch_name"),
        "store": ("store_code", "dim_store", "store_code", "store_name"),
        "sku": ("sku_code", "dim_sku", "sku_code", "sku_name"),
    },
    INVENTORY_TABLE: {
        "sku": ("sku_id", "dim_sku", "sku_code", "sku_name"),
        "location": ("location_id", None, None, None),
        "region": ("region_code", "dim_region", "region_code", "region_name"),
    },

    DWD_INVENTORY_TABLE: {
        "sku": ("sku_id", "dim_sku", "sku_code", "sku_name"),
        "location": ("location_id", None, None, None),
        "region": ("region_code", "dim_region", "region_code", "region_name"),
    },

    # DWD 明细层：维度与原始事件层同义。
    # **下钻要用它** —— ADS 的 business_date 是归属日，退款改按支付期归属时
    # 它与 occurred_at 不同；下钻必须与主查询同一套日期语义，否则明细对不上总数。
    DWD_CASH_TABLE: {
        "channel": ("channel", None, None, None),
        "region": ("region_code", "dim_region", "region_code", "region_name"),
        "branch": ("branch_code", "dim_branch", "branch_code", "branch_name"),
        "store": ("store_code", "dim_store", "store_code", "store_name"),
        "sku": ("sku_code", "dim_sku", "sku_code", "sku_name"),
    },
    # ADS 应用层：维度编码与明细层同义，联查维表出中文名。
    ADS_CASH_TABLE: {
        "channel": ("channel", None, None, None),
        "region": ("region_code", "dim_region", "region_code", "region_name"),
        "branch": ("branch_code", "dim_branch", "branch_code", "branch_name"),
        "store": ("store_code", "dim_store", "store_code", "store_name"),
        "sku": ("sku_code", "dim_sku", "sku_code", "sku_name"),
    },
    ADS_INVENTORY_TABLE: {
        "sku": ("sku_id", "dim_sku", "sku_code", "sku_name"),
        "location": ("location_id", None, None, None),
        "region": ("region_code", "dim_region", "region_code", "region_name"),
    },
}

# Dimension name -> column, per fact table. Unmapped dimensions must not compile.
DIMENSION_COLUMNS: dict[str, dict[str, str]] = {
    table: {dim: meta[0] for dim, meta in dims.items()}
    for table, dims in _DIM_META.items()
}

# Filter field -> column, per fact table（标量字段 + 维度字段）。
FILTER_COLUMNS: dict[str, dict[str, str]] = {
    CASH_TABLE: {
        "amount_cent": "amount_cent",
        "occurred_at": "occurred_at",
        "pay_time": "occurred_at",
        "refund_time": "occurred_at",
        **{dim: meta[0] for dim, meta in _DIM_META[CASH_TABLE].items()},
    },
    INVENTORY_TABLE: {
        "qty": "qty",
        "occurred_at": "occurred_at",
        **{dim: meta[0] for dim, meta in _DIM_META[INVENTORY_TABLE].items()},
    },
    # T36: DWD 明细层要能被筛选 —— 下钻与主查询共用同一套 WHERE 编译。
    # 现金侧的期间列是 attributed_date（归属日），与 ADS 口径一致。
    DWD_CASH_TABLE: {
        "amount_cent": "amount_cent",
        "occurred_at": "attributed_date",
        "pay_time": "attributed_date",
        "refund_time": "attributed_date",
        **{dim: meta[0] for dim, meta in _DIM_META[DWD_CASH_TABLE].items()},
    },
    DWD_INVENTORY_TABLE: {
        "qty": "qty",
        "occurred_at": "occurred_at",
        "business_date": "business_date",
        **{dim: meta[0] for dim, meta in _DIM_META[DWD_INVENTORY_TABLE].items()},
    },
    ADS_CASH_TABLE: {
        "business_date": "business_date",
        "amount_cent": "metric_value",
        **{dim: meta[0] for dim, meta in _DIM_META[ADS_CASH_TABLE].items()},
    },
    ADS_INVENTORY_TABLE: {
        "business_date": "business_date",
        "qty": "metric_value",
        **{dim: meta[0] for dim, meta in _DIM_META[ADS_INVENTORY_TABLE].items()},
    },
}

# 每张事实表的**期间列**。
#
# T36: 现金侧 ADS 的 business_date 是**归属日**（attributed_date），
# 不是发生日 —— 退款改按支付期归属时两者就不同了。
# 下钻查询必须与主查询用同一套日期语义，否则明细加总对不上总数。
PERIOD_COLUMNS: dict[str, str] = {
    CASH_TABLE: "occurred_at",
    INVENTORY_TABLE: "occurred_at",
    DWD_CASH_TABLE: "attributed_date",
    DWD_INVENTORY_TABLE: "occurred_at",
}

# channel 筛选值中文名 → 编码（rows 已输出中文，柱图点击带着中文回来）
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
    kind: str  # cash | inventory
    derived_metric_ids: tuple[str, ...] = ()
    group_by: tuple[str, ...] = ()
    # T40: 编译产物落在哪一层。ads = 口径唯一出口；fact = 老数据集兜底。
    layer: str = "fact"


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


def _where_clause(
    table: str,
    spec: ValidatedSpec,
    params: dict[str, Any],
    dim_tables: frozenset[str] = frozenset(),
    fact_columns: dict[str, frozenset[str]] | None = None,
) -> tuple[list[str], set[str]]:
    conds: list[str] = []
    used_dim_tables: set[str] = set()

    def _require_column(col: str) -> None:
        # 执行器传入的库表实际列（toy/老 schema 没有 v2 新维度列 → 编译期 400，
        # 不留到 sqlite 执行期 500）
        if fact_columns is not None and col not in fact_columns.get(table, frozenset()):
            raise CompileError(
                "DIM_UNAVAILABLE",
                f"当前数据集 {table} 无 {col} 列（老 schema），拒绝编译",
            )

    period_col = PERIOD_COLUMNS.get(table, "occurred_at")
    _assert_ident(period_col)
    if fact_columns is not None and period_col not in fact_columns.get(
        table, frozenset()
    ):
        raise CompileError(
            "PERIOD_COLUMN_MISSING",
            f"当前数据集 {table} 无 {period_col} 列，无法按期间过滤；拒绝执行",
        )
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

    # C1: enforce identity data scopes at SQL level when region column exists.
    if spec.scope_data:
        col = FILTER_COLUMNS.get(table, {}).get("region")
        if col is None:
            raise CompileError(
                "SCOPE_NOT_ENFORCEABLE",
                f"{table} 无 region 列，无法按身份范围过滤；拒绝执行以免越权",
            )
        if fact_columns is not None and col not in fact_columns.get(table, frozenset()):
            raise CompileError(
                "SCOPE_NOT_ENFORCEABLE",
                f"当前数据集 {table} 无 {col} 列，无法按身份范围过滤；拒绝执行以免越权",
            )
        _assert_ident(col)
        scopes = list(spec.scope_data)
        col_scope = f"{table}.{col}"  # dim 表有同名列，JOIN 后须限定
        if "CN-ALL" in scopes or "*" in scopes:
            pass  # 全局范围：不加 region 过滤（CN-ALL 为全局范围约定）
        else:
            # CN-ALL 合成行对任何有范围的身份可见（C1 注释原意）
            all_keys = scopes + ["CN-ALL"]
            keys = []
            for j, s in enumerate(all_keys):
                key = f"scope_{j}"
                params[key] = s
                keys.append(f":{key}")
            conds.append(f"{col_scope} IN ({', '.join(keys)})")

    for i, f in enumerate(spec.filters):
        field = f["field"]
        op = f["op"]
        value = f["value"]
        col = FILTER_COLUMNS.get(table, {}).get(field)
        if col is None:
            raise CompileError(
                "DIM_UNAVAILABLE",
                f"简化数据模型中 {table} 无字段 {field}，拒绝编译",
            )
        _assert_ident(col)
        _require_column(col)
        # 维度列带表名限定（dim 表有同名列，JOIN 后裸列名会 ambiguous）
        col_ref = f"{table}.{col}" if field in _DIM_META.get(table, {}) else col
        # 维度筛选双兼容：值既可是编码也可是中文名（rows 输出中文后，柱图点击/
        # 模型参数两种形态都会出现）
        meta = _DIM_META.get(table, {}).get(field)
        dim_table = meta[1] if meta else None

        def _dim_value_cond(ph: str) -> str:
            if dim_table and dim_table in dim_tables:
                code_col, name_col = meta[2], meta[3]
                _assert_ident(code_col)
                _assert_ident(name_col)
                used_dim_tables.add(dim_table)
                return (
                    f"({col_ref} = :{ph} OR {col_ref} IN "
                    f"(SELECT {code_col} FROM {dim_table} WHERE {name_col} = :{ph}))"
                )
            if field == "channel" and table == CASH_TABLE:
                cn = _CHANNEL_CN_TO_CODE.get(str(value), value)
                params[f"{ph}_cn"] = cn
                return f"({col_ref} = :{ph} OR {col_ref} = :{ph}_cn)"
            return f"{col_ref} = :{ph}"

        if op == "in":
            if not isinstance(value, (list, tuple)) or not value:
                raise CompileError("BAD_FILTER", "in 操作符需要非空列表值")
            phs = []
            for j, item in enumerate(value):
                key = f"f{i}_{j}"
                params[key] = item
                phs.append(f":{key}")
            if dim_table and dim_table in dim_tables:
                code_col, name_col = meta[2], meta[3]
                _assert_ident(code_col)
                _assert_ident(name_col)
                used_dim_tables.add(dim_table)
                conds.append(
                    f"({col_ref} IN ({', '.join(phs)}) OR {col_ref} IN "
                    f"(SELECT {code_col} FROM {dim_table} WHERE {name_col} IN ({', '.join(phs)})))"
                )
            elif field == "channel" and table == CASH_TABLE:
                phs_cn = []
                for j, item in enumerate(value):
                    params[f"f{i}_{j}_cn"] = _CHANNEL_CN_TO_CODE.get(str(item), item)
                    phs_cn.append(f":f{i}_{j}_cn")
                conds.append(
                    f"({col_ref} IN ({', '.join(phs)}) OR {col_ref} IN ({', '.join(phs_cn)}))"
                )
            else:
                conds.append(f"{col_ref} IN ({', '.join(phs)})")
        elif op in _OP_SQL:
            key = f"f{i}"
            params[key] = value
            conds.append(_OP_SQL[op].format(col=col_ref, ph=f":{key}"))
            if op == "eq":
                # eq 命中维度时叠加中文名/编码兼容（in 路径上方已处理）
                cond = _dim_value_cond(key)
                if cond != f"{col_ref} = :{key}":
                    conds[-1] = cond
        else:
            raise CompileError("UNSUPPORTED_OP", f"不支持的操作符: {op}")
    return conds, used_dim_tables


def _select_alias(metric_id: str) -> str:
    # M01 -> m01 — controlled because metric ids are validated against catalog
    if not re.match(r"^M\d{2}$", metric_id):
        raise CompileError("BAD_IDENTIFIER", f"非法指标标识: {metric_id}")
    return metric_id.lower()


def _build_fact_query(
    kind: str,
    table: str,
    metric_exprs: dict[str, str],
    metric_ids: list[str],
    spec: ValidatedSpec,
    dim_tables: frozenset[str] = frozenset(),
    fact_columns: dict[str, frozenset[str]] | None = None,
) -> CompiledQuery:
    params: dict[str, Any] = {}
    dim_cols = DIMENSION_COLUMNS[table]
    select_parts: list[str] = []
    group_parts: list[str] = []
    join_parts: list[str] = []
    used_tables: set[str] = set()

    for dim in spec.group_by:
        col = dim_cols.get(dim)
        if col is None:
            raise CompileError(
                "DIM_UNAVAILABLE",
                f"简化数据模型中 {table} 不支持维度 {dim}，拒绝编译",
            )
        _assert_ident(col)
        # 库表实际列校验（老 schema 无 v2 维度列 → 编译期 400）
        if fact_columns is not None and col not in fact_columns.get(table, frozenset()):
            raise CompileError(
                "DIM_UNAVAILABLE",
                f"当前数据集 {table} 无 {col} 列（老 schema），不支持维度 {dim}",
            )
        meta = _DIM_META[table][dim]
        dim_table, code_col, name_col = meta[1], meta[2], meta[3]
        if dim_table and dim_table in dim_tables:
            # 维度表联查取中文名；编码缺失时 COALESCE 透传（老数据不破）。
            # 事实侧列带表名限定（dim 表有同名列）
            alias = f"d_{dim}"
            if dim_table not in used_tables:
                _assert_ident(dim_table)
                _assert_ident(code_col)
                _assert_ident(name_col)
                join_parts.append(
                    f" LEFT JOIN {dim_table} {alias} "
                    f"ON {alias}.{code_col} = {table}.{col}"
                )
                used_tables.add(dim_table)
            expr = f"COALESCE({alias}.{name_col}, {table}.{col})"
            select_parts.append(f"{expr} AS {_assert_ident(dim)}")
            group_parts.append(expr)
        elif dim == "channel" and table == CASH_TABLE:
            # channel 无维表：CASE 出中文（编码↔中文名 1:1，按表达式分组等价）
            expr = (
                "CASE channel WHEN 'online' THEN '线上' WHEN 'offline' THEN '线下' "
                "ELSE channel END"
            )
            select_parts.append(f"{expr} AS channel")
            group_parts.append(expr)
        else:
            group_parts.append(col)
            select_parts.append(f"{col} AS {_assert_ident(dim)}")

    for mid in metric_ids:
        expr = metric_exprs[mid]
        select_parts.append(f"{expr} AS {_select_alias(mid)}")

    select_parts.append("COUNT(*) AS event_count")

    conds, filter_dim_tables = _where_clause(table, spec, params, dim_tables, fact_columns)
    where_sql = f" WHERE {' AND '.join(conds)}" if conds else ""

    group_sql = ""
    if group_parts:
        group_sql = f" GROUP BY {', '.join(group_parts)}"

    order_sql = ""
    if spec.order_by:
        order_bits = []
        for o in spec.order_by:
            field = o["field"]
            direction = "DESC" if o["direction"] == "desc" else "ASC"
            if field in DERIVED_METRICS:
                # I2: derived metrics are never SQL columns — reject always
                raise CompileError(
                    "BAD_ORDER",
                    f"派生指标 {field} 不可直接用于 SQL 排序",
                )
            if field in metric_ids:
                order_bits.append(f"{_select_alias(field)} {direction}")
            elif field in dim_cols:
                # 按输出别名排序（中文名），而非底层编码列
                order_bits.append(f"{_assert_ident(field)} {direction}")
            else:
                raise CompileError("BAD_ORDER", f"无法排序字段: {field}")
        if order_bits:
            order_sql = f" ORDER BY {', '.join(order_bits)}"

    limit_sql = " LIMIT :row_limit"
    params["row_limit"] = int(spec.limit)

    sql = (
        f"SELECT {', '.join(select_parts)} "
        f"FROM {_assert_ident(table)}"
        f"{''.join(join_parts)}{where_sql}{group_sql}{order_sql}{limit_sql}"
    )
    payload = json.dumps(
        {"sql": sql, "params": params, "kind": kind, "metrics": metric_ids},
        sort_keys=True,
        default=str,
    )
    query_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return CompiledQuery(
        sql=sql,
        params=params,
        allowed_tables=(table, *sorted(used_tables | filter_dim_tables)),
        query_hash=query_hash,
        metric_ids=tuple(metric_ids),
        kind=kind,
        derived_metric_ids=tuple(m for m in spec.metric_ids if m in DERIVED_METRICS),
        group_by=tuple(str(g) for g in spec.group_by),
    )



def _build_ads_query(
    kind: str,
    table: str,
    metric_ids: list[str],
    spec: ValidatedSpec,
    dim_tables: frozenset[str] = frozenset(),
    fact_columns: dict[str, frozenset[str]] | None = None,
) -> CompiledQuery:
    """编译一条只读 ADS 应用层的查询。

    ADS 表按 (metric_id, 业务日期, 维度...) 一行存放，所以这里不再是
    "SUM(CASE WHEN ...)"，而是 "WHERE metric_id IN (...) GROUP BY 维度"。
    口径已经算在数据里，编译器只负责查。
    """
    params: dict[str, Any] = {}
    dim_cols = (
        ADS_CASH_DIM_COLUMNS if kind == "cash" else ADS_INVENTORY_DIM_COLUMNS
    )
    select_parts: list[str] = []
    group_parts: list[str] = []
    join_parts: list[str] = []
    used_tables: set[str] = set()

    for dim in spec.group_by:
        col = dim_cols.get(dim)
        if col is None:
            raise CompileError(
                "DIM_UNAVAILABLE",
                f"应用指标层 {table} 不支持维度 {dim}，拒绝编译",
            )
        _assert_ident(col)
        if fact_columns is not None and col not in fact_columns.get(table, frozenset()):
            raise CompileError(
                "DIM_UNAVAILABLE",
                f"当前数据集 {table} 无 {col} 列，不支持维度 {dim}",
            )
        meta = _DIM_META.get(table, {}).get(dim)
        # _DIM_META 的值是 (事实列, 维表, 编码列, 名称列) 四元组。
        dim_table, code_col, name_col = (meta[1], meta[2], meta[3]) if meta else (None, None, None)
        if dim_table and dim_table in dim_tables:
            alias = f"d_{dim}"
            if dim_table not in used_tables:
                _assert_ident(dim_table)
                _assert_ident(code_col)
                _assert_ident(name_col)
                join_parts.append(
                    f" LEFT JOIN {dim_table} {alias} "
                    f"ON {alias}.{code_col} = {table}.{col}"
                )
                used_tables.add(dim_table)
            expr = f"COALESCE({alias}.{name_col}, {table}.{col})"
            select_parts.append(f"{expr} AS {_assert_ident(dim)}")
            group_parts.append(expr)
        elif dim == "channel" and kind == "cash":
            expr = (
                "CASE channel WHEN 'online' THEN '线上' WHEN 'offline' THEN '线下' "
                "ELSE channel END"
            )
            select_parts.append(f"{expr} AS channel")
            group_parts.append(expr)
        else:
            group_parts.append(col)
            select_parts.append(f"{col} AS {_assert_ident(dim)}")

    # ADS 上每个指标一行；一次查询把要的指标都取出来，再按 metric_id 拆回别名。
    metric_phs = []
    for j, mid in enumerate(metric_ids):
        key = f"metric_{j}"
        params[key] = mid
        metric_phs.append(f":{key}")
    select_parts.append("metric_id")
    select_parts.append("SUM(metric_value) AS metric_value")
    select_parts.append("SUM(event_count) AS event_count")

    conds: list[str] = []
    used_dim_tables: set[str] = set()

    # 期间：ADS 的 business_date 是归属日（YYYY-MM-DD），与查询区间同粒度，
    # 所以这里就是普通的左闭右开日期过滤 —— 查询路径直接落在预聚合上。
    if spec.period is not None:
        params["period_start"] = str(spec.period.get("start") or "")
        params["period_end"] = str(spec.period.get("end") or "")
        conds.append("business_date >= :period_start")
        conds.append("business_date < :period_end")
    elif spec.as_of is not None:
        params["as_of"] = str(spec.as_of)
        conds.append("business_date <= :as_of")

    # 权限：region 范围在 SQL 层收敛，与明细路径同一套语义。
    if spec.scope_data:
        if "CN-ALL" in spec.scope_data or "*" in spec.scope_data:
            pass
        else:
            keys = []
            for j, s in enumerate(list(spec.scope_data) + ["CN-ALL"]):
                key = f"scope_{j}"
                params[key] = s
                keys.append(f":{key}")
            conds.append(f"{table}.region_code IN ({', '.join(keys)})")

    # 维度筛选：只支持 ADS 上确实有的维度列。
    # 维度值编码/中文名双兼容（与明细路径同一套语义）：rows 输出中文名，
    # 柱图点击和模型参数两种形态都会出现。
    for i, f in enumerate(spec.filters):
        field = f["field"]
        op = f["op"]
        value = f["value"]
        col = dim_cols.get(field)
        if col is None:
            raise CompileError(
                "DIM_UNAVAILABLE",
                f"应用指标层 {table} 无维度 {field}，拒绝编译",
            )
        _assert_ident(col)
        col_ref = f"{table}.{col}"
        if op == "in":
            if not isinstance(value, (list, tuple)) or not value:
                raise CompileError("BAD_FILTER", "in 操作符需要非空列表值")
            phs = []
            for j, item in enumerate(value):
                key = f"f{i}_{j}"
                params[key] = item
                phs.append(f":{key}")
            meta = _DIM_META.get(table, {}).get(field)
            dim_table = meta[1] if meta else None
            if dim_table and dim_table in dim_tables:
                code_col, name_col = meta[2], meta[3]
                _assert_ident(code_col)
                _assert_ident(name_col)
                used_dim_tables.add(dim_table)
                conds.append(
                    f"({col_ref} IN ({', '.join(phs)}) OR {col_ref} IN "
                    f"(SELECT {code_col} FROM {dim_table} WHERE {name_col} IN ({', '.join(phs)})))"
                )
            elif field == "channel" and kind == "cash":
                cn_phs = []
                for j, item in enumerate(value):
                    params[f"f{i}_{j}_cn"] = _CHANNEL_CN_TO_CODE.get(str(item), item)
                    cn_phs.append(f":f{i}_{j}_cn")
                conds.append(
                    f"({col_ref} IN ({', '.join(phs)}) OR {col_ref} IN ({', '.join(cn_phs)}))"
                )
            else:
                conds.append(f"{col_ref} IN ({', '.join(phs)})")
        elif op in _OP_SQL:
            key = f"f{i}"
            params[key] = value
            cond = _OP_SQL[op].format(col=col_ref, ph=f":{key}")
            if op == "eq":
                # 值既可是编码也可是中文名（与明细路径同一套语义）。
                meta = _DIM_META.get(table, {}).get(field)
                dim_table = meta[1] if meta else None
                if dim_table and dim_table in dim_tables:
                    code_col, name_col = meta[2], meta[3]
                    _assert_ident(code_col)
                    _assert_ident(name_col)
                    used_dim_tables.add(dim_table)
                    cond = (
                        f"({col_ref} = :{key} OR {col_ref} IN "
                        f"(SELECT {code_col} FROM {dim_table} WHERE {name_col} = :{key}))"
                    )
                elif field == "channel" and kind == "cash":
                    params[f"{key}_cn"] = _CHANNEL_CN_TO_CODE.get(str(value), value)
                    cond = f"({col_ref} = :{key} OR {col_ref} = :{key}_cn)"
            conds.append(cond)
        else:
            raise CompileError("UNSUPPORTED_OP", f"不支持的操作符: {op}")

    conds.append(f"metric_id IN ({', '.join(metric_phs)})")

    where_sql = f" WHERE {' AND '.join(conds)}" if conds else ""
    group_sql = f" GROUP BY {', '.join(group_parts)}" if group_parts else ""
    group_sql = (
        " GROUP BY metric_id, " + ", ".join(group_parts) if group_parts else " GROUP BY metric_id"
    )

    order_sql = ""
    if spec.order_by:
        bits = []
        for o in spec.order_by:
            field = o["field"]
            direction = "DESC" if o["direction"] == "desc" else "ASC"
            if field in DERIVED_METRICS:
                raise CompileError("BAD_ORDER", f"派生指标 {field} 不可直接用于 SQL 排序")
            if field in metric_ids:
                bits.append(f"metric_value {direction}")
            elif field in dim_cols:
                bits.append(f"{_assert_ident(field)} {direction}")
            else:
                raise CompileError("BAD_ORDER", f"无法排序字段: {field}")
        if bits:
            order_sql = f" ORDER BY {', '.join(bits)}"

    params["row_limit"] = int(spec.limit)
    limit_sql = " LIMIT :row_limit"

    sql = (
        f"SELECT {', '.join(select_parts)} "
        f"FROM {_assert_ident(table)}"
        f"{''.join(join_parts)}{where_sql}{group_sql}{order_sql}{limit_sql}"
    )
    payload = json.dumps(
        {"sql": sql, "params": params, "kind": kind, "metrics": metric_ids, "layer": "ads"},
        sort_keys=True,
        default=str,
    )
    query_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return CompiledQuery(
        sql=sql,
        params=params,
        allowed_tables=(table, *sorted(used_tables | used_dim_tables)),
        query_hash=query_hash,
        metric_ids=tuple(metric_ids),
        kind=kind,
        derived_metric_ids=tuple(m for m in spec.metric_ids if m in DERIVED_METRICS),
        group_by=tuple(str(g) for g in spec.group_by),
        layer="ads",
    )

def compile_query(
    spec: ValidatedSpec,
    *,
    dim_tables: frozenset[str] = frozenset(),
    fact_columns: dict[str, frozenset[str]] | None = None,
) -> list[CompiledQuery]:
    """Compile a validated spec into one or more parameterized SELECTs.

    Never interpolates user values; identifiers come only from whitelists.
    Derived metrics (M03/M06/...) are computed in the executor from bases.
    dim_tables：执行器从 sqlite_master 探测的可用维表（缺表时编码透传，不 JOIN）。
    """
    if not spec.metric_ids:
        raise CompileError("EMPTY_METRICS", "metric_ids 不能为空")

    cash_ids, inv_ids, derived_ids = _base_metrics(spec.metric_ids)
    queries: list[CompiledQuery] = []

    # T40: 优先查 ADS 应用层（口径唯一出口）。只有当数据集里真的没有 ADS 表
    # （老 schema / toy 模板）时才回落到明细表 —— 回落必须留痕，见 executor。
    # 注意：fact_columns 的 key 恒定存在，缺表时值是空 frozenset，
    # 所以判据是"列数 > 0"而不是"key 在不在"。
    def _has_table(name: str) -> bool:
        return bool((fact_columns or {}).get(name))

    available = set(fact_columns or {})

    if cash_ids and _has_table(ADS_CASH_TABLE):
        queries.append(
            _build_ads_query(
                "cash",
                ADS_CASH_TABLE,
                cash_ids,
                spec,
                dim_tables,
                fact_columns,
            )
        )
    elif cash_ids:
        queries.append(
            _build_fact_query(
                "cash",
                CASH_TABLE,
                CASH_METRICS,
                cash_ids,
                spec,
                dim_tables,
                fact_columns,
            )
        )

    if inv_ids:
        snapshot_ids = [m for m in inv_ids if m in INVENTORY_SNAPSHOT_METRICS]
        flow_ids = [m for m in inv_ids if m in INVENTORY_FLOW_METRICS]
        # 快照指标（M14/M15）在 ADS 里没有对应物：它们是"截至某时点的余额"，
        # 不是期间聚合。快照留在 DWD 明细上算。
        if snapshot_ids:
            # 快照指标在 ADS 无对应物：优先 DWD 明细，DWD 不存在时回落原始事件表。
            snapshot_table = (
                DWD_INVENTORY_TABLE
                if _has_table(DWD_INVENTORY_TABLE)
                else INVENTORY_TABLE
            )
            queries.append(
                _build_fact_query(
                    "inventory",
                    snapshot_table,
                    INVENTORY_SNAPSHOT_METRICS,
                    snapshot_ids,
                    spec,
                    dim_tables,
                    fact_columns,
                )
            )
        if flow_ids:
            if _has_table(ADS_INVENTORY_TABLE):
                queries.append(
                    _build_ads_query(
                        "inventory",
                        ADS_INVENTORY_TABLE,
                        flow_ids,
                        spec,
                        dim_tables,
                        fact_columns,
                    )
                )
            else:
                queries.append(
                    _build_fact_query(
                        "inventory",
                        INVENTORY_TABLE,
                        INVENTORY_FLOW_METRICS,
                        flow_ids,
                        spec,
                        dim_tables,
                        fact_columns,
                    )
                )

    if not queries and derived_ids:
        raise CompileError(
            "MISSING_BASE", f"派生指标 {derived_ids} 缺少基础指标查询"
        )
    return queries


# --- T36: record_refs 下钻查询 -------------------------------------------

def compile_record_ref_query(
    spec: ValidatedSpec,
    *,
    dim_tables: frozenset[str] = frozenset(),
    fact_columns: dict[str, frozenset[str]] | None = None,
) -> CompiledQuery:
    """Compile a query that returns the **event ids** behind a query result.

    这是 `get_records` 下钻的数据来源。

    **关键：它复用完全相同的 `_where_clause`** —— 期间、筛选、身份数据范围
    一字不差。所以下钻不可能超出授权范围：
    如果主查询只能看到自己区域的数据，下钻也只能看到那些事件的 id。

    口径的事实表优先用 DWD（有 `event_id` 与归属期），
    没有 DWD 时回落到原始事件表。
    """
    table = CASH_TABLE
    if fact_columns is not None and fact_columns.get(DWD_CASH_TABLE):
        table = DWD_CASH_TABLE

    params: dict[str, Any] = {}
    conds, used_dim_tables = _where_clause(
        table,
        spec,
        params,
        dim_tables,
        fact_columns,
    )
    where_sql = f" WHERE {' AND '.join(conds)}" if conds else ""
    params["row_limit"] = 200
    sql = (
        f"SELECT event_id FROM {_assert_ident(table)}"
        f"{where_sql} ORDER BY event_id LIMIT :row_limit"
    )
    payload = json.dumps(
        {"sql": sql, "params": params, "kind": "record_refs"},
        sort_keys=True,
        default=str,
    )
    return CompiledQuery(
        sql=sql,
        params=params,
        allowed_tables=(table,),
        query_hash=hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        metric_ids=(),
        kind="record_refs",
        derived_metric_ids=(),
        group_by=(),
    )
