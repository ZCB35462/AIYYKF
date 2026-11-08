"""独立 oracle：口径漂移的期望值（T34）。

**规则：期望值用手算常量，不 import 编译器。**

import 编译器算期望值 = 拿被测代码验被测代码 ——
编译器算错了的话，oracle 会跟着算错，测试照样绿。

这里的每一个数字都来自**对原始事件的直接 SQL 聚合**（测试侧），
或者**手算常量**（写死在这里并注明出处）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path


# --- 手算常量（retail-demo-v1，seed=2）-----------------------------------
#
# 出处：测试侧对 cash_events 的直接聚合（见下方的 caliber_drift_totals）。
# 这些常量**写死**在这里，是为了让 oracle 不依赖任何被测代码。

# 2026-01 支付成功金额 = 11500000 分（112 笔 payment）
JAN_PAYMENT_CENTS = 11_500_000
# 2026-02 支付成功金额 = 10000000 分（96 笔 payment）
FEB_PAYMENT_CENTS = 10_000_000
# 2026-01 退款金额 = 1500000 分（11 笔 refund）—— 口径 1.0.0
JAN_REFUND_CENTS = 1_500_000
# 2026-02 退款金额 = 2000000 分（14 笔 refund）—— 口径 2.0.0
FEB_REFUND_CENTS = 2_000_000

# 跨期退款：支付发生在 2026-01、退款发生在 2026-02，金额 400000 分。
# **这是整个口径漂移用例的核心** ——
# 按 1.0.0（退款按原支付期归属）它落在 1 月，
# 按 2.0.0（退款按退款发生期归属）它落在 2 月。
CROSS_PERIOD_REFUND_CENTS = 400_000

# 口径版本与生效区间（与 metrics-v1.yaml 一致）
M02_V1 = "1.0.0"
M02_V2 = "2.0.0"
M02_V1_VALID_FROM = "1970-01-01"
M02_V1_VALID_TO = "2026-01-31"
M02_V2_VALID_FROM = "2026-02-01"
M02_V2_VALID_TO = None

# 变更原因与审批人 —— 变更原因展示用例要显出这段文字
CHANGE_REASON = "退款归属口径由原支付期调整为退款发生期"
APPROVED_BY = "业务负责人 - 营销总监"


def caliber_drift_totals(database_path: Path) -> dict[str, int]:
    """Test-side SQL: payment / refund totals per calendar month.

    **Independent of the compiler** — this reads raw events directly.
    """
    conn = sqlite3.connect(database_path)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT substr(occurred_at, 1, 7) AS ym, "
            "COALESCE(SUM(CASE WHEN event_type = 'payment' THEN amount_cent ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN event_type = 'refund' THEN amount_cent ELSE 0 END), 0) "
            "FROM cash_events GROUP BY ym ORDER BY ym"
        )
        return {str(r[0]): {"payment": int(r[1]), "refund": int(r[2])} for r in cur.fetchall()}
    finally:
        conn.close()


def cross_period_refund_cents(database_path: Path) -> int:
    """Test-side SQL: refunds whose payment month differs from the refund month.

    This is the money that **moves between periods** when the attribution
    rule changes — the reason the two versions of M02 disagree.
    """
    conn = sqlite3.connect(database_path)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT COALESCE(SUM(d.amount_cent), 0) "
            "FROM cash_events d JOIN cash_events o "
            "  ON o.source_ref = d.source_ref AND o.event_type = 'payment' "
            "WHERE d.event_type = 'refund' "
            "  AND substr(o.occurred_at, 1, 7) <> substr(d.occurred_at, 1, 7)"
        )
        return int(cur.fetchone()[0])
    finally:
        conn.close()


def refund_attributed_to_payment_period(database_path: Path) -> dict[str, int]:
    """Test-side SQL: refund totals per **payment** month (口径 1.0.0 语义).

    This is what M02 looked like **before** the caliber change.
    """
    conn = sqlite3.connect(database_path)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT substr(o.occurred_at, 1, 7) AS ym, "
            "COALESCE(SUM(d.amount_cent), 0) "
            "FROM cash_events d JOIN cash_events o "
            "  ON o.source_ref = d.source_ref AND o.event_type = 'payment' "
            "WHERE d.event_type = 'refund' GROUP BY ym ORDER BY ym"
        )
        return {str(r[0]): int(r[1]) for r in cur.fetchall()}
    finally:
        conn.close()
