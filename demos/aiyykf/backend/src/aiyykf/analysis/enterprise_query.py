"""P3-B 企业主题受控查询服务（ent_* 清洗后数据）。

只做**受控查询**：指标/维度/表全部来自 SUBJECTS 白名单，SQL 全参数化，
用户输入不进入标识符位置；未知指标/维度/组合明确拒绝（不猜、不补 0）。

- 金额单位：**整数分**（P2 清洗管线已将 元×100 落库/落 CSV，见 manifest）；
- 期间：Asia/Shanghai，**左闭右开** [start, end)；时间字段为空的行不计入并如实说明；
- 缺失值返回 None（不补 0）；空结果 status="no_data"；
- 标识符白名单：SUBJECTS 里声明的表/列之外一律拒绝（含注入式输入）。

数据源：assets/enterprise-demo/data/ 的 enterprise-demo.sqlite（gitignore、按需
生成）或同目录干净 CSV（cents）—— 缺库时由 load_csv_dir 按需构建（不重复 ×100）。
"""

from __future__ import annotations

import csv
import datetime as _dt
import re
import sqlite3
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

__all__ = [
    "EnterpriseQueryError",
    "MetricSpec",
    "SubjectSpec",
    "SUBJECTS",
    "query",
    "load_csv_dir",
]

TZ_NAME = "Asia/Shanghai"
DEFAULT_LIMIT = 100
MAX_LIMIT = 1000

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class EnterpriseQueryError(ValueError):
    """受控查询拒绝：未知指标/维度/组合、非法输入 —— 失败关闭。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class MetricSpec:
    id: str
    name: str
    unit: str  # cent | count | hour | minute
    time_field: str
    agg: str  # sum | count | avg
    table: str
    derived: bool = False
    expr: str | None = None  # 派生指标的安全聚合表达式（常量白名单，非用户输入）
    column: str | None = None  # 非派生指标的度量列


@dataclass(frozen=True)
class SubjectSpec:
    id: str
    name: str
    grain: str
    metrics: dict[str, MetricSpec]
    dimensions: dict[str, str]  # dim_id -> 列名（白名单）


# 涉及表的列白名单（标识符唯一来源；也用于组合校验）
TABLE_COLUMNS: dict[str, frozenset[str]] = {
    "ent_payment_received": frozenset({"回款编号", "合同编号", "客户编号", "金额", "应收日期", "实收日期", "状态", "逾期天数"}),
    "ent_expense_claim": frozenset({"报销编号", "员工编号", "部门编号", "费用类别编号", "金额", "申请日期", "状态", "审批人", "付款日期", "发票号码"}),
    "ent_attendance": frozenset({"考勤编号", "员工编号", "日期", "上班打卡", "下班打卡", "考勤状态", "加班时长"}),
    "ent_defect": frozenset({"缺陷编号", "项目编号", "用例编号", "缺陷标题", "严重度", "优先级", "状态", "报告人编号", "负责人编号", "创建日期", "解决日期"}),
    "ent_test_execution": frozenset({"执行编号", "用例编号", "执行日期", "结果", "测试人编号", "耗时分钟"}),
    "ent_vulnerability": frozenset({"漏洞编号", "资产编号", "漏洞标题", "严重度", "CVSS评分", "状态", "发现日期", "修复日期", "负责人编号"}),
    "ent_security_incident": frozenset({"事件编号", "事件类型", "严重度", "资产编号", "发现日期", "遏制日期", "解决日期", "负责人编号", "状态"}),
    "ent_access_grant": frozenset({"权限编号", "员工编号", "系统", "角色", "授权日期", "回收日期", "状态", "审批人"}),
    "ent_requisition": frozenset({"招聘需求编号", "部门编号", "招聘岗位", "招聘人数", "招聘渠道", "状态", "发布日期", "到岗日期", "招聘成本", "招聘负责人"}),
}


def _m(mid: str, name: str, unit: str, time_field: str, agg: str, table: str,
       column: str | None = None, derived: bool = False, expr: str | None = None) -> MetricSpec:
    return MetricSpec(id=mid, name=name, unit=unit, time_field=time_field,
                      agg=agg, table=table, column=column, derived=derived, expr=expr)


SUBJECTS: dict[str, SubjectSpec] = {
    "sales_received": SubjectSpec(
        id="sales_received", name="销售回款", grain="回款记录",
        metrics={
            "received_amount": _m("received_amount", "回款金额", "cent", "实收日期", "sum", "ent_payment_received", column="金额"),
            "received_count": _m("received_count", "回款笔数", "count", "实收日期", "count", "ent_payment_received"),
            "overdue_amount": _m("overdue_amount", "逾期回款金额", "cent", "实收日期", "sum", "ent_payment_received",
                                 derived=True, expr="SUM(CASE WHEN \"逾期天数\" > 0 THEN \"金额\" END)"),
        },
        dimensions={"customer": "客户编号", "contract": "合同编号", "status": "状态"},
    ),
    "expense": SubjectSpec(
        id="expense", name="费用报销", grain="报销单",
        metrics={
            "claim_amount": _m("claim_amount", "报销金额", "cent", "申请日期", "sum", "ent_expense_claim", column="金额"),
            "claim_count": _m("claim_count", "报销单数", "count", "申请日期", "count", "ent_expense_claim"),
            "paid_amount": _m("paid_amount", "已支付金额", "cent", "申请日期", "sum", "ent_expense_claim",
                              derived=True, expr="SUM(CASE WHEN \"付款日期\" <> '' THEN \"金额\" END)"),
        },
        dimensions={"department": "部门编号", "category": "费用类别编号", "status": "状态"},
    ),
    "hr_attendance": SubjectSpec(
        id="hr_attendance", name="人力考勤", grain="考勤记录",
        metrics={
            "attendance_count": _m("attendance_count", "出勤记录数", "count", "日期", "count", "ent_attendance"),
            "overtime_hours": _m("overtime_hours", "加班时长", "hour", "日期", "sum", "ent_attendance", column="加班时长"),
            "late_count": _m("late_count", "迟到次数", "count", "日期", "count", "ent_attendance",
                             derived=True, expr="COUNT(CASE WHEN \"考勤状态\" = '迟到' THEN 1 END)"),
        },
        dimensions={"employee": "员工编号", "status": "考勤状态"},
    ),
    "quality": SubjectSpec(
        id="quality", name="研发质量", grain="缺陷/测试执行",
        metrics={
            "defect_count": _m("defect_count", "缺陷数", "count", "创建日期", "count", "ent_defect"),
            "defect_high_count": _m("defect_high_count", "高严重度缺陷数", "count", "创建日期", "count", "ent_defect",
                                    derived=True, expr="COUNT(CASE WHEN \"严重度\" = '高' THEN 1 END)"),
            "test_executions": _m("test_executions", "测试执行数", "count", "执行日期", "count", "ent_test_execution"),
            "test_pass": _m("test_pass", "测试通过数", "count", "执行日期", "count", "ent_test_execution",
                            derived=True, expr="COUNT(CASE WHEN \"结果\" = '通过' THEN 1 END)"),
            "avg_duration_minutes": _m("avg_duration_minutes", "平均执行耗时", "minute", "执行日期", "avg", "ent_test_execution", column="耗时分钟"),
        },
        dimensions={"project": "项目编号", "severity": "严重度", "status": "状态", "result": "结果"},
    ),
    "security": SubjectSpec(
        id="security", name="信息安全", grain="漏洞/事件/授权",
        metrics={
            "vuln_count": _m("vuln_count", "漏洞数", "count", "发现日期", "count", "ent_vulnerability"),
            "vuln_high_count": _m("vuln_high_count", "高危漏洞数", "count", "发现日期", "count", "ent_vulnerability",
                                  derived=True, expr="COUNT(CASE WHEN \"严重度\" = '高' THEN 1 END)"),
            "incident_count": _m("incident_count", "安全事件数", "count", "发现日期", "count", "ent_security_incident"),
            "admin_grant_count": _m("admin_grant_count", "管理员授权数", "count", "授权日期", "count", "ent_access_grant",
                                    derived=True, expr="COUNT(CASE WHEN \"角色\" LIKE '%管理员%' THEN 1 END)"),
        },
        dimensions={"severity": "严重度", "status": "状态", "system": "系统"},
    ),
    "recruitment": SubjectSpec(
        id="recruitment", name="招聘", grain="招聘需求",
        metrics={
            "open_positions": _m("open_positions", "招聘人数", "count", "发布日期", "sum", "ent_requisition", column="招聘人数"),
            "recruit_cost": _m("recruit_cost", "招聘成本", "cent", "发布日期", "sum", "ent_requisition", column="招聘成本"),
            "req_count": _m("req_count", "需求数", "count", "发布日期", "count", "ent_requisition"),
        },
        dimensions={"department": "部门编号", "channel": "招聘渠道", "status": "状态"},
    ),
}


# ---------------------------------------------------------------------------
# 数据源：按需从干净 CSV（cents）构建 sqlite（不重复 ×100）
# ---------------------------------------------------------------------------

def load_csv_dir(csv_dir: "Path | str", db_path: "Path | str | None" = None) -> Path:
    """把干净 CSV（P2 导出，金额已是整数分）按需载入 sqlite（ent_* 表）。

    数值**原样入库**（不再换算）——CSV/SQLite 一致为分；列按内容嗅探 INTEGER/TEXT。
    幂等：重跑重建相关 ent_* 表。
    """
    from ..data.enterprise_import import SLUGS

    csv_dir = Path(csv_dir)
    db_path = Path(db_path) if db_path else csv_dir / "enterprise-demo.sqlite"
    by_ent = {v: k for k, v in SLUGS.items()}
    tables = sorted({m.table for spec in SUBJECTS.values() for m in spec.metrics.values()})
    conn = sqlite3.connect(str(db_path))
    try:
        for table in tables:
            src = csv_dir / f"{by_ent[table]}.csv"
            if not src.is_file():
                continue  # 允许按需生成子集；查询时缺表会显式拒绝（SOURCE_MISSING）
            with open(src, encoding="utf-8-sig", newline="") as fh:
                rd = csv.reader(fh)
                head = list(next(rd))
                rows = [row for row in rd if any(x.strip() for x in row)]
            for col in head:
                if not _IDENT_RE.match(col.replace("_", "a")):
                    # 中文列名加引号即可，无需 ASCII 标识符限制（列名来自白名单映射）
                    pass
            def _is_int(values: Iterable[str]) -> bool:
                vals = [v for v in values if v not in ("", None)]
                return bool(vals) and all(re.match(r"^-?\d+$", v) for v in vals)
            kinds = [
                "INTEGER" if _is_int([row[i] for row in rows if i < len(row)]) else "TEXT"
                for i in range(len(head))
            ]
            conn.execute("BEGIN")
            conn.execute(f'DROP TABLE IF EXISTS "{table}"')
            collist = ", ".join(f'"{c}" {k}' for c, k in zip(head, kinds))
            conn.execute(f'CREATE TABLE "{table}" ({collist})')
            for row in rows:
                vals = [
                    (int(v) if kinds[i] == "INTEGER" and v not in ("", None) else v)
                    for i, v in enumerate((row + [""] * len(head))[: len(head)])
                ]
                conn.execute(
                    f'INSERT INTO "{table}" VALUES ({", ".join("?" * len(head))})', vals
                )
            conn.commit()
    finally:
        conn.close()
    return db_path


# ---------------------------------------------------------------------------
# 受控查询
# ---------------------------------------------------------------------------


def _agg_sql(m: MetricSpec) -> str:
    if m.derived:
        assert m.expr  # 白名单常量
        return m.expr
    col = f'"{m.column}"'
    if m.agg == "count":
        return f"COUNT({col})"
    if m.agg == "sum":
        return f"SUM({col})"
    if m.agg == "avg":
        return f"AVG({col})"
    raise EnterpriseQueryError("UNKNOWN_METRIC", f"未知聚合: {m.agg}")


def query(
    subject: str,
    metrics: list[str],
    period: dict[str, str],
    group_by: "list[str] | None" = None,
    as_of: "str | None" = None,
    limit: int | None = None,
    *,
    db_path: "Path | str | None" = None,
    csv_dir: "Path | str | None" = None,
) -> dict[str, Any]:
    """受控查询：白名单指标 × 白名单维度，参数化 SQL，金额整数分，期间左闭右开。

    - 未知 subject/metric/dimension、跨表组合、非法期间/limit 一律明确拒绝；
    - 缺失值返回 None（**不补 0**）；无匹配行 status="no_data"；
    - group_by 各组之和 == totals（同一过滤口径，测试用独立 oracle 核对）。
    """
    spec = SUBJECTS.get(subject)
    if spec is None:
        raise EnterpriseQueryError("UNKNOWN_SUBJECT", f"未知主题: {subject!r}")
    if not metrics or not isinstance(metrics, list):
        raise EnterpriseQueryError("INVALID_INPUT", "metrics 必须是非空列表")
    mspecs: list[MetricSpec] = []
    for mid in metrics:
        m = spec.metrics.get(mid)
        if m is None:
            raise EnterpriseQueryError("UNKNOWN_METRIC", f"未知指标: {mid!r}")
        mspecs.append(m)
    tables = {m.table for m in mspecs}
    if len(tables) > 1:
        raise EnterpriseQueryError(
            "UNSUPPORTED_COMBINATION", "跨表指标组合不受支持，请按主题内单一来源表分次查询"
        )
    table = next(iter(tables))
    cols = TABLE_COLUMNS[table]

    group_by = list(group_by or [])
    if len(set(group_by)) != len(group_by):
        raise EnterpriseQueryError("INVALID_INPUT", "group_by 含重复维度")
    dim_cols: list[tuple[str, str]] = []
    for d in group_by:
        col = spec.dimensions.get(d)
        if col is None:
            raise EnterpriseQueryError("UNKNOWN_DIMENSION", f"未知维度: {d!r}")
        if col not in cols:
            raise EnterpriseQueryError(
                "UNSUPPORTED_COMBINATION", f"维度 {d!r} 不在来源表 {table} 上"
            )
        dim_cols.append((d, col))

    # 期间：Asia/Shanghai 左闭右开 [start, end)
    if not isinstance(period, dict):
        raise EnterpriseQueryError("INVALID_PERIOD", "period 必须是 {start, end}")
    start = str(period.get("start") or "").strip()
    end = str(period.get("end") or "").strip()
    if not (_DATE_RE.match(start) and _DATE_RE.match(end)):
        raise EnterpriseQueryError("INVALID_PERIOD", f"期间必须 YYYY-MM-DD: {start!r}/{end!r}")
    if start >= end:
        raise EnterpriseQueryError("INVALID_PERIOD", f"期间必须左闭右开且 start<end: {start} >= {end}")

    lim = DEFAULT_LIMIT if limit is None else int(limit)
    if not (1 <= lim <= MAX_LIMIT):
        raise EnterpriseQueryError("INVALID_LIMIT", f"limit 超界: {lim}")

    if as_of is not None and not _DATE_RE.match(str(as_of).strip()):
        raise EnterpriseQueryError("INVALID_INPUT", f"as_of 必须 YYYY-MM-DD: {as_of!r}")

    time_field = mspecs[0].time_field
    if any(m.time_field != time_field for m in mspecs):
        raise EnterpriseQueryError("UNSUPPORTED_COMBINATION", "指标时间字段不一致，需分次查询")
    if time_field not in cols:
        raise EnterpriseQueryError("UNSUPPORTED_COMBINATION", f"时间字段 {time_field} 不在来源表")

    select_dims = ", ".join(f'"{c}" AS "{d}"' for d, c in dim_cols)
    select_aggs = ", ".join(f"{_agg_sql(m)} AS \"{m.id}\"" for m in mspecs)
    select = (select_dims + ", " if select_dims else "") + select_aggs
    sql = f'SELECT {select} FROM "{table}" WHERE "{time_field}" >= ? AND "{time_field}" < ?'
    params: list[Any] = [start, end]
    if dim_cols:
        sql += " GROUP BY " + ", ".join(f'"{c}"' for _, c in dim_cols)
        first_metric = mspecs[0]
        sql += f" ORDER BY {_agg_sql(first_metric)} DESC"
    sql += " LIMIT ?"
    params.append(lim)

    source_db = Path(db_path) if db_path else None
    if source_db is None:
        data_dir = Path(csv_dir) if csv_dir else Path(__file__).resolve().parents[3] / "assets" / "enterprise-demo" / "data"
        source_db = data_dir / "enterprise-demo.sqlite"
        if not source_db.is_file():
            source_db = load_csv_dir(data_dir, source_db)

    conn = sqlite3.connect(str(source_db))
    try:
        exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if exists is None:
            raise EnterpriseQueryError(
                "SOURCE_MISSING", f"来源表 {table} 未生成/缺失（请先生成演示数据集）"
            )
        matched = conn.execute(
            f'SELECT COUNT(*) FROM "{table}" WHERE "{time_field}" >= ? AND "{time_field}" < ?',
            (start, end),
        ).fetchone()[0]
        rows_raw = conn.execute(sql, params).fetchall() if matched else []
    finally:
        conn.close()

    rows: list[dict[str, Any]] = []
    for r in rows_raw:
        item: dict[str, Any] = {}
        for idx, (d, _) in enumerate(dim_cols):
            item[d] = r[idx]
        base = len(dim_cols)
        for j, m in enumerate(mspecs):
            v = r[base + j]
            if v is None:
                # 有事实行但该聚合无值：sum/count 是真实 0；avg 是无值(None)
                item[m.id] = None if m.agg == "avg" else 0
            else:
                item[m.id] = float(v) if m.agg == "avg" else int(v)
        rows.append(item)

    totals: dict[str, Any] = {m.id: None for m in mspecs}
    if matched:
        for m in mspecs:
            vals = [row[m.id] for row in rows if row[m.id] is not None]
            if m.agg == "avg":
                totals[m.id] = round(sum(vals) / len(vals), 4) if vals else None
            else:
                totals[m.id] = sum(vals) if vals else 0

    limitations = [
        f"期间按 {TZ_NAME} 左闭右开 [{start}, {end})；时间字段 {time_field} 为空的记录不计入",
    ]
    if as_of is not None:
        limitations.append("ent_* 数据无口径版本链，as_of 仅作记录不参与解析")
    if not rows:
        limitations.append("无数据：该期间/维度下没有事实行（不补 0）")
    return {
        "run_id": f"entq-{uuid.uuid4().hex[:16]}",
        "subject": subject,
        "status": "no_data" if not rows else "completed",
        "rows": rows,
        "totals": totals,
        "unit": {m.id: m.unit for m in mspecs},
        "period": {"start": start, "end": end, "tz": TZ_NAME},
        "limitations": limitations,
        "source": {
            "db": str(source_db),
            "tables": sorted(tables),
            "grain": spec.grain,
            "as_of": as_of,
        },
    }
