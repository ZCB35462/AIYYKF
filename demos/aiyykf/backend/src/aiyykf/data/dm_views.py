"""DM（Data Mart）行级消费视图 —— ChatBI 的唯一数据消费入口。

视图 DDL 的唯一真源是 schema.sql 的 DM 段（``-- DM-VIEWS-BEGIN``/``-- DM-VIEWS-END``）；
本模块负责在**受控候选库**上应用它并做契约校验：

* 新库：生成器造数成功后调用 :func:`create_dm_views` 并 :func:`validate_dm_views`；
* 旧库：只复制到隔离候选文件后创建视图并验证，活动库绝不修改。

计划 25 R1：dm_cash / dm_inventory 是明细宽表的**行级拷贝**（裁列 + 计算列），
**不聚合** —— 指标聚合由受控编译器按指标目录口径定义查询时生成（GROUP BY）。
口径版本只按当前版出数；聚合口径的可执行形态在指标目录，不在库里。
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path

DM_CASH_VIEWS = ("dm_cash", "dm_cash_daily")
DM_INVENTORY_VIEWS = ("dm_inventory", "dm_inventory_daily")

_SCHEMA_PATH = Path(__file__).parent / "schema.sql"
_DM_VIEWS_BEGIN = "-- DM-VIEWS-BEGIN"
_DM_VIEWS_END = "-- DM-VIEWS-END"

# 视图 -> 行级源表。校验时用来做非空对账与缺源限制说明。
_VIEW_SOURCES: dict[str, str] = {
    "dm_cash": "cash_events",
    "dm_cash_daily": "ads_cash_daily",
    "dm_inventory": "inventory_events",
    "dm_inventory_daily": "ads_inventory_daily",
}

_CASH_COLS = (
    "event_id",
    "event_type",
    "amount_cent",
    "source_ref",
    "business_date",
    "occurred_at",
    "region_code",
    "channel",
    "branch_code",
    "store_code",
    "sku_code",
    "attributed_period",
    "attributed_date",
)
_INVENTORY_COLS = (
    "event_id",
    "event_type",
    "sku_id",
    "location_id",
    "qty",
    "business_date",
    "occurred_at",
    "source_ref",
    "region_code",
    "attributed_period",
)
_INVENTORY_DAILY_COLS = (
    "business_date",
    "attributed_date",
    "attributed_period",
    "sku_id",
    "location_id",
    "region_code",
    "receipt_qty",
    "fulfillment_qty",
    "return_receipt_qty",
    "supplier_return_qty",
    "count_loss_qty",
    "damage_qty",
    "transfer_out_qty",
    "transfer_in_qty",
    "event_count",
)
_CASH_DAILY_COLS = (
    "business_date",
    "attributed_date",
    "attributed_period",
    "region_code",
    "channel",
    "branch_code",
    "store_code",
    "sku_code",
    "payment_amount_cent",
    "refund_amount_cent",
    "payment_order_count",
    "refund_event_count",
    "event_count",
)

_VIEW_COLUMNS: dict[str, tuple[str, ...]] = {
    "dm_cash": _CASH_COLS,
    "dm_cash_daily": _CASH_DAILY_COLS,
    "dm_inventory": _INVENTORY_COLS,
    "dm_inventory_daily": _INVENTORY_DAILY_COLS,
}

_CASH_AGGREGATE_DDL = """
CREATE TABLE IF NOT EXISTS ads_cash_daily (
    business_date TEXT NOT NULL,
    region_code TEXT NOT NULL,
    channel TEXT NOT NULL,
    branch_code TEXT NOT NULL,
    store_code TEXT NOT NULL,
    sku_code TEXT NOT NULL,
    payment_amount_cent INTEGER NOT NULL DEFAULT 0 CHECK (payment_amount_cent >= 0),
    refund_amount_cent INTEGER NOT NULL DEFAULT 0 CHECK (refund_amount_cent >= 0),
    payment_order_count INTEGER NOT NULL DEFAULT 0 CHECK (payment_order_count >= 0),
    refund_event_count INTEGER NOT NULL DEFAULT 0 CHECK (refund_event_count >= 0),
    event_count INTEGER NOT NULL DEFAULT 0 CHECK (event_count >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (
        business_date, region_code, channel, branch_code, store_code, sku_code
    )
)
"""
_INVENTORY_AGGREGATE_DDL = """
CREATE TABLE IF NOT EXISTS ads_inventory_daily (
    business_date TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    region_code TEXT NOT NULL,
    receipt_qty INTEGER NOT NULL DEFAULT 0 CHECK (receipt_qty >= 0),
    fulfillment_qty INTEGER NOT NULL DEFAULT 0 CHECK (fulfillment_qty >= 0),
    return_receipt_qty INTEGER NOT NULL DEFAULT 0 CHECK (return_receipt_qty >= 0),
    supplier_return_qty INTEGER NOT NULL DEFAULT 0 CHECK (supplier_return_qty >= 0),
    count_loss_qty INTEGER NOT NULL DEFAULT 0 CHECK (count_loss_qty >= 0),
    damage_qty INTEGER NOT NULL DEFAULT 0 CHECK (damage_qty >= 0),
    transfer_out_qty INTEGER NOT NULL DEFAULT 0 CHECK (transfer_out_qty >= 0),
    transfer_in_qty INTEGER NOT NULL DEFAULT 0 CHECK (transfer_in_qty >= 0),
    event_count INTEGER NOT NULL DEFAULT 0 CHECK (event_count >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (business_date, sku_id, location_id, region_code)
)
"""


def _split_schema() -> tuple[str, str]:
    """把 schema.sql 切成（表定义部分, DM 视图段）。"""
    text = _SCHEMA_PATH.read_text(encoding="utf-8")
    if _DM_VIEWS_BEGIN not in text or _DM_VIEWS_END not in text:
        raise RuntimeError("schema.sql 缺少 DM 视图段标记（-- DM-VIEWS-BEGIN/END）")
    head, rest = text.split(_DM_VIEWS_BEGIN, 1)
    section, _tail = rest.split(_DM_VIEWS_END, 1)
    return head, section


def table_schema_sql() -> str:
    """schema.sql 的表定义部分（DM 视图段除外）。

    生成器建表阶段只执行这一段 —— DM 视图在完整加工成功后才创建，
    「视图存在」不等于「数据已加工」，创建时机就是这句话的物理体现。
    """
    return _split_schema()[0]


def refresh_cash_aggregate(conn: sqlite3.Connection) -> None:
    """Rebuild the cash daily aggregate from the event wide table.

    The aggregate is deliberately derivable: it is a performance/cache layer,
    not a second source of truth. Rebuilding is idempotent and can be called
    after every import or fixture generation.
    """
    if not _has_table(conn, "cash_events"):
        return
    conn.execute(_CASH_AGGREGATE_DDL)
    conn.execute("DELETE FROM ads_cash_daily")
    conn.execute(
        """
        INSERT INTO ads_cash_daily(
            business_date, region_code, channel, branch_code, store_code, sku_code,
            payment_amount_cent, refund_amount_cent, payment_order_count,
            refund_event_count, event_count, updated_at
        )
        SELECT substr(occurred_at, 1, 10) AS business_date,
               region_code, channel, branch_code, store_code, sku_code,
               SUM(CASE WHEN event_type = 'payment' THEN amount_cent ELSE 0 END),
               SUM(CASE WHEN event_type = 'refund' THEN amount_cent ELSE 0 END),
               COUNT(DISTINCT CASE WHEN event_type = 'payment' THEN source_ref END),
               SUM(CASE WHEN event_type = 'refund' THEN 1 ELSE 0 END),
               COUNT(*),
               datetime('now')
        FROM cash_events
        WHERE COALESCE(source_ref, '') NOT LIKE 'test-%'
        GROUP BY substr(occurred_at, 1, 10),
                 region_code, channel, branch_code, store_code, sku_code
        """
    )


def refresh_inventory_aggregate(conn: sqlite3.Connection) -> None:
    """Rebuild the inventory daily aggregate from inventory events."""
    if not _has_table(conn, "inventory_events"):
        return
    conn.execute(_INVENTORY_AGGREGATE_DDL)
    conn.execute("DELETE FROM ads_inventory_daily")
    conn.execute(
        """
        INSERT INTO ads_inventory_daily(
            business_date, sku_id, location_id, region_code,
            receipt_qty, fulfillment_qty, return_receipt_qty,
            supplier_return_qty, count_loss_qty, damage_qty,
            transfer_out_qty, transfer_in_qty, event_count, updated_at
        )
        SELECT substr(occurred_at, 1, 10), sku_id, location_id, region_code,
               SUM(CASE WHEN event_type = 'receipt' THEN qty ELSE 0 END),
               SUM(CASE WHEN event_type = 'fulfillment' THEN qty ELSE 0 END),
               SUM(CASE WHEN event_type = 'return_receipt' THEN qty ELSE 0 END),
               SUM(CASE WHEN event_type = 'supplier_return' THEN qty ELSE 0 END),
               SUM(CASE WHEN event_type = 'count_loss' THEN qty ELSE 0 END),
               SUM(CASE WHEN event_type = 'damage' THEN qty ELSE 0 END),
               SUM(CASE WHEN event_type = 'transfer_out' THEN qty ELSE 0 END),
               SUM(CASE WHEN event_type = 'transfer_in' THEN qty ELSE 0 END),
               COUNT(*), datetime('now')
        FROM inventory_events
        GROUP BY substr(occurred_at, 1, 10), sku_id, location_id, region_code
        """
    )


def create_dm_views(conn: sqlite3.Connection) -> None:
    """在受控候选库上创建 DM 视图（幂等，只读投影）。

    只应在候选库上调用：新库在完整加工成功后、旧库在隔离候选副本上。
    """
    refresh_cash_aggregate(conn)
    refresh_inventory_aggregate(conn)
    conn.executescript(_split_schema()[1])


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _count(conn: sqlite3.Connection, table: str, where: str = "") -> int:
    sql = f"SELECT COUNT(*) FROM {table}"
    if where:
        sql += f" WHERE {where}"
    return conn.execute(sql).fetchone()[0]


def validate_dm_views(conn: sqlite3.Connection) -> list[str]:
    """返回缺失/空视图/缺源原因；空列表 = 通过。

    「未产出」与「真实零」绝不合并：源事件非空而视图无行时报告未产出，
    不可认定为 0 业务。旧库缺源表时给出明确限制原因，不静默通过。
    视图定义被改写由 verify_published_views 的指纹机制负责，这里只查可用性。
    """
    problems: list[str] = []
    views = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
    }
    all_views = (*DM_CASH_VIEWS, *DM_INVENTORY_VIEWS)

    for name in all_views:
        if name not in views:
            problems.append(f"缺失视图: {name}")

    for view, source in _VIEW_SOURCES.items():
        if not _has_table(conn, source):
            problems.append(
                f"缺失源表: {source}，{view} 无法安全服务（明确限制：不可下钻/不可服务）"
            )

    # 空视图 / 列契约：源非空时视图不得为空；列投影必须符合契约。
    for view, columns in _VIEW_COLUMNS.items():
        if view not in views:
            continue
        source = _VIEW_SOURCES[view]
        if not _has_table(conn, source):
            continue
        col_sql = ", ".join(columns)
        try:
            view_rows = conn.execute(f"SELECT {col_sql} FROM {view}").fetchall()
            source_count = _count(conn, source)
        except sqlite3.Error as exc:  # 视图被改坏 → 报不匹配，不抛给调用方
            problems.append(f"不匹配: {view} 列投影不符合契约（{exc}）")
            continue
        if not view_rows and source_count:
            problems.append(
                f"空视图: {view} 无行但 {source} 存在 {source_count} 行"
                "（不可认定为 0 业务）"
            )

    return problems

# ---------------------------------------------------------------------------
# D0 Task 5：视图定义指纹 —— 「视图存在」不等于「视图还是发布时那一版」
# ---------------------------------------------------------------------------

_VIEW_DDL_RE = re.compile(
    r"CREATE\s+(?:TEMP(?:ORARY)?\s+)?VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?"
    r"([A-Za-z_][A-Za-z0-9_]*)\s+AS\b",
    re.IGNORECASE,
)
_IF_NOT_EXISTS_RE = re.compile(r"\bIF\s+NOT\s+EXISTS\b", re.IGNORECASE)


def normalize_view_sql(sql: str) -> str:
    """归一化到「同一句 SQL」的比较口径。

    SQLite 存进 sqlite_master 时会丢掉 IF NOT EXISTS 和结尾分号，
    所以两侧都先按同一规则抹平，再比哈希 —— 只抹这些无语义的差异，
    大小写、列清单、WHERE 条件一律保留，改了就是改了。
    """
    text = _IF_NOT_EXISTS_RE.sub("", sql or "")
    text = " ".join(text.split())
    return text.rstrip(";").strip()


def published_view_fingerprints() -> dict[str, str]:
    """已发布视图定义的指纹表 —— 唯一发布源是 schema.sql 的 DM 段。"""
    section = _split_schema()[1]
    fingerprints: dict[str, str] = {}
    for statement in section.split(";"):
        match = _VIEW_DDL_RE.search(statement)
        if not match:
            continue
        view = match.group(1)
        fingerprints[view] = hashlib.sha256(
            normalize_view_sql(statement[match.start():]).encode("utf-8")
        ).hexdigest()
    return fingerprints


def live_view_fingerprints(conn: sqlite3.Connection) -> dict[str, str]:
    """现场库里的视图定义指纹（sqlite_master 的原始 DDL）。"""
    rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='view'"
    ).fetchall()
    return {
        str(name): hashlib.sha256(
            normalize_view_sql(str(sql or "")).encode("utf-8")
        ).hexdigest()
        for name, sql in rows
    }


def verify_published_views(conn: sqlite3.Connection) -> dict[str, str]:
    """返回 {视图: 原因}；空字典 = 现场视图与已发布 DDL 完全一致。

    缺视图与「定义被改写」都不放过 —— 改写过的视图可能悄悄换掉口径、
    放宽授权范围，或把过滤条件删掉，那比没有视图更危险。
    """
    if getattr(conn, "dialect", "sqlite") != "sqlite":
        # 外部库没有 sqlite_master，也没有本地 schema.sql 作为 DDL 真源。
        # 外部连接改用发布快照里的对象指纹（connectors._ExternalConnection）。
        return {}
    published = published_view_fingerprints()
    live = live_view_fingerprints(conn)
    problems: dict[str, str] = {}
    for view, expected in published.items():
        actual = live.get(view)
        if actual is None:
            problems[view] = "缺失视图（未创建或已删除）"
        elif actual != expected:
            problems[view] = "视图定义与已发布 DDL 不一致（可能被改写）"
    return problems


# 指标 -> 唯一 DM 视图（与 analysis.compiler 的编译口径一致）。
# 派生指标（M03/M06）由程序计算，不落任何视图，故不在此表内。
_METRIC_VIEWS: dict[str, str] = {
    "M01": "dm_cash",
    "M04": "dm_cash",
    "M02": "dm_cash",
    "M08": "dm_inventory",
    "M09": "dm_inventory",
    "M12": "dm_inventory",
    "M20": "dm_inventory",
    "M21": "dm_inventory",
    "M14": "dm_inventory",
    "M15": "dm_inventory",
}


def view_for_metric(metric_id: str) -> str | None:
    """该指标必须从哪张 DM 视图取数；None = 非视图服务（未编译或程序派生）。"""
    return _METRIC_VIEWS.get(str(metric_id))
