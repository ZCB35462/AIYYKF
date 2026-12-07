"""Read-only SQL execution + query_metrics tool (T06 → D0 Task 3).

Amounts stay integer cents in totals/rows; display layers convert to yuan.
Database path comes from the dataset manifest, never from model/user input.

D0 Task 3：ChatBI 的每一个数据库执行入口（主问数、反向找数、下钻、MCP、
历史重放）都经本模块执行，且只允许命中已发布 DM 消费视图 ——
缺 DM 显式 DM_UNAVAILABLE，绝不回退 ADS/DWD/维表/原始事件表。
"""

from __future__ import annotations

import decimal
import json
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Sequence
from typing import Any

from ..core.contracts import AnalysisResult, RequestContext
from ..core.identity import authorize
from .catalog import MetricCatalog, load_catalog
from .citation import build_caliber_citations
from .compiler import (
    CASH_TABLE,
    INVENTORY_TABLE,
    DERIVED_METRICS,
    CompiledQuery,
    CompileError,
    compile_query,
    compile_record_ref_query,
    CHATBI_VIEWS,
    DM_CASH_VIEW,
)
from .query_spec import QuerySpec, ValidatedSpec, validate_spec
from .sql_guard import guard_chatbi_compiled
from ..data.connectors import ACTIVE_DB_CONNECTOR
from ..data.dm_views import _VIEW_COLUMNS, verify_published_views

# 已发布维度映射（展示名）：来源是治理后的 dim_* 维表（Task 1 ODS→DIM 发布），
# 编译期用于筛选值中文名→编码转换，查询后用于输出编码→展示名转换。
# ChatBI SQL 本身不 JOIN 维表 —— 映射转换发生在查询前后的受控代码里。
_DIM_DISPLAY_SOURCES: dict[str, tuple[str, str, str]] = {
    "region": ("dim_region", "region_code", "region_name"),
    "branch": ("dim_branch", "branch_code", "branch_name"),
    "store": ("dim_store", "store_code", "store_name"),
    "sku": ("dim_sku", "sku_code", "sku_name"),
}

# channel 无维表：已发布的 1:1 静态映射（与编译器筛选侧同一套语义）。
_CHANNEL_CODE_TO_NAME = {"online": "线上", "offline": "线下"}

# 支付/退款两侧的指标归属。缺失侧语义只覆盖这两侧（「侧」=支付侧/退款侧）；
# 库存族指标的组内缺行沿用外对齐 0 补齐（I3 语义，不是「缺失侧」）。
_CASH_SIDE_OF: dict[str, str] = {"M01": "支付侧", "M04": "支付侧", "M02": "退款侧"}


class ExecutionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _table_columns(conn, table: str) -> frozenset[str]:
    """Column names for SQLite and external connectors behind one helper."""
    if hasattr(conn, "column_names"):
        return frozenset(conn.column_names(table))
    return frozenset(r[1] for r in conn.execute(f"PRAGMA table_info({table})"))



def _probe_layer_population(
    conn_probe,
    database_path: Path,
) -> list[str]:
    """哪些 DM 视图有定义但没有数据 —— 即「口径/视图没发布」。

    **为什么要在这里查一遍**：数据质量门禁（QR-LAYER-012）挡的是「激活数据集」，
    但查询路径还有别的入口（人工替换的 sqlite 文件、旧数据集、直接调执行器）。
    ChatBI 读的是 DM 视图；视图空而明细宽表有数，每次查询就静默返回空 ——
    报表上看着像「这期间没业务」。

    这里把「视图在但没数」这件事变成一条显式的 limitation，
    让结果自己承认「我不是没有业务，我是没发布」。
    """
    if getattr(conn_probe, "dialect", "sqlite") != "sqlite" or not database_path.exists():
        return []
    findings: list[str] = []
    for view, source in (
        ("dm_cash", CASH_TABLE),
        ("dm_inventory", INVENTORY_TABLE),
    ):
        cols = _table_columns(conn_probe, view)
        if not cols:
            # 视图根本不存在 —— 旧库缺 DM，编译期 DM_UNAVAILABLE 会先拦住。
            # 这里不重复报。
            continue
        source_cols = _table_columns(conn_probe, source)
        if not source_cols:
            continue
        source_rows = conn_probe.execute(f"SELECT COUNT(*) FROM {source}").fetchone()[0]
        if not source_rows:
            continue
        try:
            view_rows = conn_probe.execute(f"SELECT COUNT(*) FROM {view}").fetchone()[0]
        except sqlite3.Error:
            # 视图定义被改坏 —— 指纹校验会以 DM_VIEW_DRIFT 拦住，这里不重复报。
            continue
        if view_rows == 0:
            findings.append(view)
    return findings

def _manifest_evidence(conn: sqlite3.Connection) -> dict[str, str | None]:
    """从数据集 manifest（dataset_manifest 表）取真实水位/批次证据。

    C04：data_cutoff 只能是「数据侧声明的水位」——

    * 有批次/水位记录 → 用 manifest 里的值；
    * 没有来源 → None（unknown），绝不回填 datetime.now。

    现状：生成器只写 seed/schema_version/template_version/counts/layers，
    没有水位字段，所以现库的 data_cutoff 如实为空（U11 补真实水位后再有值）。
    判定基准是**值**而不是「有没有字段」：unknown/空串不算证据。
    """
    if getattr(conn, "dialect", "sqlite") != "sqlite":
        # 外部库没有本地 manifest；无来源就如实返回 unknown，
        # 也避免在只读事务里做一次注定失败的查询把事务拖入 aborted 状态。
        cutoff = conn.watermark_value() if hasattr(conn, "watermark_value") else None
        return {"data_cutoff": cutoff, "last_successful_batch_at": None}
    meta: dict[str, Any] = {}
    try:
        rows = conn.execute("SELECT key, value FROM dataset_manifest").fetchall()
    except Exception:
        rows = []
    for key, value in rows:
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            parsed = value
        if isinstance(parsed, dict):
            meta.update(parsed)
        else:
            meta[str(key)] = parsed

    def _evidence(*names: str) -> str | None:
        for name in names:
            raw = meta.get(name)
            text = str(raw).strip() if raw is not None else ""
            if text and text.lower() != "unknown":
                return text
        return None

    return {
        # 水位 = 数据覆盖到什么时候（data_cutoff / source_watermark）
        "data_cutoff": _evidence("data_cutoff", "source_watermark", "watermark"),
        # 最近一次成功加工批次（batch 记录的完成/生成时间）
        "last_successful_batch_at": _evidence(
            "last_successful_batch_at", "generated_at", "processed_at"
        ),
    }


def _open_readonly(database_path: Path):
    active = ACTIVE_DB_CONNECTOR.get()
    if active is not None:
        return active.open_readonly()
    path = Path(database_path)
    if not path.exists():
        raise ExecutionError("DATASET_MISSING", f"数据集不存在: {path.name}")
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def _period_coverage_limitations(
    conn,
    period: dict[str, Any] | None,
    requested_metric_ids: tuple[str, ...],
    scope: tuple[str, ...],
) -> list[str]:
    """State when a queried cash period extends beyond observable authorized rows."""
    from .nl_period import human_period

    cash_metrics = {"M01", "M02", "M03", "M04", "M06"}
    if not period or not set(requested_metric_ids) & cash_metrics:
        return []
    start = str(period.get("start") or "")[:10]
    end = str(period.get("end") or "")[:10]
    if not start or not end:
        return []
    where = ""
    params: dict[str, str] = {}
    if scope and not {"*", "CN-ALL"} & set(scope):
        marks = []
        for index, value in enumerate(scope):
            key = f"coverage_{index}"
            params[key] = str(value)
            marks.append(f":{key}")
        where = f" WHERE region_code IN ({','.join(marks)})"
    try:
        row = conn.execute(
            "SELECT MIN(business_date),MAX(business_date) FROM dm_cash" + where,
            params,
        ).fetchone()
        lo, hi = row if row is not None else (None, None)
    except Exception:
        return [
            "无法核验所问期间与当前授权数据覆盖范围的关系；"
            "金额可能不完整，不能视为覆盖全部期间的完整累计"
        ]
    if not lo or not hi:
        return [
            "当前授权范围没有可用于判断期间完整性的现金事实；"
            "零事件结果不代表金额为零，也不能视为完整累计"
        ]
    if start < str(lo)[:10] or end > str(hi)[:10] + "T23:59:59":
        return [
            f"当前授权数据只覆盖部分所问期间（可观测 {str(lo)[:10]} 至 {str(hi)[:10]}，"
            f"所问 {human_period(period)}）；展示金额仅为已知部分，"
            "不可视为完整累计，也不能据此判断未覆盖期间为零"
        ]
    return []


def _load_dim_display(conn) -> dict[str, dict[str, str]]:
    """加载已发布维度映射 {dim: {code: name}}（治理后的 dim_* 只读投影）。

    这是「查询后由已发布映射转换」的映射来源：DM 视图只带业务编码，
    展示名在查询后由这里加载的映射转换；筛选侧的中文名→编码转换
    在编译器用同一份映射完成。无维度数据的库（toy）映射为空，编码透传。
    """
    out: dict[str, dict[str, str]] = {}
    for dim, (table, code_col, name_col) in _DIM_DISPLAY_SOURCES.items():
        cols = _table_columns(conn, table)
        if code_col not in cols or name_col not in cols:
            continue
        rows = conn.execute(f"SELECT {code_col}, {name_col} FROM {table}").fetchall()
        if rows:
            out[dim] = {str(r[0]): str(r[1]) for r in rows}
    return out


def _apply_dim_display(
    rows: list[dict[str, Any]],
    group_by: tuple[str, ...],
    dim_display: dict[str, dict[str, str]] | None,
) -> list[dict[str, Any]]:
    """查询后转换：维度编码 → 已发布展示名（无映射时编码透传）。"""
    if not group_by:
        return rows
    for row in rows:
        for dim in group_by:
            if dim not in row or row[dim] is None:
                continue
            value = row[dim]
            if dim == "channel":
                row[dim] = _CHANNEL_CODE_TO_NAME.get(value, value)
            elif dim_display:
                row[dim] = dim_display.get(dim, {}).get(value, value)
    return rows


def cents_to_yuan(cents: int | None) -> float | None:
    """Display helper: integer cents → yuan. Storage never uses this."""
    if cents is None:
        return None
    return cents / 100.0


def _eval_derived(metric_id: str, values: dict[str, Any]) -> Any:
    bases = DERIVED_METRICS[metric_id]
    if metric_id == "M03":
        # 缺任一侧不给净值：缺失 ≠ 0，补 0 会得到看似完整的假净值。
        left = values.get("M01")
        right = values.get("M02")
        if left is None or right is None:
            return None
        return int(left) - int(right)
    if metric_id == "M06":
        num = values.get("M01")
        denom = values.get("M04")
        if num is None or denom is None or not denom:
            return None  # 缺基数或零分母不适用
        return int(num) // int(denom)
    raise ExecutionError("DERIVED_UNSUPPORTED", f"未实现派生指标: {metric_id} (bases={bases})")


def _dry_plan(conn, query: CompiledQuery) -> list[str]:
    """执行前 EXPLAIN 预检（WrenAI dry-plan 设计借鉴，2026-10-25）。

    返回计划警告（全表扫描等），异常转结构化 CompileError——
    把 schema/语法类失败从执行期左移到计划期，错误可回喂自愈。
    """
    if getattr(conn, "dialect", "sqlite") != "sqlite":
        return []
    try:
        cur = conn.execute("EXPLAIN QUERY PLAN " + query.sql, dict(query.params))
        details = [str(r[-1]) for r in cur.fetchall()]
    except sqlite3.Error as exc:
        raise CompileError(
            "PLAN_FAILED",
            f"查询计划校验失败: {exc}（请检查期间/维度/筛选条件）",
        ) from exc
    warnings: list[str] = []
    scan_tables = [d for d in details if "SCAN" in d.upper() and "INDEX" not in d.upper()]
    if len(scan_tables) >= 2:
        warnings.append("多表全扫描（存在笛卡尔积风险），建议缩小期间或减少维度")
    elif scan_tables:
        warnings.append(f"全表扫描: {scan_tables[0]}（建议缩小期间）")
    return warnings


def _run_one(
    conn,
    query: CompiledQuery,
    row_budget: int,
    duration_budget_seconds: float | None = None,
) -> list[dict[str, Any]]:
    """Run one compiled query under the row cap and the duration cap.

    A8: the SQL duration cap used to be a number in a YAML file that
    nothing read. It is now enforced by a SQLite progress handler: the
    handler runs every N VM instructions, so a runaway query is
    interrupted instead of holding the request open until the HTTP client
    gives up.
    """
    params = dict(query.params)
    # hard row cap from budget — never trust the compiled limit alone
    limit = params.get("row_limit")
    if not isinstance(limit, int) or limit < 1:
        limit = 1
    params["row_limit"] = min(limit, row_budget)

    use_guard = bool(duration_budget_seconds and duration_budget_seconds > 0)
    timed_out = False
    if use_guard:
        deadline = time.perf_counter() + float(duration_budget_seconds)

        def _guard() -> int:
            nonlocal timed_out
            if time.perf_counter() > deadline:
                timed_out = True
                # Returning a non-zero value asks SQLite to abort the
                # statement. Raising here would be swallowed by sqlite3
                # and surface as a bare "interrupted" error, which says
                # nothing about why it stopped.
                return 1
            return 0

        conn.set_progress_handler(_guard, 1000)

    try:
        if getattr(conn, "dialect", "sqlite") == "postgres" and use_guard:
            # SET does not accept bind parameters; the value is an internally
            # derived integer (milliseconds), never user input.
            millis = max(1, int(float(duration_budget_seconds) * 1000))
            conn.execute(f"SET LOCAL statement_timeout = {millis}")
        cur = conn.execute(query.sql, params)
        cols = [d[0] for d in cur.description or []]
        out: list[dict[str, Any]] = []
        for row in cur.fetchall():
            out.append({cols[i]: _json_value(row[i]) for i in range(len(cols))})
        return out
    except Exception as exc:
        if timed_out:
            raise ExecutionError(
                "BUDGET_EXCEEDED",
                f"SQL 执行超时（上限 {duration_budget_seconds}s）",
            ) from exc
        raise
    finally:
        if use_guard:
            conn.set_progress_handler(None, 0)


def _json_value(value: Any) -> Any:
    """Normalize driver-specific scalars (Decimal/date/UUID) for the API layer."""
    if isinstance(value, decimal.Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if not isinstance(value, (str, bytes)) and hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _merge_metric_value(
    dest: dict[str, Any],
    metric_id: str,
    value: Any,
) -> None:
    """C2: additive metrics sum across rows; missing/None ignored."""
    if value is None:
        return
    if metric_id not in dest or dest[metric_id] is None:
        dest[metric_id] = value
    else:
        dest[metric_id] = dest[metric_id] + value


def execute_queries(
    queries: list[CompiledQuery],
    ctx: RequestContext,
    *,
    database_path: Path,
    dataset_id: str,
    catalog_version: str,
    period_or_as_of: dict[str, Any],
    scope_summary: str,
    metric_names: dict[str, str] | None = None,
    requested_metric_ids: tuple[str, ...] | None = None,
    # T36: 下钻用的单据 id。**用与主查询完全相同的 WHERE 编译**，
    # 所以下钻不可能超出授权范围。
    record_ref_query: CompiledQuery | None = None,
    # T33: 口径引用从指标目录投影 —— 答案卡的口径不是模型写的。
    catalog: MetricCatalog | None = None,
    # T40 补：探测到「分层表有列但没数据」时传进来 —— 结果必须自己承认这一点。
    empty_layer_tables: tuple[str, ...] = (),
    # D0 Task 3：已发布维度映射（查询后编码→展示名转换）。
    dim_display: dict[str, dict[str, str]] | None = None,
    # D0 Task 3：缺 DM 附属视图等显式限制（不回退、不静默）。
    extra_limitations: tuple[str, ...] = (),
    # 聚合路由来源：命中的指标读聚合视图，其余的读行级宽视图。
    source_routes: Sequence[dict[str, str]] = (),
) -> AnalysisResult:
    """Execute compiled read-only queries and assemble an AnalysisResult.

    D0 Task 3：这里是 ChatBI 的公共数据库执行点 —— 每条查询（含 record_refs）
    都过 guard_chatbi_compiled：表集合强制 ⊆ DM 视图 ∩ caller 列表。
    即使调用方把物理表写进 allowed_tables，交集也会挡掉，caller 不能放宽。
    """
    if not queries:
        raise ExecutionError("EMPTY_QUERIES", "没有可执行的已编译查询")

    max_exec = ctx.budget.max_sql_executions_per_turn
    if len(queries) > max_exec:
        raise ExecutionError(
            "BUDGET_EXCEEDED",
            f"SQL 执行预算不足: 需要 {len(queries)} > {max_exec}",
        )

    # I4/D0: parse + allowlist gate after compile_query, before any sqlite execute.
    # 公共入口用 DM 守卫（guard_chatbi_compiled），不用通用 guard_compiled ——
    # 通用守卫是内部测试/管理流程的工具，不是 ChatBI 的安全边界。
    for query in queries:
        guard_chatbi_compiled(query.sql, query.params, query.allowed_tables)

    row_budget = ctx.budget.max_sql_rows
    # A8: the SQL duration cap, now actually enforced (see _run_one).
    sql_duration_budget = float(getattr(ctx.budget, "max_sql_duration_seconds", 0) or 0)
    conn = _open_readonly(database_path)
    # C04：真实水位/批次证据只从数据集 manifest 取（无来源 → None）。
    evidence = _manifest_evidence(conn)
    plan_warnings: list[str] = []
    # T31: wall clock for guard + EXPLAIN dry-plan + the actual SELECTs.
    exec_started = time.perf_counter()
    try:
        # dry-plan 预检（P0-2）：EXPLAIN 先行，计划失败/风险在执行前暴露
        for query in queries:
            plan_warnings.extend(_dry_plan(conn, query))
        totals: dict[str, Any] = {}
        derived_ids: list[str] = []
        sql_parts: list[str] = []
        params_dump: dict[str, Any] = {}
        event_count = 0
        fact_results: list[tuple[CompiledQuery, list[dict[str, Any]]]] = []
        # D0 Task 4：按「事实行是否存在」记录指标在场性 —— 与取值无关，
        # 值为 0 的行是真零（在场），完全没有行才是缺失。
        metric_presence: set[str] = set()

        for qi, query in enumerate(queries):
            sql_parts.append(query.sql)
            for k, v in query.params.items():
                params_dump[f"q{qi}.{k}"] = v
            derived_ids.extend(query.derived_metric_ids)
            rows = _run_one(conn, query, row_budget, sql_duration_budget)
            fact_results.append((query, rows))
            for row in rows:
                if query.layer == "dm":
                    # DM 查询按 metric_id 分行：一个维度组合会有多行
                    # （每个指标一行）。指标值从 metric_value 取，
                    # 事件数只有一行计入（否则重复计数）。
                    mid = str(row.get("metric_id") or "")
                    value = row.get("metric_value")
                    if mid:
                        # 计划 25 缺失侧语义：event_count=0 的行是无 GROUP BY
                        # 聚合的占位行（SUM 空集=0），背后没有任何事实行 ——
                        # 不算在场、不并入取值；缺失侧才留空而不是补 0 出假净值。
                        if int(row.get("event_count") or 0) > 0:
                            metric_presence.add(mid)
                            _merge_metric_value(totals, mid, value)
                    event_count += int(row.get("event_count") or 0) if mid == (
                        query.metric_ids[0] if query.metric_ids else ""
                    ) else 0
                    continue
                event_count += int(row.get("event_count") or 0)
                for mid in query.metric_ids:
                    alias = mid.lower()
                    if alias in row:
                        metric_presence.add(mid)
                        _merge_metric_value(totals, mid, row[alias])

        # derived metrics from base totals
        for mid in dict.fromkeys(derived_ids):
            totals[mid] = _eval_derived(mid, totals)

        # rebuild rows as business dicts when grouping was requested
        group_by: tuple[str, ...] = ()
        for query in queries:
            if query.group_by:
                group_by = query.group_by
                break

        business_rows: list[dict[str, Any]] = []
        if group_by:
            # I3: outer-align metrics across fact queries on group_by dim tuples.
            aligned: dict[tuple[Any, ...], dict[str, Any]] = {}
            presence_by_key: dict[tuple[Any, ...], set[str]] = {}
            key_order: list[tuple[Any, ...]] = []
            for query, rows in fact_results:
                for row in rows:
                    key = tuple(row.get(dim) for dim in group_by)
                    slot = aligned.get(key)
                    if slot is None:
                        slot = {dim: row.get(dim) for dim in group_by}
                        slot["event_count"] = 0
                        aligned[key] = slot
                        key_order.append(key)
                    if query.layer == "dm":
                        # DM 行按 metric_id 区分：值累加到对应指标，
                        # 事件数只在首个指标行计一次（否则按指标数翻倍）。
                        mid = str(row.get("metric_id") or "")
                        # 同上：event_count=0 的占位行不代表组内事实行 —— 不在场。
                        if mid and int(row.get("event_count") or 0) > 0:
                            presence_by_key.setdefault(key, set()).add(mid)
                            _merge_metric_value(slot, mid, row.get("metric_value"))
                        if mid == (query.metric_ids[0] if query.metric_ids else ""):
                            slot["event_count"] = int(slot.get("event_count") or 0) + int(
                                row.get("event_count") or 0
                            )
                        continue
                    for mid in query.metric_ids:
                        alias = mid.lower()
                        if alias in row:
                            presence_by_key.setdefault(key, set()).add(mid)
                            _merge_metric_value(slot, mid, row[alias])
                    slot["event_count"] = int(slot.get("event_count") or 0) + int(
                        row.get("event_count") or 0
                    )

            for key in key_order:
                slot = aligned[key]
                slot_presence = presence_by_key.get(key, set())
                item: dict[str, Any] = {dim: slot.get(dim) for dim in group_by}
                for mid in (requested_metric_ids or tuple(sorted(totals))):
                    if mid in DERIVED_METRICS:
                        # I3: derived from merged base values after alignment
                        item[mid] = _eval_derived(mid, slot)
                    elif mid in _CASH_SIDE_OF and mid not in slot_presence:
                        # D0 Task 4：组内缺失支付/退款侧留空，不补 0；
                        # 值为 0 的行是真零，走下面分支保留 0。
                        item[mid] = None
                    else:
                        # outer-align: fact family with no row for this key → 0
                        item[mid] = slot.get(mid, 0)
                item["event_count"] = slot.get("event_count", 0)
                business_rows.append(item)

        requested = requested_metric_ids or tuple(sorted(totals))
        ordered_totals = {mid: totals.get(mid) for mid in requested}
        # D0 Task 4 缺失侧：请求的基础指标（含派生基数）在其来源结果里
        # 一行都没有 → 缺失（与取值无关）；只要别处有事实行，就是证据不全。
        required_bases = {mid for query in queries for mid in query.metric_ids}
        missing_required = sorted(required_bases - metric_presence)
        partial_missing = bool(missing_required) and bool(metric_presence)

        for mid in requested:
            if mid in DERIVED_METRICS:
                if partial_missing:
                    ordered_totals[mid] = _eval_derived(mid, totals)
                else:
                    # 全空（no_data）维持既有契约：缺失基数按 0 汇总，
                    # 由 no_data 的「非实际零业务值」限制说明兜底。
                    basis = {b: (totals.get(b, 0) or 0) for b in DERIVED_METRICS[mid]}
                    ordered_totals[mid] = _eval_derived(mid, basis)
            elif mid in metric_presence:
                if ordered_totals[mid] is None:
                    ordered_totals[mid] = 0
            else:
                ordered_totals[mid] = None if partial_missing else 0

        status = "no_data" if event_count == 0 else "completed"
        limitations: list[str] = []
        if partial_missing:
            status = "insufficient_evidence"
            parts = [f"{mid}（{_CASH_SIDE_OF.get(mid, '事实侧')}）" for mid in missing_required]
            limitations.append(
                "缺失侧：" + "、".join(parts) + " 在所选范围内无任何事实行，不等于业务为 0；"
                "不补 0，缺失侧总值与派生净值留空，结果不完整（insufficient_evidence）"
            )
        if status == "no_data":
            limitations.append("所选期间/时点无匹配事件（非实际零业务值）")
        # D0 Task 3：口径不再有「回退明细表」路径 —— 缺 DM 直接失败关闭。
        # 调用方传入的显式限制（如缺 dm_cash 致下钻不可用）在此透出。
        limitations.extend(extra_limitations)
        limitations.extend(
            _period_coverage_limitations(
                conn,
                period_or_as_of,
                requested,
                ctx.identity.data_scopes,
            )
        )
        # T40 补：**空的分层表比没有分层表更危险**。
        # 没有 ADS 表 -> 回落明细表，至少口径还是算出来的（只是非标准路径）。
        # 有 ADS 表但没数据 -> 查询命中它、返回空、看上去像「这期间没业务」。
        # 所以这一条必须说清楚：不是没业务，是没加工。
        if empty_layer_tables:
            # D0 Task 5：这条会随业务投影原样给到业务账号 —— 只说「哪一层没发布」，
            # 不报物理表名（物理落点是内部实现细节，不是业务语言）。
            limitations.append(
                "该数据集的 DM 视图存在但没有数据（口径数据/视图未发布）："
                "查询命中空视图，0 结果不等于业务为 0，请检查口径表装载与视图发布"
            )
        # C04：水位未知要自己说清楚 —— 查询时刻是「什么时候问的」，
        # 不是「数据到什么时候」，绝不拿它冒充新鲜度。
        if not evidence["data_cutoff"]:
            limitations.append(
                "数据水位未知：数据集 manifest 无真实批次/水位证据，"
                "data_cutoff 留空（unknown），不以查询时刻冒充"
            )
        # dry-plan 计划警告随结果透出（提示层，不作废查询）
        limitations.extend(plan_warnings[:2])

        # T33: 口径引用 —— 从指标目录投影，不是模型写的自由文本。
        caliber_citations = build_caliber_citations(
            catalog if catalog is not None else MetricCatalog("v1", "Asia/Shanghai", {}),
            requested,
            # period_or_as_of 是扁平的：要么 {"start","end","tz"}，要么 {"as_of"}
            period=(
                period_or_as_of
                if isinstance(period_or_as_of, dict) and "start" in period_or_as_of
                else None
            ),
            as_of=(
                period_or_as_of.get("as_of")
                if isinstance(period_or_as_of, dict)
                else None
            ),
        )
        metric_versions = {c.metric_id: c.semver for c in caliber_citations if c.semver}

        # T36: 取单据 id（供 get_records 下钻）。失败不阻断主结果 ——
        # 下钻是附加能力，不该让主查询白跑。
        record_refs: list[str] = []
        if record_ref_query is not None:
            try:
                # 下钻同样过 DM 守卫 —— 只读 dm_cash，不旁路。
                guard_chatbi_compiled(
                    record_ref_query.sql,
                    record_ref_query.params,
                    record_ref_query.allowed_tables,
                )
                ref_rows = _run_one(conn, record_ref_query, row_budget)
                record_refs = [
                    str(r.get("event_id"))
                    for r in ref_rows
                    if r.get("event_id")
                ]
            except (sqlite3.Error, CompileError):
                record_refs = []

        return AnalysisResult(
            result_id=f"res-{uuid.uuid4().hex[:16]}",
            run_id=ctx.trace_id,
            query_hash="|".join(q.query_hash for q in queries),
            dataset_id=dataset_id,
            catalog_version=catalog_version,
            metric_definitions=dict(metric_names or {}),
            rows=_apply_dim_display(business_rows, group_by, dim_display),
            totals=ordered_totals,
            period_or_as_of=dict(period_or_as_of),
            scope_summary=scope_summary,
            # C04：查询时刻如实记录；水位/批次只报有来源的值，
            # 无证据留 None（unknown）—— 假新鲜是最贵的一种错。
            queried_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            data_cutoff=evidence["data_cutoff"],
            last_successful_batch_at=evidence["last_successful_batch_at"],
            status=status,  # type: ignore[arg-type]
            limitations=limitations,
            record_refs=record_refs,
            metric_versions=metric_versions,
            caliber=caliber_citations,
            compiled_sql=";\n".join(sql_parts) if sql_parts else None,
            sql_params=params_dump,
            source_routes=list(source_routes),
        )
    finally:
        conn.close()
        _record_sql_exec(ctx, (time.perf_counter() - exec_started) * 1000.0)


def query_metrics(
    spec: QuerySpec | dict[str, Any],
    ctx: RequestContext,
    *,
    database_path: Path,
    dataset_id: str,
    catalog: MetricCatalog | None = None,
) -> AnalysisResult:
    """Controlled query tool: QuerySpec → validated compile → read-only execute.

    Returns AnalysisResult (business contract). Internal SQL lives on the result
    only for ops and is stripped by project_business_result().
    """
    if catalog is None:
        from ..core.assets import catalog_path

        catalog = load_catalog(catalog_path())

    # C1: capability check at tool boundary — model cannot skip authorization.
    authorize(ctx.identity, "run_analysis")

    if isinstance(spec, dict):
        spec = QuerySpec(**spec)

    validated: ValidatedSpec = validate_spec(spec, ctx, catalog=catalog)
    from .capabilities import check_query_capabilities
    # D0 Task 3：探测 DM 视图（存在性 + 列）与已发布维度映射。
    # 缺视图 → 编译期 DM_UNAVAILABLE；缺列 → DIM_UNAVAILABLE（编译期 400，
    # 不留到执行期 500）。旧库缺 DM 绝不回退物理表。
    conn_probe = _open_readonly(database_path)
    source_drift: dict[str, str] = {}
    try:
        dm_view_columns: dict[str, frozenset[str]] = {}
        for view in sorted(CHATBI_VIEWS):
            dm_view_columns[view] = _table_columns(conn_probe, view)
        dim_display = _load_dim_display(conn_probe)
        # D0 Task 5：视图存在还不够 —— 定义必须还是发布时那一版。
        view_problems = verify_published_views(conn_probe)
        # 外部连接：用发布快照里的对象指纹（DDL + 字段）比对现场结构。
        if hasattr(conn_probe, "asset_fingerprint_drift"):
            source_drift = conn_probe.asset_fingerprint_drift(set(CHATBI_VIEWS))
        # T40 补：分层表「有列但没数据」要当场发现，而不是等结果为空才发现。
        empty_layer_tables = _probe_layer_population(conn_probe, database_path)
    finally:
        conn_probe.close()
    compile_started = time.perf_counter()
    if not view_problems:
        check_query_capabilities(spec, ctx, database_path, catalog)
    aggregate_routes = _usable_aggregate_routes(validated, dm_view_columns, database_path)
    queries = compile_query(
        validated,
        fact_columns=dm_view_columns,
        dim_display=dim_display,
        aggregate_routes=aggregate_routes,
    )
    _record_sql_compile(ctx, (time.perf_counter() - compile_started) * 1000.0)

    # T36: 下钻查询与主查询同 WHERE —— 复用同一份编译结果，
    # 保证「主查询看不到的，下钻也看不到」。D0 起只读 dm_cash；
    # 缺该视图时主查询照常、下钻显式受限（不回退物理表、不静默）。
    record_ref_query: CompiledQuery | None
    extra_limitations: tuple[str, ...] = ()
    try:
        record_ref_query = compile_record_ref_query(
            validated, fact_columns=dm_view_columns, dim_display=dim_display
        )
    except CompileError as exc:
        if exc.code != "DM_UNAVAILABLE":
            raise
        record_ref_query = None
        extra_limitations = (
            f"缺 DM 视图 {DM_CASH_VIEW}，单据下钻不可用"
            "（DM_UNAVAILABLE，不回退物理表）",
        )

    # D0 Task 5：只对本次真正要读的视图做指纹门禁。
    # 改写过的视图可能换掉口径、放宽 region 过滤 —— 那比缺视图更危险，
    # 所以宁可失败关闭，也不拿一份「看起来还是那个名字」的数据出数。
    used_views = {table for query in queries for table in query.allowed_tables}
    if record_ref_query is not None:
        used_views |= set(record_ref_query.allowed_tables)
    drift = {
        v: reason
        for v, reason in {**view_problems, **source_drift}.items()
        if v in used_views
    }
    if drift:
        raise ExecutionError(
            "DM_VIEW_DRIFT",
            "已发布 DM 视图定义与现场不一致: "
            + "；".join(f"{v}（{reason}）" for v, reason in sorted(drift.items()))
            + "。拒绝执行 —— 视图被改写可能更换口径或放宽授权范围。",
        )

    check_query_capabilities(spec, ctx, database_path, catalog)

    metric_names = {
        mid: catalog.get(mid).name
        for mid in validated.metric_ids
        if mid in catalog.metrics
    }
    # Truthful summary: scopes are enforced via the configured scope column.
    if validated.scope_denied:
        scope_summary = "无匹配的数据范围规则（已在 SQL 中 fail closed）"
    elif validated.scope_conditions:
        scope_summary = " OR ".join(
            "(" + " AND ".join(
                f"{column} IN [{', '.join(values)}]" for column, values in group
            ) + ")"
            for group in validated.scope_conditions
        ) + " (enforced in SQL)"
    else:
        scope_summary = "全部地区（CN-ALL 全局范围）"

    return execute_queries(
        queries,
        ctx,
        database_path=database_path,
        empty_layer_tables=tuple(empty_layer_tables),
        dataset_id=dataset_id,
        catalog_version=validated.catalog_version,
        period_or_as_of=validated.period or {"as_of": validated.as_of},
        scope_summary=scope_summary,
        metric_names=metric_names,
        requested_metric_ids=validated.metric_ids,
        catalog=catalog,
        record_ref_query=record_ref_query,
        dim_display=dim_display,
        extra_limitations=extra_limitations,
        source_routes=_route_summary(queries, aggregate_routes),
    )


def _usable_aggregate_routes(
    spec: "ValidatedSpec",
    fact_columns: dict[str, frozenset[str]],
    database_path: Path | str,
) -> dict[str, dict[str, str]]:
    """Resolve aggregate routes that are safe to use for this query.

    A route is only returned when the aggregate view exists, the watermark is not
    behind the wide view, and the metric/dimension pair is declared. Anything else
    silently falls back to the wide table so an old dataset keeps working.
    """
    from .catalog import ACTIVE_AGGREGATES

    aggregates = ACTIVE_AGGREGATES.get()
    if not aggregates:
        return {}
    view = "dm_cash_daily"
    declaration = aggregates.get(view) if isinstance(aggregates, dict) else None
    if not isinstance(declaration, dict):
        return {}
    if view not in fact_columns:
        return {}
    if not _aggregate_is_fresh(database_path, view):
        return {}
    if not set(spec.group_by) <= set(declaration.get("dimensions") or ()):
        return {}
    metrics = declaration.get("metrics") or {}
    routes: dict[str, dict[str, str]] = {}
    for mid in spec.metric_ids:
        definition = metrics.get(mid)
        if not isinstance(definition, dict):
            continue
        column = str(definition.get("column") or "")
        if not column:
            continue
        routes[mid] = {"view": view, "column": column}
    return routes


def _route_summary(
    queries: list[CompiledQuery],
    aggregate_routes: dict[str, dict[str, str]],
) -> list[dict[str, str]]:
    """Report which view actually served each metric (aggregate vs wide table)."""
    routes: list[dict[str, str]] = []
    for query in queries:
        view = query.allowed_tables[0] if query.allowed_tables else ""
        for metric_id in query.metric_ids:
            route = aggregate_routes.get(metric_id)
            hit = bool(route) and view == route.get("view")
            routes.append({
                "metric_id": metric_id,
                "view": view,
                "status": "hit" if hit else "fallback",
            })
    return routes


def _aggregate_is_fresh(database_path: Path | str, view: str) -> bool:
    """An aggregate must not be coarser than the wide table it summarizes."""
    from .compiler import DM_CASH_VIEW

    try:
        conn = _open_readonly(Path(database_path))
    except Exception:  # noqa: BLE001
        return False
    try:
        aggregate_max = conn.execute(f"SELECT MAX(business_date) FROM {view}").fetchone()[0]
        wide_max = conn.execute(f"SELECT MAX({_WIDE_DATE_COL}) FROM {DM_CASH_VIEW}").fetchone()[0]
    except Exception:  # noqa: BLE001
        return False
    finally:
        conn.close()
    return aggregate_max is not None and (wide_max is None or str(aggregate_max) >= str(wide_max))


_WIDE_DATE_COL = "attributed_date"


def _record_sql_compile(ctx: RequestContext, milliseconds: float) -> None:
    """Report SQL compilation latency to the turn collector (if any)."""
    collector = getattr(ctx, "metrics", None)
    if collector is None:
        return
    try:
        collector.record_sql_compile(duration_ms=milliseconds, trace_id=ctx.trace_id)
    except Exception:  # noqa: BLE001 — instrumentation must never break a query
        pass


def _record_sql_exec(ctx: RequestContext, milliseconds: float) -> None:
    """Report SQL execution latency to the turn collector (if any)."""
    collector = getattr(ctx, "metrics", None)
    if collector is None:
        return
    try:
        collector.record_sql_exec(duration_ms=milliseconds, trace_id=ctx.trace_id)
    except Exception:  # noqa: BLE001 — instrumentation must never break a query
        pass


__all__ = [
    "ExecutionError",
    "execute_queries",
    "query_metrics",
    "cents_to_yuan",
    "CompiledQuery",
]
