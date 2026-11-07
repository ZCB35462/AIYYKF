"""分层加工链 ODS → DWD → DWS → ADS（T40）。

这是本项目里**口径真正住的地方**。

改造前口径藏在 ``analysis/compiler.py`` 的 SQL 模板里：

    CASH_METRICS = {"M01": "COALESCE(SUM(CASE WHEN event_type = 'payment' ...))"}

指标目录里的 ``formula`` 字段是死代码 —— 只被读进内存，从未参与计算。
目录说"支付成功金额 = 支付事件成功金额合计"，编译器实际怎么算，目录管不着；
两边要改必须同步改，改漏一边就静默算错。这是典型的"两套真相"。

改造后口径变成数据的一部分：

* DWD 落明细，把退款归属期（``attributed_period``）这个口径点显式化；
* DWS 落预聚合，键是 (业务日期 × 维度组合 × 指标)；
* ADS 落最终聚合，**Agent 只读这一层**，口径有唯一出口；
* 改口径 = 只重跑 DWD→ADS，DWD 明细行数不变（幂等可重放）。

本模块是纯函数式的：所有函数接收一个 sqlite 连接，事务由调用方控制。
这样"只重算 ADS"就是字面意义上的一次函数调用。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date

# --- 口径版本 -------------------------------------------------------------

# 口径版本号会写进 ADS 每一行。改口径 = 改这里的规则 + 版本号 + 重算 ADS。
# T32 的口径版本链挂在这个版本号上。
CALIBER_VERSION = "caliber-v1"


@dataclass(frozen=True)
class CaliberRules:
    """口径规则集 —— 一次 ADS 重算的完整输入。

    ``refund_attribution`` 决定退款归属期，是 T32 要版本化的那个口径点：

    * ``"own_period"``   退款按自身发生期归属（默认，与改造前行为一致）
    * ``"payment_period"`` 退款按对应支付的支付期归属
    """

    version: str = CALIBER_VERSION
    refund_attribution: str = "own_period"


@dataclass
class LayerCounts:
    """一次加工的结果计数 —— 用来断言"重算不改变明细行数"。"""

    ods_cash: int = 0
    ods_inventory: int = 0
    dwd_cash: int = 0
    dwd_inventory: int = 0
    dws_cash: int = 0
    dws_inventory: int = 0
    ads_cash: int = 0
    ads_inventory: int = 0
    extra: dict[str, int] = field(default_factory=dict)


# --- 工具 -----------------------------------------------------------------


def _business_date(occurred_at: str) -> str:
    """业务日期 = 发生日期。分区键统一用它。"""
    return occurred_at[:10]


def _month(period: str) -> str:
    """期间键：日期取所属月份（YYYY-MM）。"""
    return period[:7]


def _period_of(occurred_at: str) -> str:
    return _month(_business_date(occurred_at))


# --- ODS ------------------------------------------------------------------


def load_ods(conn: sqlite3.Connection) -> LayerCounts:
    """把贴源事件（cash_events / inventory_events）灌进 ODS 层。

    ODS 不做业务判断：只补贴源元数据（ingest_ts / source_system），
    字段与源系统保持一致，可原样重放。
    """
    conn.execute("DELETE FROM ods_cash_events")
    conn.execute("DELETE FROM ods_inventory_events")
    conn.execute(
        """
        INSERT INTO ods_cash_events(
            event_id, event_type, amount_cent, occurred_at, source_ref, region_code,
            channel, branch_code, store_code, sku_code, ingest_ts, source_system
        )
        SELECT event_id, event_type, amount_cent, occurred_at, source_ref, region_code,
               channel, branch_code, store_code, sku_code,
               occurred_at, 'business-system'
        FROM cash_events
        """
    )
    conn.execute(
        """
        INSERT INTO ods_inventory_events(
            event_id, event_type, sku_id, location_id, qty, occurred_at, source_ref,
            region_code, ingest_ts, source_system
        )
        SELECT event_id, event_type, sku_id, location_id, qty, occurred_at, source_ref,
               region_code, occurred_at, 'wms-system'
        FROM inventory_events
        """
    )
    counts = LayerCounts()
    counts.ods_cash = conn.execute("SELECT COUNT(*) FROM ods_cash_events").fetchone()[0]
    counts.ods_inventory = conn.execute(
        "SELECT COUNT(*) FROM ods_inventory_events"
    ).fetchone()[0]
    return counts


# --- DWD ------------------------------------------------------------------


def build_dwd(conn: sqlite3.Connection, rules: CaliberRules) -> LayerCounts:
    """清洗 + 标准化 + 维度退化，产出明细事实。

    这一层把口径点显式化：``attributed_period`` 记录每笔现金事件被归属到
    哪个期间。默认按自身发生期；改成按支付期只需改 rules 再重跑本层 + 下游。
    """
    conn.execute("DELETE FROM dwd_cash_fact")
    conn.execute("DELETE FROM dwd_inventory_fact")

    # 退款归属期：按支付期归属时，用同一 source_ref 的支付事件的期间。
    if rules.refund_attribution == "payment_period":
        attribution = """
            COALESCE(
                (SELECT p.pd FROM (
                    SELECT source_ref AS sr,
                           substr(occurred_at, 1, 7) AS pd
                    FROM ods_cash_events WHERE event_type = 'payment'
                ) p WHERE p.sr = o.source_ref),
                substr(o.occurred_at, 1, 7)
            )
        """
        attribution_day = """
            COALESCE(
                (SELECT p.pd FROM (
                    SELECT source_ref AS sr,
                           substr(occurred_at, 1, 10) AS pd
                    FROM ods_cash_events WHERE event_type = 'payment'
                ) p WHERE p.sr = o.source_ref),
                substr(o.occurred_at, 1, 10)
            )
        """
    else:
        attribution = "substr(o.occurred_at, 1, 7)"
        attribution_day = "substr(o.occurred_at, 1, 10)"

    conn.execute(
        f"""
        INSERT INTO dwd_cash_fact(
            event_id, event_type, amount_cent, business_date, occurred_at, source_ref,
            region_code, channel, branch_code, store_code, sku_code, attributed_period,
            attributed_date
        )
        SELECT o.event_id, o.event_type, o.amount_cent,
               substr(o.occurred_at, 1, 10), o.occurred_at, o.source_ref,
               o.region_code, o.channel, o.branch_code, o.store_code, o.sku_code,
               {attribution},
               {attribution_day}
        FROM ods_cash_events o
        """
    )
    conn.execute(
        """
        INSERT INTO dwd_inventory_fact(
            event_id, event_type, sku_id, location_id, qty, business_date, occurred_at,
            source_ref, region_code, attributed_period
        )
        SELECT o.event_id, o.event_type, o.sku_id, o.location_id, o.qty,
               substr(o.occurred_at, 1, 10), o.occurred_at, o.source_ref,
               o.region_code, substr(o.occurred_at, 1, 7)
        FROM ods_inventory_events o
        """
    )
    counts = LayerCounts()
    counts.dwd_cash = conn.execute("SELECT COUNT(*) FROM dwd_cash_fact").fetchone()[0]
    counts.dwd_inventory = conn.execute(
        "SELECT COUNT(*) FROM dwd_inventory_fact"
    ).fetchone()[0]
    return counts

# --- DWS ------------------------------------------------------------------

# 现金侧的预聚合指标。metric_id 与 ADS 完全一致 —— DWS 是 ADS 的预聚合形态，
# 两者在同一粒度上可以对账。
_CASH_DWS_METRICS: tuple[tuple[str, str], ...] = (
    # (metric_id, 聚合表达式)
    ("M01", "SUM(CASE WHEN event_type = 'payment' THEN amount_cent ELSE 0 END)"),
    ("M02", "SUM(CASE WHEN event_type = 'refund' THEN amount_cent ELSE 0 END)"),
    ("M04", "COUNT(DISTINCT CASE WHEN event_type = 'payment' THEN source_ref END)"),
)

_INVENTORY_DWS_METRICS: tuple[tuple[str, str], ...] = (
    ("M08", "SUM(CASE WHEN event_type = 'receipt' THEN qty ELSE 0 END)"),
    ("M09", "SUM(CASE WHEN event_type = 'fulfillment' THEN qty ELSE 0 END)"),
    ("M12", "SUM(CASE WHEN event_type = 'return_receipt' THEN qty ELSE 0 END)"),
    ("M20", "SUM(CASE WHEN event_type = 'supplier_return' THEN qty ELSE 0 END)"),
    ("M21", "SUM(CASE WHEN event_type = 'damage' THEN qty ELSE 0 END)"),
)


def _sql(template: str, agg: str) -> str:
    """Fill the aggregation placeholder in a SQL template."""
    return template.replace("@@AGG@@", agg)


_DWS_CASH_SQL = """
            INSERT INTO dws_cash_daily_dim(
                business_date, region_code, channel, branch_code, store_code, sku_code,
                metric_id, metric_value, event_count
            )
            SELECT business_date, region_code, channel, branch_code, store_code, sku_code,
                   ?,
                   COALESCE(@@AGG@@, 0),
                   COUNT(*)
            FROM dwd_cash_fact
            GROUP BY business_date, region_code, channel, branch_code, store_code, sku_code
"""

_DWS_INVENTORY_SQL = """
            INSERT INTO dws_inventory_daily_dim(
                business_date, region_code, sku_id, location_id,
                metric_id, metric_value, event_count
            )
            SELECT business_date, region_code, sku_id, location_id,
                   ?,
                   COALESCE(@@AGG@@, 0),
                   COUNT(*)
            FROM dwd_inventory_fact
            GROUP BY business_date, region_code, sku_id, location_id
"""

_ADS_CASH_SQL = """
            INSERT INTO ads_cash_metric(
                metric_id, business_date, region_code, channel, branch_code, store_code,
                sku_code, metric_value, event_count, caliber_version
            )
            SELECT ?,
       CASE WHEN ? = 'payment_period'
            THEN COALESCE((
                 SELECT MIN(f2.attributed_date) FROM dwd_cash_fact f2
                 WHERE f2.event_type = 'payment'
                   AND f2.source_ref = f.source_ref
            ), f.attributed_date)
            ELSE f.attributed_date
       END,
       f.region_code, f.channel, f.branch_code, f.store_code, f.sku_code,
       COALESCE(@@AGG@@, 0),
       COUNT(*),
       ?
            FROM dwd_cash_fact f
            GROUP BY 1, 2, f.region_code, f.channel, f.branch_code, f.store_code, f.sku_code
"""

_ADS_INVENTORY_SQL = """
            INSERT INTO ads_inventory_metric(
                metric_id, business_date, region_code, sku_id, location_id,
                metric_value, event_count, caliber_version
            )
            SELECT ?, business_date, region_code, sku_id, location_id,
                   COALESCE(@@AGG@@, 0), COUNT(*), ?
            FROM dwd_inventory_fact
            GROUP BY 2, region_code, sku_id, location_id
"""

def build_dws(conn: sqlite3.Connection) -> LayerCounts:
    """轻度汇总：按 (业务日期 × 维度组合 × 指标) 预聚合。

    这是"减少重复扫描"的物理体现 —— 维度组合是有限的，查询时优先命中预聚合。
    """
    conn.execute("DELETE FROM dws_cash_daily_dim")
    conn.execute("DELETE FROM dws_inventory_daily_dim")

    for metric_id, agg in _CASH_DWS_METRICS:
        conn.execute(_sql(_DWS_CASH_SQL, agg), (metric_id,))

    for metric_id, agg in _INVENTORY_DWS_METRICS:
        conn.execute(_sql(_DWS_INVENTORY_SQL, agg), (metric_id,))

    counts = LayerCounts()
    counts.dws_cash = conn.execute(
        "SELECT COUNT(*) FROM dws_cash_daily_dim"
    ).fetchone()[0]
    counts.dws_inventory = conn.execute(
        "SELECT COUNT(*) FROM dws_inventory_daily_dim"
    ).fetchone()[0]
    return counts


# --- ADS ------------------------------------------------------------------


def build_ads(conn: sqlite3.Connection, rules: CaliberRules) -> LayerCounts:
    """应用指标层：口径唯一出口。

    ADS 与 DWS 的关系：ADS 按**归属期**（attributed_period）落数，
    这是口径真正生效的地方；DWS 按**发生期**（business_date）预聚合。

    当归属期规则是"按自身发生期"（默认）时两者同值，
    改口径时（例如退款改按支付期归属）差异只体现在 ADS ——
    这正是"口径变更只发生在 DWD→ADS 之间"的物理证据。
    """
    conn.execute("DELETE FROM ads_cash_metric")
    conn.execute("DELETE FROM ads_inventory_metric")

    for metric_id, agg in _CASH_DWS_METRICS:
        conn.execute(
            _sql(_ADS_CASH_SQL, agg),
            (metric_id, rules.refund_attribution, rules.version),
        )

    for metric_id, agg in _INVENTORY_DWS_METRICS:
        conn.execute(
            _sql(_ADS_INVENTORY_SQL, agg),
            (metric_id, rules.version),
        )

    counts = LayerCounts()
    counts.ads_cash = conn.execute(
        "SELECT COUNT(*) FROM ads_cash_metric"
    ).fetchone()[0]
    counts.ads_inventory = conn.execute(
        "SELECT COUNT(*) FROM ads_inventory_metric"
    ).fetchone()[0]
    return counts


def build_all(
    conn: sqlite3.Connection,
    rules: CaliberRules | None = None,
) -> LayerCounts:
    """完整跑一遍分层加工链，返回每层行数。"""
    rules = rules or CaliberRules()
    counts = LayerCounts()
    ods = load_ods(conn)
    dwd = build_dwd(conn, rules)
    dws = build_dws(conn)
    ads = build_ads(conn, rules)
    counts.ods_cash = ods.ods_cash
    counts.ods_inventory = ods.ods_inventory
    counts.dwd_cash = dwd.dwd_cash
    counts.dwd_inventory = dwd.dwd_inventory
    counts.dws_cash = dws.dws_cash
    counts.dws_inventory = dws.dws_inventory
    counts.ads_cash = ads.ads_cash
    counts.ads_inventory = ads.ads_inventory
    return counts


def rebuild_ads(conn: sqlite3.Connection, rules: CaliberRules | None = None) -> LayerCounts:
    """只重算 DWD→DWS→ADS，不动 ODS 明细。

    这是"改口径 = 重算应用层，不改明细"的字面实现。
    验收测试用它断言 DWD 行数在重算前后不变。
    """
    rules = rules or CaliberRules()
    dwd = build_dwd(conn, rules)
    dws = build_dws(conn)
    ads = build_ads(conn, rules)
    counts = LayerCounts()
    counts.dwd_cash = dwd.dwd_cash
    counts.dwd_inventory = dwd.dwd_inventory
    counts.dws_cash = dws.dws_cash
    counts.dws_inventory = dws.dws_inventory
    counts.ads_cash = ads.ads_cash
    counts.ads_inventory = ads.ads_inventory
    return counts
