"""A9: the SQL guard, tested on its own.

Plan 02 (T06) promised 'tests/test_sql_guard.py' and named it in the
acceptance command. The file never existed — the coverage was scattered
across 'test_review_fixes.py' and friends, so "the plan said to run this
file" was unrunnable.

This file makes that promise true, and pins the guard's contract directly:
the guard is the last line before a query reaches SQLite, so its refusals
have to be exact and its allowances have to be narrow.

The contract, in one line: **one SELECT, whitelisted tables, whitelisted
functions, bound parameters only.**
"""

from __future__ import annotations

import pytest

from aiyykf.analysis.compiler import CompileError
from aiyykf.analysis.sql_guard import (
    DEFAULT_ALLOWED_TABLES,
    guard_compiled,
    guard_sql,
)


def _expect_reject(sql: str, *, allowed_tables=None) -> str:
    with pytest.raises(CompileError) as exc:
        guard_sql(sql, allowed_tables=allowed_tables)
    return exc.value.message


# ---------------------------------------------------------------------------
# the happy path
# ---------------------------------------------------------------------------


def test_a_plain_select_is_allowed() -> None:
    guard_sql("SELECT amount_cent FROM cash_events")


def test_a_select_with_bound_parameters_is_allowed() -> None:
    guard_sql("SELECT amount_cent FROM cash_events WHERE occurred_at >= :start")


def test_a_select_with_a_cte_is_allowed() -> None:
    guard_sql(
        "WITH base AS (SELECT amount_cent FROM cash_events) "
        "SELECT amount_cent FROM base"
    )


# ---------------------------------------------------------------------------
# not a SELECT
# ---------------------------------------------------------------------------


def test_an_insert_is_rejected() -> None:
    assert "SELECT" in _expect_reject("INSERT INTO cash_events VALUES (1)")


def test_an_update_is_rejected() -> None:
    assert "SELECT" in _expect_reject("UPDATE cash_events SET amount_cent = 0")


def test_a_delete_is_rejected() -> None:
    assert "SELECT" in _expect_reject("DELETE FROM cash_events")


def test_a_drop_is_rejected() -> None:
    assert "SELECT" in _expect_reject("DROP TABLE cash_events")


def test_an_attach_is_rejected() -> None:
    assert "SELECT" in _expect_reject("ATTACH DATABASE 'x.db' AS x")


def test_a_pragma_is_rejected() -> None:
    assert "SELECT" in _expect_reject("PRAGMA table_info(cash_events)")


def test_two_statements_are_rejected() -> None:
    assert "单条" in _expect_reject(
        "SELECT 1 FROM cash_events; DROP TABLE cash_events"
    )


def test_a_union_is_rejected() -> None:
    # UNION 的根节点不是 Select，所以「只允许 SELECT」这条先命中 ——
    # 两种拒法都拒，目的达到了。
    msg = _expect_reject(
        "SELECT amount_cent FROM cash_events "
        "UNION SELECT amount_cent FROM inventory_events"
    )
    assert "UNION" in msg or "Union" in msg


def test_an_empty_sql_is_rejected() -> None:
    assert "空 SQL" in _expect_reject("   ")


# ---------------------------------------------------------------------------
# table allowlist
# ---------------------------------------------------------------------------


def test_an_unauthorized_table_is_rejected() -> None:
    assert "未授权表" in _expect_reject(
        "SELECT amount_cent FROM sqlite_master"
    )


def test_a_schema_qualified_table_is_rejected() -> None:
    assert "限定表名" in _expect_reject(
        "SELECT amount_cent FROM main.cash_events"
    )


def test_the_caller_may_only_narrow_the_table_allowlist() -> None:
    """调用方只能收窄白名单，不能扩它。"""
    # cash_events 在默认白名单里
    guard_sql("SELECT amount_cent FROM cash_events", allowed_tables={"cash_events"})
    # 收窄到别的表之后，cash_events 就不再被允许
    assert "未授权表" in _expect_reject(
        "SELECT amount_cent FROM cash_events", allowed_tables={"inventory_events"}
    )
    # 扩表不行：即使调用方说允许，也不行
    assert "未授权表" in _expect_reject(
        "SELECT amount_cent FROM sqlite_master",
        allowed_tables={"sqlite_master"},
    )


def test_the_default_table_allowlist_is_not_empty() -> None:
    assert "cash_events" in DEFAULT_ALLOWED_TABLES
    assert "sqlite_master" not in DEFAULT_ALLOWED_TABLES


# ---------------------------------------------------------------------------
# function / structure allowlist
# ---------------------------------------------------------------------------


def test_a_dangerous_function_is_rejected() -> None:
    assert "禁止" in _expect_reject("SELECT load_extension('x') FROM cash_events")


def test_a_comment_is_rejected() -> None:
    """注释走私是最常见的绕过手法。"""
    assert "注释" in _expect_reject(
        "SELECT amount_cent FROM cash_events -- and now drop something"
    )


def test_a_block_comment_is_rejected() -> None:
    assert "注释" in _expect_reject(
        "SELECT amount_cent /* sneaky */ FROM cash_events"
    )


def test_a_select_star_is_rejected() -> None:
    """SELECT * 被拒 —— 投影必须写明列，否则会带出技术字段。"""
    assert "SELECT *" in _expect_reject("SELECT * FROM cash_events")


def test_count_star_is_allowed() -> None:
    """COUNT(*) 是允许的 —— 它不投影任何列。"""
    guard_sql("SELECT COUNT(*) FROM cash_events")


def test_a_literal_value_is_not_the_guard_s_job() -> None:
    """守卫管结构，不管值。

    事实上的防线是「编译器只产出参数化 SQL」，而不是守卫会检查
    每一个字面量。这条测试把这个分工写清楚：守卫不拒绝字面量，
    所以**编译器的输出必须**是参数化的 —— 那才是真正的防线。
    """
    guard_sql(
        "SELECT amount_cent FROM cash_events WHERE occurred_at >= '2026-01-01'"
    )


# ---------------------------------------------------------------------------
# guard_compiled: parameters must match placeholders
# ---------------------------------------------------------------------------


def test_extra_parameters_are_rejected() -> None:
    with pytest.raises(CompileError) as exc:
        guard_compiled(
            "SELECT amount_cent FROM cash_events WHERE occurred_at >= :start",
            {"start": "2026-01-01", "extra": 1},
        )
    assert "未出现在 SQL 占位符中" in exc.value.message


def test_missing_parameters_are_rejected() -> None:
    with pytest.raises(CompileError) as exc:
        guard_compiled(
            "SELECT amount_cent FROM cash_events WHERE occurred_at >= :start",
            {},
        )
    assert "缺少绑定参数" in exc.value.message


def test_matching_parameters_pass() -> None:
    guard_compiled(
        "SELECT amount_cent FROM cash_events WHERE occurred_at >= :start",
        {"start": "2026-01-01"},
    )


def test_no_parameters_at_all_is_fine() -> None:
    guard_compiled("SELECT amount_cent FROM cash_events", None)
