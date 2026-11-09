"""SQL parse + allowlist gate (I4) — run after compile_query, before sqlite execute.

Uses sqlglot to parse, then enforces a structural allowlist:
- exactly one statement, must be a SELECT (optional WITH)
- no ATTACH/PRAGMA/INSERT/UPDATE/DELETE/DROP/UNION/comment smuggling
- only known table names (plus CTE aliases defined in the same statement);
  caller-supplied allowed_tables may only narrow DEFAULT_ALLOWED_TABLES, never expand
- no schema/catalog-qualified table names (M-1)
- only :name parameter placeholders
- only whitelisted node/function types emitted by the compiler
"""

from __future__ import annotations

import re
from typing import Any, Iterable

import sqlglot
from sqlglot import exp

from .compiler import (
    ADS_CASH_TABLE,
    ADS_INVENTORY_TABLE,
    CASH_TABLE,
    DWD_CASH_TABLE,
    DWD_INVENTORY_TABLE,
    INVENTORY_TABLE,
    CompileError,
)
from ..data.dm_views import DM_CASH_VIEWS, DM_INVENTORY_VIEWS, DM_RECORD_VIEWS

# D0 Task 3：DM 消费视图是 ChatBI 的唯一数据消费入口。
# 通用守卫把它们当已知只读对象（内部测试/管理流程仍走 guard_sql/guard_compiled）；
# 公共执行点必须走 guard_chatbi_compiled —— 表集合强制落在 DM ∩ caller 交集内。
CHATBI_ALLOWED_VIEWS: frozenset[str] = frozenset(
    (*DM_CASH_VIEWS, *DM_INVENTORY_VIEWS, *DM_RECORD_VIEWS)
)

# 维度表（2026-10-24）：编译器 LEFT JOIN 取中文名；只读查找表，
# 与事实表一同固定在模块级白名单（调用方 allowed_tables 只能收窄不能扩）
DEFAULT_ALLOWED_TABLES: frozenset[str] = frozenset(
    {
        CASH_TABLE,
        INVENTORY_TABLE,
        # T40 四层：Agent 只读 ADS，DWD 供快照类指标，ODS/DWS 不进查询路径。
        ADS_CASH_TABLE,
        ADS_INVENTORY_TABLE,
        DWD_CASH_TABLE,
        DWD_INVENTORY_TABLE,
        "dim_region",
        "dim_branch",
        "dim_store",
        "dim_sku",
        # D0：已发布 DM 消费视图（公共入口只许查它们，见 guard_chatbi_compiled）
        *CHATBI_ALLOWED_VIEWS,
    }
)

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_COMMENT_MARKERS = ("--", "/*", "*/")

# AST node types the compiler may emit (plus safe WITH/CTE scaffolding).
# Anything else — Anonymous funcs, Union, Attach, Drop, Command, … — is rejected.
_ALLOWED_NODE_TYPES: frozenset[type] = frozenset(
    {
        exp.Select,
        exp.From,
        exp.Where,
        exp.Group,
        exp.Order,
        exp.Ordered,
        exp.Limit,
        exp.Alias,
        exp.Identifier,
        exp.Column,
        exp.Literal,
        exp.Placeholder,
        exp.Table,
        exp.TableAlias,
        exp.With,
        exp.CTE,
        exp.Star,
        exp.Distinct,
        exp.And,
        exp.Or,
        exp.Not,
        exp.EQ,
        exp.NEQ,
        exp.GT,
        exp.GTE,
        exp.LT,
        exp.LTE,
        exp.In,
        exp.Neg,
        exp.Null,
        exp.Boolean,
        exp.Paren,
        exp.Sum,
        exp.Count,
        exp.Min,
        exp.Max,
        exp.Coalesce,
        exp.Case,
        exp.If,
        # 维度中文名联查：LEFT JOIN 维表 + 筛选值编码/中文名兼容的 IN 子查询
        exp.Join,
        exp.Subquery,
    }
)

# sqlglot reports And/Or as Func subclasses; real SQL functions are limited via
# _ALLOWED_NODE_TYPES (Sum/Count/Coalesce/Case/If) — everything else is rejected.


def _reject(code_detail: str) -> None:
    raise CompileError("SQL_GUARD", f"SQL_GUARD: {code_detail}")


def _cte_names(tree: exp.Expression) -> set[str]:
    names: set[str] = set()
    for cte in tree.find_all(exp.CTE):
        alias = cte.args.get("alias")
        if alias is None:
            continue
        name = getattr(alias, "name", None) or getattr(alias, "this", None)
        if isinstance(name, str) and name:
            names.add(name)
        elif isinstance(name, exp.Identifier):
            names.add(name.name)
    return names


def guard_sql(
    sql: str,
    *,
    allowed_tables: Iterable[str] | None = None,
) -> None:
    """Raise CompileError('SQL_GUARD', …) when sql is not a safe single SELECT."""
    if not isinstance(sql, str) or not sql.strip():
        _reject("空 SQL")

    lowered = sql.lower()
    for marker in _COMMENT_MARKERS:
        if marker in sql or marker in lowered:
            _reject(f"禁止 SQL 注释/注释走私: {marker!r}")

    try:
        statements = sqlglot.parse(sql, read="sqlite")
    except Exception as exc:  # parse failure is a guard failure
        _reject(f"SQL 解析失败: {exc}")
        return  # pragma: no cover — _reject always raises

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        _reject(f"只允许单条 SELECT 语句, 得到 {len(statements)} 条")
    root = statements[0]

    if not isinstance(root, exp.Select):
        _reject(f"只允许 SELECT (可选 WITH), 根节点为 {type(root).__name__}")
    if isinstance(root, exp.Union) or root.find(exp.Union) is not None:
        _reject("禁止 UNION")

    # Caller list may only narrow DEFAULT_ALLOWED_TABLES — never expand it.
    if allowed_tables is None:
        tables_ok = DEFAULT_ALLOWED_TABLES
    else:
        tables_ok = DEFAULT_ALLOWED_TABLES & frozenset(allowed_tables)
    known = set(tables_ok) | _cte_names(root)

    for node in root.walk():
        ntype = type(node)
        if ntype not in _ALLOWED_NODE_TYPES:
            if isinstance(node, exp.Anonymous):
                _reject(f"禁止的 SQL 函数: {getattr(node, 'name', '?')}")
            if isinstance(node, exp.Func):
                _reject(f"禁止的 SQL 函数: {ntype.__name__}")
            _reject(f"禁止的 SQL 结构: {ntype.__name__}")
        if isinstance(node, exp.Anonymous):
            _reject(f"禁止的 SQL 函数: {getattr(node, 'name', '?')}")
        if isinstance(node, exp.Table):
            # M-1: reject schema/catalog qualification (db.table, catalog.db.table)
            if node.args.get("db") or node.args.get("catalog"):
                _reject(f"禁止限定表名: {node.sql()}")
            name = node.name
            if name not in known:
                _reject(f"未授权表: {name}")
        if isinstance(node, exp.Placeholder):
            # only :name form — this is the identifier without the colon
            ident = node.this
            if not isinstance(ident, str) or not _IDENT_RE.match(ident):
                _reject(f"仅允许 :name 占位符, 得到 {node.sql()!r}")
        if isinstance(node, exp.Star):
            parent = node.parent
            if not isinstance(parent, exp.Count):
                _reject("禁止 SELECT *; 仅允许 COUNT(*)")


def guard_compiled(
    sql: str,
    params: dict[str, Any] | None = None,
    *,
    allowed_tables: Iterable[str] | None = None,
) -> None:
    """Guard a compiled query: structural SQL allowlist + parameter names match placeholders."""
    guard_sql(sql, allowed_tables=allowed_tables)
    if params is None:
        return
    placeholders: set[str] = set()
    try:
        statements = [s for s in sqlglot.parse(sql, read="sqlite") if s is not None]
    except Exception as exc:  # pragma: no cover — guard_sql already parsed
        _reject(f"SQL 解析失败: {exc}")
        return
    if len(statements) == 1:
        for node in statements[0].find_all(exp.Placeholder):
            if isinstance(node.this, str):
                placeholders.add(node.this)
    extra = set(params) - placeholders
    missing = placeholders - set(params)
    if extra:
        _reject(f"参数未出现在 SQL 占位符中: {sorted(extra)}")
    if missing:
        _reject(f"SQL 占位符缺少绑定参数: {sorted(missing)}")


def guard_chatbi_compiled(
    sql: str,
    params: dict[str, Any],
    allowed_views: Iterable[str],
) -> None:
    """ChatBI 公共执行点守卫：SQL 表集合 ⊆ (DM 视图 ∩ caller 列表)。

    与通用 guard_compiled 的差别：表集合以**已发布 DM 视图**为上限，
    caller 的 allowed_views 只能收窄、不能放宽 —— 即使 caller 把物理表
    写进自己的列表，交集也会把它挡掉。公共入口（execute_queries、
    record_refs、get_records、反向找数）必须用这一条，不能拿通用
    guard_compiled 当 ChatBI 的安全边界。
    """
    views_ok = CHATBI_ALLOWED_VIEWS & frozenset(allowed_views)
    guard_compiled(sql, params, allowed_tables=views_ok)


__all__ = [
    "guard_sql",
    "guard_compiled",
    "guard_chatbi_compiled",
    "DEFAULT_ALLOWED_TABLES",
    "CHATBI_ALLOWED_VIEWS",
]
