"""Dataset validators — rule driven (T42).

Before T42 this was six hard-coded ``if`` blocks. The checks are the same
ones (they are not regressed), but each one now carries the rule code, the
severity and the rationale from ``assets/standards/data-standards-v1.yaml``.

Two things this buys:

1. The report is auditable — every finding names a rule code, and the rule
   says *why* it exists ("because it would make net revenue read too high").
2. Blocking is a property of the rule, not of the call site — a blocker-level
   failure refuses dataset activation.

:class:`QualityReport` keeps its old ``ok`` / ``issues`` surface so existing
callers and tests do not change.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .quality import (
    QualityRule,
    QualityRuleLibrary,
    load_quality_rules,
    severity_weight,
)

__all__ = ["QualityReport", "RuleFinding", "validate_dataset", "validate_dataset_detailed"]


@dataclass(frozen=True)
class RuleFinding:
    """One rule violation found in the data."""

    code: str
    name: str
    severity: str
    category: str
    rationale: str
    detail: str
    count: int = 1

    @property
    def blocks_activation(self) -> bool:
        return self.severity == "blocker"


@dataclass
class QualityReport:
    """The validation result.

    ``ok`` keeps its original meaning: no blocker-level finding.
    """

    ok: bool
    issues: list[str] = field(default_factory=list)
    findings: list[RuleFinding] = field(default_factory=list)
    rules_version: str = "v1"

    def by_code(self) -> dict[str, RuleFinding]:
        """Findings grouped by rule code (first finding per code wins)."""
        out: dict[str, RuleFinding] = {}
        for f in self.findings:
            out.setdefault(f.code, f)
        return out

    def severity_counts(self) -> dict[str, int]:
        out: dict[str, int] = {"blocker": 0, "warning": 0, "info": 0}
        for f in self.findings:
            out[f.severity] = out.get(f.severity, 0) + 1
        return out

    def blocking_codes(self) -> list[str]:
        return sorted({f.code for f in self.findings if f.blocks_activation})

    def score(self) -> int:
        """Severity-weighted quality score (0-100).

        Every blocker finding costs 10 points, every warning 3, every info 1.
        A clean dataset scores 100. The score is a summary, not a gate —
        the gate is "no blocker-level finding".
        """
        penalty = sum(severity_weight(f.severity) for f in self.findings)
        return max(0, 100 - penalty)


# --- 规则执行器 ----------------------------------------------------------
# 每个检查返回 (detail, count) 列表；规则元数据从规则库取。


def _check_orphan_refund(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    cur = conn.execute(
        """
        SELECT c.event_id, c.source_ref FROM cash_events c
        WHERE c.event_type='refund'
          AND c.source_ref NOT IN (
            SELECT source_ref FROM cash_events WHERE event_type='payment'
          )
        """
    )
    return [
        (f"孤儿退款（无对应支付）：event_id={r[0]} source_ref={r[1]}", 1) for r in cur.fetchall()
    ]


def _check_negative_qty(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    cur = conn.execute("SELECT event_id, qty FROM inventory_events WHERE qty < 0")
    return [(f"负数量：event_id={r[0]} qty={r[1]}", 1) for r in cur.fetchall()]


def _check_transfer_balance(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    cur = conn.execute(
        """
        SELECT
          COALESCE(SUM(CASE WHEN event_type='transfer_out' THEN qty ELSE 0 END),0)
        - COALESCE(SUM(CASE WHEN event_type='transfer_in' THEN qty ELSE 0 END),0)
        FROM inventory_events WHERE event_type IN ('transfer_out','transfer_in')
        """
    )
    delta = cur.fetchone()[0]
    if delta < 0:
        return [(f"调拨入库量超过出库量 {abs(delta)} 件（差额应为在途，出库记录可能缺失）", 1)]
    return []


def _check_over_refund(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    cur = conn.execute(
        """
        SELECT r.source_ref,
               SUM(r.amount_cent) AS refunded,
               COALESCE(p.paid, 0) AS paid
        FROM cash_events r
        LEFT JOIN (
            SELECT source_ref, SUM(amount_cent) AS paid
            FROM cash_events
            WHERE event_type = 'payment'
            GROUP BY source_ref
        ) p ON p.source_ref = r.source_ref
        WHERE r.event_type = 'refund'
        GROUP BY r.source_ref, p.paid
        HAVING SUM(r.amount_cent) > COALESCE(p.paid, 0)
        """
    )
    return [
        (f"超额退款：source_ref={r[0]} 已退={r[1]} 分 实付={r[2]} 分", 1) for r in cur.fetchall()
    ]


def _check_duplicate_inventory(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    cur = conn.execute(
        """
        SELECT event_type, sku_id, location_id, qty, occurred_at, source_ref, COUNT(*)
        FROM inventory_events
        GROUP BY event_type, sku_id, location_id, qty, occurred_at, source_ref
        HAVING COUNT(*) > 1
        """
    )
    return [
        (
            f"重复库存事件：{r[0]} {r[1]}@{r[2]} qty={r[3]} at={r[4]} ref={r[5]} x{r[6]}",
            r[6] - 1,
        )
        for r in cur.fetchall()
    ]


def _check_duplicate_cash(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    cur = conn.execute(
        """
        SELECT event_type, amount_cent, occurred_at, source_ref, COUNT(*)
        FROM cash_events
        GROUP BY event_type, amount_cent, occurred_at, source_ref
        HAVING COUNT(*) > 1
        """
    )
    return [
        (f"重复现金事件：{r[0]} amount={r[1]} at={r[2]} ref={r[3]} x{r[4]}", r[4] - 1)
        for r in cur.fetchall()
    ]


# --- 规则与检查的绑定 ----------------------------------------------------
#
# 规则编号 -> 检查函数。规则库 YAML 定义"这条规则是什么、为什么存在"，
# 这里定义"怎么查"。两者分离：改理由不用动代码，查法变了不用改理由。

_CHECKS: dict[str, callable] = {
    "QR-REF-001": _check_orphan_refund,
    "QR-AMT-002": _check_over_refund,
    "QR-DUP-003": _check_duplicate_inventory,
    "QR-DUP-004": _check_duplicate_cash,
    "QR-QTY-005": _check_negative_qty,
    "QR-TRF-006": _check_transfer_balance,
}


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _check_partition_key(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """QR-PART-007：DWD 事实表的 business_date 不得为空。"""
    out: list[tuple[str, int]] = []
    for table in ("dwd_cash_fact", "dwd_inventory_fact"):
        if not _table_exists(conn, table):
            continue
        n = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE business_date IS NULL OR business_date = ''"
        ).fetchone()[0]
        if n:
            out.append((f"分区键缺失：{table} 有 {n} 行 business_date 为空", n))
    return out


def _check_caliber_version(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """QR-CAL-008：ADS 层每行必须有非空 caliber_version。"""
    out: list[tuple[str, int]] = []
    for table in ("ads_cash_metric", "ads_inventory_metric"):
        if not _table_exists(conn, table):
            continue
        n = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE caliber_version IS NULL OR caliber_version = ''"
        ).fetchone()[0]
        if n:
            out.append((f"口径版本缺失：{table} 有 {n} 行 caliber_version 为空", n))
    return out


def _check_lineage_convergence(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """QR-LINE-009：指标目录里每个指标的血缘终点必须是 ads_ 应用层。

    这是目录层与数据层之间的一致性检查 —— 指标声称自己来自应用层，
    但如果目录里写的是别的表，那口径就还在别处算。
    """
    from .quality import load_quality_rules  # noqa: F401  (kept local)

    from ..analysis.catalog import load_catalog
    from ..core.assets import catalog_path

    try:
        cat = load_catalog(catalog_path())
    except Exception:  # noqa: BLE001 - 目录不可用不是数据问题
        return []
    bad = [
        m.metric_id
        for m in cat.metrics.values()
        if m.lineage is not None
        and m.lineage.serving_table
        and not m.lineage.serving_table.startswith("ads_")
    ]
    if not bad:
        return []
    return [(f"血缘终点未收敛到应用层：{', '.join(bad)}", len(bad))]


def _check_card_completeness(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """QR-CARD-010：每个指标必须有完整口径卡（纳入项与排除项均非空）。"""
    from ..analysis.catalog import load_catalog
    from ..core.assets import catalog_path

    try:
        cat = load_catalog(catalog_path())
    except Exception:  # noqa: BLE001
        return []
    bad = [
        m.metric_id
        for m in cat.metrics.values()
        if not m.has_full_card
    ]
    if not bad:
        return []
    return [(f"口径卡不完整：{', '.join(bad)}", len(bad))]


def _check_dim_coverage(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """QR-DIM-010：事实表里的维度编码应在维表中存在。

    维表缺行不会让数字算错，但会让 JOIN 后的中文名变成空串，
    报表上出现"无名区域" —— 所以是 warning 而不是 blocker。
    """
    out: list[tuple[str, int]] = []
    pairs = [
        ("cash_events", "region_code", "dim_region", "region_code"),
        ("cash_events", "branch_code", "dim_branch", "branch_code"),
        ("cash_events", "store_code", "dim_store", "store_code"),
        ("cash_events", "sku_code", "dim_sku", "sku_code"),
    ]
    for fact, fcol, dim, dcol in pairs:
        if not _table_exists(conn, fact) or not _table_exists(conn, dim):
            continue
        n = conn.execute(
            f"""
            SELECT COUNT(*) FROM (
                SELECT DISTINCT {fcol} AS code FROM {fact}
                WHERE {fcol} IS NOT NULL AND {fcol} <> '' AND {fcol} <> 'ALL'
                ) AS f
            WHERE NOT EXISTS (
                SELECT 1 FROM {dim} d WHERE d.{dcol} = f.code
            )
            """
        ).fetchone()[0]
        if n:
            out.append((f"维表缺编码：{fact}.{fcol} 有 {n} 个编码不在 {dim} 中", n))
    return out


def _check_dimension_sparsity(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """QR-COV-011：维度取值稀疏度（空值 / ALL 占位比例）。

    线上订单天然没有门店与分公司，占位率高是正常的 ——
    但"正常"和"没人注意"是两回事，所以列为 info 让它可见。
    """
    out: list[tuple[str, int]] = []
    for table, cols in (
        ("cash_events", ("region_code", "branch_code", "store_code", "sku_code", "channel")),
        ("inventory_events", ("region_code",)),
    ):
        if not _table_exists(conn, table):
            continue
        total = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if not total:
            continue
        for col in cols:
            if not _table_exists(conn, table):
                continue
            n = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {col} IS NULL OR {col} = '' OR {col} = 'ALL'"
            ).fetchone()[0]
            if n:
                pct = n * 100 // total
                out.append(
                    (f"维度占位率：{table}.{col} 有 {n}/{total} 行为空或 ALL（{pct}%）", n)
                )
    return out


# --- QR-LAYER-012：分层加工链有数据 --------------------------------------

# 贴源事件表 -> 分层表的对应关系。
# 只有「贴源有数据、对应层没数据」才是问题 —— 全空的库（无事件）不该报错。
_LAYER_SOURCE_MAP: tuple[tuple[str, str], ...] = (
    ("ods_cash_events", "cash_events"),
    ("ods_inventory_events", "inventory_events"),
    ("dwd_cash_fact", "cash_events"),
    ("dwd_inventory_fact", "inventory_events"),
    ("dws_cash_daily_dim", "cash_events"),
    ("dws_inventory_daily_dim", "inventory_events"),
    ("ads_cash_metric", "cash_events"),
    ("ads_inventory_metric", "inventory_events"),
)


def _check_layer_population(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """QR-LAYER-012：贴源有数据，分层表不能是空的。

    **为什么这条规则必须存在**：编译器优先查 ADS 层，判断依据是
    「这张表有没有列」，不是「这张表有没有数据」（见 analysis/compiler.py
    的 `_has_table`）。所以一个建好了表、但从没跑过加工链的数据集，
    每一次查询都会返回空结果 —— 而空结果在报表上长得很像
    「这个期间没有业务」。这是最典型的静默算错：**没人报错，数字就是错的**。

    判据（两条同时成立才算违规）：

    1. 贴源事件表非空（否则是「本来就没数据」，不是「没加工」）；
    2. 对应分层表存在但行数为 0（表在，就是没灌进去）。

    只在层表**存在**时检查：老数据集（toy 模板 / 无分层 schema）
    根本没有这些表，不适用本规则。
    """
    out: list[tuple[str, int]] = []
    for layer_table, source_table in _LAYER_SOURCE_MAP:
        if not _table_exists(conn, layer_table):
            continue
        if not _table_exists(conn, source_table):
            continue
        source_rows = conn.execute(f"SELECT COUNT(*) FROM {source_table}").fetchone()[0]
        if not source_rows:
            # 贴源本身没数据 —— 这是「没有业务」，不是「没有加工」。
            continue
        layer_rows = conn.execute(f"SELECT COUNT(*) FROM {layer_table}").fetchone()[0]
        if layer_rows == 0:
            out.append(
                (
                    f"分层未加工：{layer_table} 有 0 行，但贴源表 {source_table} "
                    f"有 {source_rows} 行（表存在说明 schema 已升级，"
                    f"但加工链没跑）",
                    source_rows,
                )
            )
    return out


def _check_governed_dimension_references(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """QR-DIM-013: reject orphan parent/leaf dimension references when sourced dims exist."""
    source_tables = ("ods_dim_region", "ods_dim_branch", "ods_dim_store", "ods_dim_sku")
    if not any(_table_exists(conn, t) and conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in source_tables):
        return []
    out: list[tuple[str, int]] = []
    checks = (
        ("dim_branch.region_code", "SELECT DISTINCT region_code FROM dim_branch WHERE region_code NOT IN (SELECT region_code FROM dim_region)"),
        ("dim_store.branch_code", "SELECT DISTINCT branch_code FROM dim_store WHERE branch_code NOT IN (SELECT branch_code FROM dim_branch)"),
    )
    for label, sql in checks:
        parent_table = "dim_" + ("region" if label.endswith("region_code") else "branch")
        child_table = label.split(".")[0]
        if not (_table_exists(conn, child_table) and _table_exists(conn, parent_table)):
            continue
        values = [str(row[0]) for row in conn.execute(sql).fetchall()]
        if values:
            joined = ", ".join(sorted(set(values)))
            out.append((f"维度孤儿引用：{label} 缺少父级值 {joined}", len(values)))
    # 事实维度编码缺失：ALL / CN-ALL 是「不按维度统计」的占位编码，不算缺失。
    fact_refs = (
        ("cash_events", "region_code", "dim_region", "region_code"),
        ("cash_events", "branch_code", "dim_branch", "branch_code"),
        ("cash_events", "store_code", "dim_store", "store_code"),
        ("cash_events", "sku_code", "dim_sku", "sku_code"),
        ("inventory_events", "region_code", "dim_region", "region_code"),
        ("dwd_cash_fact", "region_code", "dim_region", "region_code"),
        ("dwd_cash_fact", "branch_code", "dim_branch", "branch_code"),
        ("dwd_cash_fact", "store_code", "dim_store", "store_code"),
        ("dwd_cash_fact", "sku_code", "dim_sku", "sku_code"),
        ("dwd_inventory_fact", "region_code", "dim_region", "region_code"),
        ("dwd_inventory_fact", "sku_id", "dim_sku", "sku_code"),
    )
    for fact, fcol, dim, dcol in fact_refs:
        if not (_table_exists(conn, fact) and _table_exists(conn, dim)):
            continue
        values = [
            str(row[0])
            for row in conn.execute(
                f"""
                SELECT DISTINCT {fcol} FROM {fact}
                WHERE {fcol} IS NOT NULL AND {fcol} <> ''
                  AND {fcol} NOT IN ('ALL', 'CN-ALL')
                  AND NOT EXISTS (
                      SELECT 1 FROM {dim} d WHERE d.{dcol} = {fact}.{fcol}
                  )
                """
            ).fetchall()
        ]
        if values:
            joined = ", ".join(sorted(set(values)))
            out.append(
                (f"事实维度缺失：{fact}.{fcol} 缺少值 {joined}（{len(values)} 个）", len(values))
            )
    return out


_CHECKS["QR-DIM-010"] = _check_dim_coverage
_CHECKS["QR-COV-011"] = _check_dimension_sparsity
_CHECKS["QR-PART-007"] = _check_partition_key
_CHECKS["QR-CAL-008"] = _check_caliber_version
_CHECKS["QR-LINE-009"] = _check_lineage_convergence
_CHECKS["QR-CARD-010"] = _check_card_completeness
_CHECKS["QR-LAYER-012"] = _check_layer_population
_CHECKS["QR-DIM-013"] = _check_governed_dimension_references


def validate_dataset_detailed(
    database_path: Path,
    library: QualityRuleLibrary | None = None,
) -> QualityReport:
    """Run every rule in the library against the dataset.

    The old ``validate_dataset`` kept its behaviour (same six invariants,
    same ``issues`` strings) — this function only adds the rule codes,
    severities and rationales on top.
    """
    lib = library if library is not None else load_quality_rules()
    findings: list[RuleFinding] = []

    conn = sqlite3.connect(database_path)
    try:
        for code, rule in lib.rules.items():
            check = _CHECKS.get(code)
            if check is None:
                continue
            try:
                rows = check(conn)
            except sqlite3.Error:
                # 数据集里没有该规则需要的表 —— 规则不适用，跳过而不是报错。
                continue
            for detail, count in rows:
                findings.append(
                    RuleFinding(
                        code=code,
                        name=rule.name,
                        severity=rule.severity,
                        category=rule.category,
                        rationale=rule.rationale,
                        detail=detail,
                        count=count,
                    )
                )
    finally:
        conn.close()

    issues = [f"[{f.code}] {f.detail}" for f in findings]
    ok = not any(f.blocks_activation for f in findings)
    return QualityReport(
        ok=ok,
        issues=issues,
        findings=findings,
        rules_version=lib.version,
    )


def validate_dataset(database_path: Path) -> QualityReport:
    """Validate a dataset and return the report.

    Kept as the module's headline entry point; ``issues`` stays a list of
    strings so existing callers keep working.
    """
    return validate_dataset_detailed(database_path)
