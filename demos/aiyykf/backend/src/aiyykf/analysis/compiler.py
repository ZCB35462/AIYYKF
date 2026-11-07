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

# metric_id -> (fact kind, select expression over the fact table)
# Expressions are templates with only whitelisted identifiers.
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

    if spec.period is not None:
        start = spec.period.get("start")
        end = spec.period.get("end")
        params["period_start"] = start
        params["period_end"] = end
        # left-closed right-open
        conds.append("occurred_at >= :period_start")
        conds.append("occurred_at < :period_end")
    elif spec.as_of is not None:
        params["as_of"] = spec.as_of
        conds.append("occurred_at <= :as_of")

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

    if cash_ids:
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
        if snapshot_ids:
            queries.append(
                _build_fact_query(
                    "inventory",
                    INVENTORY_TABLE,
                    INVENTORY_SNAPSHOT_METRICS,
                    snapshot_ids,
                    spec,
                    dim_tables,
                    fact_columns,
                )
            )
        if flow_ids:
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
