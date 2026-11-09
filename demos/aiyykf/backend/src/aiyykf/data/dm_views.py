"""DM（Data Mart）消费视图层 —— ChatBI 的唯一数据消费入口（D0 Task 2）。

视图 DDL 的唯一真源是 schema.sql 的 DM 段（``-- DM-VIEWS-BEGIN``/``-- DM-VIEWS-END``）；
本模块负责在**受控候选库**上应用它并做契约校验：

* 新库：生成器完整加工成功后调用 :func:`create_dm_views` 并 :func:`validate_dm_views`；
* 旧库：只复制到隔离候选文件后创建视图并验证，活动库绝不修改。

两张现金视图从 ``ads_cash_metric`` 拆分投影（M01/M04 支付侧、M02 退款侧），
M03（净收款 = M01 − M02）由程序派生，DM 不伪造第三份事实。
库存 flow 投影 ``ads_inventory_metric``；库存快照事件与现金单据从 DWD
只读投影必要列（同归属日期 + 授权范围列），ChatBI SQL 不再出现 DWD 表名。
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path

DM_CASH_VIEWS = ("dm_payment_daily", "dm_refund_daily")
DM_INVENTORY_VIEWS = ("dm_inventory_metric", "dm_inventory_snapshot_events")
DM_RECORD_VIEWS = ("dm_cash_records",)

_SCHEMA_PATH = Path(__file__).parent / "schema.sql"
_DM_VIEWS_BEGIN = "-- DM-VIEWS-BEGIN"
_DM_VIEWS_END = "-- DM-VIEWS-END"

# 视图 -> 投影源表。校验时用来做同行键对账与缺源限制说明。
_VIEW_SOURCES: dict[str, str] = {
    "dm_payment_daily": "ads_cash_metric",
    "dm_refund_daily": "ads_cash_metric",
    "dm_inventory_metric": "ads_inventory_metric",
    "dm_inventory_snapshot_events": "dwd_inventory_fact",
    "dm_cash_records": "dwd_cash_fact",
}

# 现金视图各自承载的指标行 —— 支付/退款必须分别聚合，M03 不落 DM。
_CASH_VIEW_METRICS: dict[str, tuple[str, ...]] = {
    "dm_payment_daily": ("M01", "M04"),
    "dm_refund_daily": ("M02",),
}

_CASH_COLS = (
    "business_date",
    "region_code",
    "channel",
    "branch_code",
    "store_code",
    "sku_code",
    "metric_id",
    "metric_value",
    "event_count",
    "caliber_version",
)
_INVENTORY_COLS = (
    "business_date",
    "region_code",
    "sku_id",
    "location_id",
    "metric_id",
    "metric_value",
    "event_count",
    "caliber_version",
)
_CASH_RECORD_COLS = (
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
_SNAPSHOT_EVENT_COLS = (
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

_VIEW_COLUMNS: dict[str, tuple[str, ...]] = {
    "dm_payment_daily": _CASH_COLS,
    "dm_refund_daily": _CASH_COLS,
    "dm_inventory_metric": _INVENTORY_COLS,
    "dm_inventory_snapshot_events": _SNAPSHOT_EVENT_COLS,
    "dm_cash_records": _CASH_RECORD_COLS,
}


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


def create_dm_views(conn: sqlite3.Connection) -> None:
    """在受控候选库上创建 DM 视图（幂等，只读投影）。

    只应在候选库上调用：新库在完整加工成功后、旧库在隔离候选副本上。
    """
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
    """返回缺失/空视图/不匹配/未加工原因；空列表 = 通过。

    「未加工」与「真实零」绝不合并：源事件非空而 ADS 无行时报告未加工，
    不可认定为 0 业务。旧库缺投影源表时给出明确限制原因，不静默通过。
    """
    problems: list[str] = []
    views = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
    }
    all_views = (*DM_CASH_VIEWS, *DM_INVENTORY_VIEWS, *DM_RECORD_VIEWS)

    for name in all_views:
        if name not in views:
            problems.append(f"缺失视图: {name}")

    for view, source in _VIEW_SOURCES.items():
        if not _has_table(conn, source):
            problems.append(
                f"缺失源表: {source}，{view} 无法安全投影（明确限制：不可下钻/不可服务）"
            )

    # 未加工：源事件非空而 ADS 无行 —— 不是 0 业务，是没算过。
    if _has_table(conn, "cash_events") and _has_table(conn, "ads_cash_metric"):
        if _count(conn, "cash_events") and not _count(conn, "ads_cash_metric"):
            problems.append(
                "未加工: 源现金事件非空但 ads_cash_metric 为空，不可认定为 0 业务"
            )
        else:
            if _count(conn, "cash_events", "event_type='payment'") and not _count(
                conn, "ads_cash_metric", "metric_id IN ('M01','M04')"
            ):
                problems.append(
                    "未加工: 支付侧源事件非空但 ads_cash_metric 无 M01/M04 行，不可认定为 0 业务"
                )
            if _count(conn, "cash_events", "event_type='refund'") and not _count(
                conn, "ads_cash_metric", "metric_id='M02'"
            ):
                problems.append(
                    "未加工: 退款侧源事件非空但 ads_cash_metric 无 M02 行，不可认定为 0 业务"
                )
    if _has_table(conn, "inventory_events") and _has_table(
        conn, "ads_inventory_metric"
    ):
        if _count(conn, "inventory_events") and not _count(conn, "ads_inventory_metric"):
            problems.append(
                "未加工: 源库存事件非空但 ads_inventory_metric 为空，不可认定为 0 业务"
            )

    # 空视图 / 不匹配：视图行与源表投影按同行键逐行对账。
    for view, columns in _VIEW_COLUMNS.items():
        if view not in views:
            continue
        source = _VIEW_SOURCES[view]
        if not _has_table(conn, source):
            continue
        col_sql = ", ".join(columns)
        metric_ids = _CASH_VIEW_METRICS.get(view)
        if metric_ids:
            placeholders = ", ".join("?" for _ in metric_ids)
            where = f" WHERE metric_id IN ({placeholders})"
            params: tuple = metric_ids
        else:
            where, params = "", ()
        try:
            view_rows = conn.execute(f"SELECT {col_sql} FROM {view}").fetchall()
            source_rows = conn.execute(
                f"SELECT {col_sql} FROM {source}{where}", params
            ).fetchall()
        except sqlite3.Error as exc:  # 视图被改坏 → 报不匹配，不抛给调用方
            problems.append(f"不匹配: {view} 列投影不符合契约（{exc}）")
            continue
        if not view_rows and source_rows:
            problems.append(f"空视图: {view} 无行但 {source} 存在 {len(source_rows)} 行")
        elif sorted(view_rows) != sorted(source_rows):
            problems.append(
                f"不匹配: {view} 与 {source} 按同行键比较不一致"
                "（metric_value/event_count/caliber_version/明细列）"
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
            normalize_view_sql(statement).encode("utf-8")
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
    "M01": "dm_payment_daily",
    "M04": "dm_payment_daily",
    "M02": "dm_refund_daily",
    "M08": "dm_inventory_metric",
    "M09": "dm_inventory_metric",
    "M12": "dm_inventory_metric",
    "M20": "dm_inventory_metric",
    "M21": "dm_inventory_metric",
    "M14": "dm_inventory_snapshot_events",
    "M15": "dm_inventory_snapshot_events",
}


def view_for_metric(metric_id: str) -> str | None:
    """该指标必须从哪张 DM 视图取数；None = 非视图服务（未编译或程序派生）。"""
    return _METRIC_VIEWS.get(str(metric_id))
