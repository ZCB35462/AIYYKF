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
from typing import Any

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
    # T32：按指标 + 业务日期解析口径版本。
    # ADS 每一行都带 caliber_version —— 这一列必须是**该指标在该业务日期
    # 实际生效的那一版**，而不是一个全局占位符。
    # 形如 {"M03": {"2026-01-15": "1.0.0", "2026-02-15": "2.0.0"}} 的
    # 「指标 × 日期 -> 版本」映射；缺省时回落到 rules.version。
    version_by_metric_date: dict[str, dict[str, str]] = field(default_factory=dict)
    # 口径版本链本体（指标 -> 版本列表）。T32 从指标目录加载。
    version_chain: tuple[Any, ...] = ()
    # T34/T32：结构化排除项。
    # 形如 {"M01": {"exclude_source_prefixes": ("test-",)}}。
    # **excludes 文本本身不可执行** —— 「测试订单」这句话没法编译成 SQL。
    # 所以口径卡里除了说明性文本，还要有**结构化条款**；
    # 这一层负责把结构化条款变成 ADS 层的 WHERE 条件。
    excludes_rules: dict[str, dict[str, Any]] = field(default_factory=dict)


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


# --- dimensions -----------------------------------------------------------


def build_dimensions(conn: sqlite3.Connection) -> dict[str, int]:
    """ODS 维度来源 → dim_*：源表行原样生成，空来源不造数，幂等可重放。

    事务由调用方控制（见模块头），这里不提交。
    """
    # 先清空目标表再重建，重复调用不撞主键；删除子表在前，插入父表在前。
    for dst in ("dim_store", "dim_branch", "dim_sku", "dim_region"):
        conn.execute(f"DELETE FROM {dst}")
    statements = {
        "dim_region": (
            "INSERT INTO dim_region(region_code,region_name) "
            "SELECT region_code,region_name FROM ods_dim_region"
        ),
        "dim_sku": (
            "INSERT INTO dim_sku(sku_code,sku_name,category_name) "
            "SELECT sku_code,sku_name,category_name FROM ods_dim_sku"
        ),
        "dim_branch": (
            "INSERT INTO dim_branch(branch_code,branch_name,region_code) "
            "SELECT branch_code,branch_name,region_code FROM ods_dim_branch"
        ),
        "dim_store": (
            "INSERT INTO dim_store(store_code,store_name,branch_code) "
            "SELECT store_code,store_name,branch_code FROM ods_dim_store"
        ),
    }
    counts: dict[str, int] = {}
    for dst, sql in statements.items():
        counts[dst] = conn.execute(sql).rowcount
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


def caliber_rules_from_catalog(
    catalog=None,
    *,
    refund_attribution: str = "own_period",
) -> CaliberRules:
    """Build CaliberRules from the metric catalog's version chain (T32).

    The catalog is the single source of truth for which caliber version was
    in effect when. This function turns it into the "metric + date -> version"
    map that the ADS layer stamps onto every row.

    A missing or unreadable catalog degrades to the pipeline-level version —
    it never silently invents a version chain.
    """
    if catalog is None:
        try:
            from ..analysis.catalog import load_catalog
            from ..core.assets import catalog_path

            catalog = load_catalog(catalog_path())
        except Exception:  # noqa: BLE001 — degrade, never invent
            return CaliberRules(refund_attribution=refund_attribution)

    version_by_metric_date: dict[str, dict[str, str]] = {}
    excludes_rules: dict[str, dict[str, Any]] = {}
    for metric_id, metric in catalog.metrics.items():
        # T32/T34：结构化排除项从目录读。
        # **说明性 excludes 文本不可执行** —— 「测试订单」没法编译成 SQL。
        # 只有带结构化条款的那些才是可执行的约束。
        structured = getattr(metric, "excludes_rules", None) or {}
        if structured:
            excludes_rules[metric_id] = {
                k: tuple(str(x) for x in (structured.get(k) or ()))
                for k in _EXCLUDES_RULE_KEYS
                if structured.get(k)
            }
        if not metric.versions:
            continue
        mapping: dict[str, str] = {}
        for version in metric.versions:
            mapping[version.valid_from.isoformat()] = version.semver
        # The earliest version is in effect from the beginning of time.
        first = metric.versions[0]
        mapping.setdefault("0000-01-01", first.semver)
        version_by_metric_date[metric_id] = mapping

    return CaliberRules(
        refund_attribution=refund_attribution,
        version_by_metric_date=version_by_metric_date,
        excludes_rules=excludes_rules,
    )


def _version_expression(
    metric_id: str,
    rules: "CaliberRules",
    fallback: str,
    date_column: str = "business_date",
) -> str:
    """Build the SQL expression that yields each row`s caliber version.

    T32: the `caliber_version` column of the ADS layer must be the version
    that was actually in effect for *that metric on that business date* --
    not one global placeholder. When the metric has no version chain, the
    fallback (the pipeline-level caliber version) is used.

    The expression is a CASE over the metric`s change points:

        CASE WHEN business_date < C1 THEN V0
             WHEN business_date < C2 THEN V1
             ELSE V2 END

    The boundary dates and version strings are literals from the catalog
    (not user input), so inlining them is safe.
    """
    changes = rules.version_by_metric_date.get(metric_id) or {}
    if not changes:
        return _sql_literal(fallback)
    # boundaries 是 (生效日, 版本号) 的升序列表：
    #   boundaries[0] 从有数据起生效，一直到 boundaries[1] 的生效日为止；
    #   boundaries[-1] 一直生效到今天。
    boundaries: list[tuple[str, str]] = []
    for point_date, semver in sorted((str(d), str(v)) for d, v in changes.items()):
        # 同一版本号的多个生效日只保留最早的 —— 它们是同一个版本的不同别名。
        if boundaries and boundaries[-1][1] == semver:
            continue
        boundaries.append((point_date, semver))
    if len(boundaries) == 1:
        return _sql_literal(boundaries[0][1])
    parts: list[str] = []
    for idx in range(len(boundaries) - 1):
        next_date = boundaries[idx + 1][0]
        semver = boundaries[idx][1]
        parts.append(
            f"WHEN {date_column} < {_sql_literal(next_date)} "
            f"THEN {_sql_literal(semver)}"
        )
    parts.append(f"ELSE {_sql_literal(boundaries[-1][1])}")
    return "CASE " + " ".join(parts) + " END"


def _sql_literal(value: str) -> str:
    """Quote a string literal for inline use in a generated SQL statement.

    Only single quotes would break the literal, and those are rejected rather
    than escaped — the values come from the metric catalog, never from a user.
    """
    text = str(value)
    if "'" in text or "\\" in text or ";" in text:
        raise ValueError(f"口径版本字面量含非法字符: {value!r}")
    return "'" + text + "'"

_DWS_CASH_SQL = """
            INSERT INTO dws_cash_daily_dim(
                business_date, region_code, channel, branch_code, store_code, sku_code,
                metric_id, metric_value, event_count
            )
            SELECT business_date, region_code, channel, branch_code, store_code, sku_code,
                   ?,
                   COALESCE(@@AGG@@, 0),
                   COUNT(*)
            FROM dwd_cash_fact f
            WHERE 1=1@@EXCL@@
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
       @@ATTRIB@@,
       f.region_code, f.channel, f.branch_code, f.store_code, f.sku_code,
       COALESCE(@@AGG@@, 0),
       COUNT(*),
       @@VERSION@@
            FROM dwd_cash_fact f
            WHERE 1=1@@EXCL@@
            GROUP BY 1, 2, f.region_code, f.channel, f.branch_code, f.store_code, f.sku_code
"""

_ADS_INVENTORY_SQL = """
            INSERT INTO ads_inventory_metric(
                metric_id, business_date, region_code, sku_id, location_id,
                metric_value, event_count, caliber_version
            )
            SELECT ?, business_date, region_code, sku_id, location_id,
                   COALESCE(@@AGG@@, 0), COUNT(*), @@VERSION@@
            FROM dwd_inventory_fact
            GROUP BY 2, region_code, sku_id, location_id
"""

# --- T32/T34：结构化 excludes -> ADS 层 WHERE -----------------------------

# **excludes 文本不可执行** —— 「测试订单」这四个字没法编译成 SQL。
# 所以口径卡除了说明性文本，还需要**结构化条款**；这一层把结构化条款
# 变成 ADS 层的过滤条件。
#
# **为什么落在 ADS 而不是查询层**：
# ADS 是口径的唯一出口（见 build_ads 的注释）。
# 在查询层过滤意味着「同一个数在 ADS 里是全量、查出来才少」——
# 那口径就没在数据里生效，只是被查询藏起来了。
# 在 ADS 过滤，重算后数就变了，**口径变更的物理痕迹落在数据里**。

# 支持的结构化条款（**只有这两种** —— 加新条款要同时改目录的白名单）：
#   exclude_event_types: tuple[str, ...] —— 排除这些 event_type 的行
#   exclude_source_prefixes: tuple[str, ...] —— 排除 source_ref 前缀匹配的行

_EXCLUDES_RULE_KEYS = (
    "exclude_event_types",
    "exclude_source_prefixes",
)


def _exclusion_expression(
    metric_id: str,
    rules: "CaliberRules",
) -> str:
    """The WHERE fragment that applies this metric`s structured excludes.

    Returns ``""`` when there is nothing to exclude.

    **Everything here comes from the metric catalog, never from a user** —
    literals are escaped by :func:`_sql_literal`, which rejects anything
    that could break out of the string.
    """
    rule = (rules.excludes_rules or {}).get(metric_id) or {}
    if not rule:
        return ""

    conds: list[str] = []

    event_types = tuple(str(x) for x in (rule.get("exclude_event_types") or ()))
    if event_types:
        literals = ", ".join(_sql_literal(x) for x in event_types)
        conds.append(f"f.event_type NOT IN ({literals})")

    prefixes = tuple(str(x) for x in (rule.get("exclude_source_prefixes") or ()))
    if prefixes:
        # 每个前缀一个 NOT LIKE —— 前缀不是等值，不能合成一个 IN。
        for prefix in prefixes:
            conds.append(f"f.source_ref NOT LIKE {_sql_literal(prefix + chr(37))}")

    if not conds:
        return ""
    return " AND " + " AND ".join(conds)


def build_dws(conn: sqlite3.Connection, rules: "CaliberRules | None" = None) -> LayerCounts:
    """轻度汇总：按 (业务日期 × 维度组合 × 指标) 预聚合。

    这是"减少重复扫描"的物理体现 —— 维度组合是有限的，查询时优先命中预聚合。

    T32/T34：结构化排除项在这里**也要生效** ——
    DWS 是 ADS 的预聚合形态，两者必须对得上。
    只在 ADS 排除的话，DWS 与 ADS 会因口径排除而永久对不齐，
    那条"同一粒度上 DWS 与 ADS 一致"的不变量就成了假命题。
    """
    rules = rules or CaliberRules()
    conn.execute("DELETE FROM dws_cash_daily_dim")
    conn.execute("DELETE FROM dws_inventory_daily_dim")

    for metric_id, agg in _CASH_DWS_METRICS:
        sql = _sql(_DWS_CASH_SQL, agg)
        sql = sql.replace("@@EXCL@@", _exclusion_expression(metric_id, rules))
        conn.execute(sql, (metric_id,))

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


def _attribution_expression(refund_attribution: str) -> str:
    """The attributed-date expression, given the refund attribution rule.

    The rule is passed as a bound parameter, not inlined — the SQL shape is
    therefore identical for every rule, which keeps the binding count fixed
    and lets the rule be switched without rewriting the statement.
    """
    return (
        "CASE WHEN ? = 'payment_period' "
        "THEN COALESCE(("
        "SELECT MIN(f2.attributed_date) FROM dwd_cash_fact f2 "
        "WHERE f2.event_type = 'payment' "
        "AND f2.source_ref = f.source_ref), f.attributed_date) "
        "ELSE f.attributed_date END"
    )


def build_ads(conn: sqlite3.Connection, rules: CaliberRules) -> LayerCounts:
    """应用指标层：口径唯一出口。

    ADS 与 DWS 的关系：ADS 按归属期（attributed_period）落数，
    这是口径真正生效的地方；DWS 按发生期（business_date）预聚合。

    当归属期规则是"按自身发生期"（默认）时两者同值，
    改口径时（例如退款改按支付期归属）差异只体现在 ADS ——
    这正是"口径变更只发生在 DWD→ADS 之间"的物理证据。

    T32: caliber_version 这一列不再是全局占位符，而是按
    该指标在该业务日期实际生效的那一版写入 ——
    口径变更的物理痕迹落在数据里，而不只是写在文档里。
    """
    conn.execute("DELETE FROM ads_cash_metric")
    conn.execute("DELETE FROM ads_inventory_metric")

    attrib = _attribution_expression(rules.refund_attribution)

    for metric_id, agg in _CASH_DWS_METRICS:
        # 现金侧的 ADS 业务日期是**归属期**（退款改按支付期归属时，
        # 这一列的值会变），所以版本判定必须跟归属期走，而不是跟发生期走。
        version_expr = _version_expression(
            metric_id, rules, rules.version, date_column="f.attributed_date"
        )
        sql = _sql(_ADS_CASH_SQL, agg)
        sql = sql.replace("@@ATTRIB@@", attrib)
        sql = sql.replace("@@VERSION@@", version_expr)
        # T32/T34：结构化 excludes 落到 ADS 的 WHERE ——
        # **口径在数据里生效**，而不是在查询层被藏起来。
        sql = sql.replace("@@EXCL@@", _exclusion_expression(metric_id, rules))
        conn.execute(sql, (metric_id, rules.refund_attribution))

    for metric_id, agg in _INVENTORY_DWS_METRICS:
        version_expr = _version_expression(metric_id, rules, rules.version)
        sql = _sql(_ADS_INVENTORY_SQL, agg)
        sql = sql.replace("@@VERSION@@", version_expr)
        conn.execute(sql, (metric_id,))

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
    build_dimensions(conn)
    ods = load_ods(conn)
    dwd = build_dwd(conn, rules)
    dws = build_dws(conn, rules)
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
    dws = build_dws(conn, rules)
    ads = build_ads(conn, rules)
    counts = LayerCounts()
    counts.dwd_cash = dwd.dwd_cash
    counts.dwd_inventory = dwd.dwd_inventory
    counts.dws_cash = dws.dws_cash
    counts.dws_inventory = dws.dws_inventory
    counts.ads_cash = ads.ads_cash
    counts.ads_inventory = ads.ads_inventory
    return counts
