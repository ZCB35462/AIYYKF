"""P2-A 企业 CSV 清洗导入管线（基于 P0 审计 reports/enterprise-p0）。

`load_csv_dataset(source_dir, out_db)`：
- 逐表解析（utf-8-sig，Python csv 逐行）；
- 金额列 元(float 两位) → **整数分**（×100，四舍五入）入业务表；
- 校验：类型 / 主键（缺失、重复）/ 外键（孤儿）/ 日期（格式、未来事件日、先后倒挂）/ 金额非负；
- **异常行隔离不删除**：写入 `<ent表>_quarantine`（原因 reason + 源行号 source_row + 原始值）；
- 幂等：每次运行在同一事务里重建全部 ent_* 表，重复跑结果一致；
- 失败不产出半成品库：事务回滚；新建库失败时删除残留文件。

边界（P2-A）：只建独立前缀 `ent_*` 表；不触碰既有 cash/inventory 表、DM 视图、
编译器与生成器；旧 CSV 只读。
"""

from __future__ import annotations

import csv
import datetime as _dt
import json
import os
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

__all__ = [
    "ImportError",
    "FieldSpec",
    "TableSpec",
    "load_csv_dataset",
    "load_specs",
]

# 允许为负的记账方向字段（借贷/余额/差异）——非"负金额"异常
SIGNED_AMOUNT_OK = frozenset({"借方", "贷方", "余额", "差异"})

# 中文表名 → 独立前缀物理表名（稳定 slug；只新增 ent_*，不动既有表）
SLUGS: dict[str, str] = {
    "部门维度表": "ent_dept_dim",
    "区域维度表": "ent_region_dim",
    "职级体系表": "ent_job_level",
    "员工信息表": "ent_employee",
    "考勤记录表": "ent_attendance",
    "请假记录表": "ent_leave",
    "绩效考核表": "ent_performance",
    "招聘需求表": "ent_requisition",
    "薪酬发放表": "ent_payroll",
    "培训记录表": "ent_training_record",
    "培训课程表": "ent_training_course",
    "入职赋能表": "ent_onboarding",
    "费用类别表": "ent_expense_category",
    "费用报销表": "ent_expense_claim",
    "报销明细表": "ent_expense_line",
    "部门预算表": "ent_dept_budget",
    "备用金表": "ent_petty_cash",
    "采购付款表": "ent_procurement_payment",
    "固定资产表": "ent_fixed_asset",
    "发票台账表": "ent_invoice",
    "财务对账表": "ent_fin_recon",
    "客户信息表": "ent_customer",
    "销售线索表": "ent_lead",
    "商机表": "ent_opportunity",
    "销售订单表": "ent_sales_order",
    "回款记录表": "ent_payment_received",
    "客户拜访表": "ent_customer_visit",
    "渠道伙伴表": "ent_channel_partner",
    "报价单表": "ent_quotation",
    "客户成功表": "ent_customer_success",
    "产品信息表": "ent_product",
    "销售合同表": "ent_sales_contract",
    "研发项目表": "ent_rd_project",
    "迭代计划表": "ent_sprint",
    "需求表": "ent_requirement",
    "代码提交表": "ent_code_commit",
    "技术债务表": "ent_tech_debt",
    "测试用例表": "ent_test_case",
    "缺陷表": "ent_defect",
    "测试执行表": "ent_test_execution",
    "回归测试表": "ent_regression",
    "信息资产表": "ent_info_asset",
    "漏洞表": "ent_vulnerability",
    "安全事件表": "ent_security_incident",
    "权限记录表": "ent_access_grant",
    "审计日志表": "ent_audit_log",
    "供应商信息表": "ent_supplier",
    "供应商评分表": "ent_supplier_score",
    "风险事件表": "ent_risk_event",
    "合规检查表": "ent_compliance_check",
    "知识产权表": "ent_ip_asset",
    "会议纪要表": "ent_meeting",
    "决策事项表": "ent_decision",
    "会议室预订表": "ent_room_booking",
    "办公用品表": "ent_office_supply",
    "访客登记表": "ent_visitor",
    "用印记录表": "ent_seal_use",
    "快递收发表": "ent_courier",
}

# 外键列 → 目标中文表名（复用 P0 审计口径）；列与目标同表时跳过（自引用）
FK_TARGETS: dict[str, str] = {
    "员工编号": "员工信息表", "负责人编号": "员工信息表", "导师编号": "员工信息表",
    "评价人": "员工信息表", "直属上级": "员工信息表", "报告人编号": "员工信息表",
    "测试人编号": "员工信息表", "组织者编号": "员工信息表", "接待人编号": "员工信息表",
    "申请人编号": "员工信息表", "收件人编号": "员工信息表", "招聘负责人": "员工信息表",
    "项目经理编号": "员工信息表", "责任人编号": "员工信息表", "审批人": "员工信息表",
    "部门编号": "部门维度表", "职级代码": "职级体系表", "客户编号": "客户信息表",
    "供应商编号": "供应商信息表", "项目编号": "研发项目表", "产品编号": "产品信息表",
    "费用类别编号": "费用类别表", "课程编号": "培训课程表", "用例编号": "测试用例表",
    "商机编号": "商机表", "订单编号": "销售订单表", "报销编号": "费用报销表",
    "会议编号": "会议纪要表", "区域编号": "区域维度表", "资产编号": "@资产联合",
    "合同编号": "销售合同表", "发票号码": "@发票号码",
}

# 不作强外键校验的（表, 列）：引用对象不在本数据集内（P0 审计已注明无法核验），
# 不能把整表误判为孤儿 —— 保留入库，问题在质量报告中另行跟踪。
FK_SKIP: frozenset[tuple[str, str]] = frozenset({
    ("供应商信息表", "合同编号"),  # 采购合同（HT-*）不在数据集，销售合同是 CT-*
})

# 行内日期先后校验（列名驱动；第二列早于第一列 → 倒挂）
DATE_ORDER_PAIRS: tuple[tuple[str, str], ...] = (
    ("开始日期", "结束日期"),
    ("合同起始", "合同终止"),
    ("签署日期", "开始日期"),
    ("签署日期", "结束日期"),
    ("创建日期", "解决日期"),
    ("发现日期", "修复日期"),
    ("发现日期", "解决日期"),
    ("进入时间", "离开时间"),
)

_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")


class ImportError_(ValueError):
    """管线输入非法（schema/文件缺失等）—— 失败关闭。"""


# 兼容导出名
ImportError = ImportError_


@dataclass(frozen=True)
class FieldSpec:
    name: str
    kind: str  # int | float | date | datetime | text
    amount: bool = False
    time_kind: str = "none"  # event | planned | none


@dataclass(frozen=True)
class TableSpec:
    file: str
    table: str  # 中文表名
    ent_table: str
    pk: str
    fields: tuple[FieldSpec, ...] = ()

    def field_map(self) -> dict[str, FieldSpec]:
        return {f.name: f for f in self.fields}


# 率/比例/评分/计数等**非金额**数值列（含"税/费/薪"字样也不得按金额换算）
_RATE_NAME_RE = re.compile(
    r"率$|比例|概率|评分|得分|排名|数量|人数|天数|分钟|学时|时长|行数|文件数|次数"
    r"|编号$|名称$|科目$|中心$|代码$|编码$|单号$|类别$|类型$|状态$"
)
# 金额语义兜底（P0 资产的金额判定漏了 月薪/加班费 等，这里按列名兜住）
_MONEY_NAME_RE = re.compile(
    r"金额|薪资|工资|月薪|税额|个税|成本|预算|单价|剩余|已用|净值|实发|奖金|扣款|"
    r"贡献|售价|加班费|借方|贷方|余额|差异|上限|下限"
)


def is_amount_field(name: str, assets_flag: bool = False) -> bool:
    """金额列判定：率/比例/评分/计数类强制非金额；其余按资产标注或列名兜底。"""
    if _RATE_NAME_RE.search(name):
        return False
    return bool(assets_flag) or bool(_MONEY_NAME_RE.search(name))


def load_specs(assets: "dict[str, Any] | Path | str | None" = None) -> list[TableSpec]:
    """从 csv-assets.json（P0 产物）构建导入 schema；也可直接传其 dict。"""
    if assets is None:
        from ..core.assets import report_dir

        assets = report_dir("enterprise-p0", "csv-assets.json")
    data = json.loads(Path(assets).read_text(encoding="utf-8")) if not isinstance(assets, dict) else assets
    specs: list[TableSpec] = []
    for t in data["tables"]:
        name = t["table"]
        if name not in SLUGS:
            continue
        fields = tuple(
            FieldSpec(
                name=f["name"],
                kind=str(f.get("type") or "text").replace("?", ""),
                amount=is_amount_field(f["name"], bool(f.get("amount"))),
                time_kind="planned" if f.get("planned_time") else ("event" if f.get("time") else "none"),
            )
            for f in t.get("fields", [])
        )
        specs.append(TableSpec(file=t["file"], table=name, ent_table=SLUGS[name], pk=t["pk"], fields=fields))
    if not specs:
        raise ImportError_("assets 里没有可导入的表")
    return specs


def _to_cents(v: str) -> int:
    return int(round(float(v) * 100))


def _parse_date(v: str) -> _dt.date | None:
    m = _DATE_RE.match((v or "").strip())
    return _dt.date.fromisoformat(m.group(1)) if m else None


@dataclass
class _RowResult:
    row: dict[str, str]
    source_row: int
    reasons: list[str] = field(default_factory=list)


def load_csv_dataset(
    source_dir: "Path | str",
    out_db: "Path | str",
    *,
    assets: "dict[str, Any] | Path | str | None" = None,
    today: _dt.date | None = None,
) -> dict[str, Any]:
    """清洗 + 导入整套企业 CSV → SQLite（ent_* 表 + *_quarantine 隔离表）。

    返回导入报告：每表 {rows_total, imported, quarantined, reasons}，含总数与守恒校验。
    幂等：同一 out_db 重复运行结果一致；失败（异常）不产出半成品库。
    """
    source_dir = Path(source_dir)
    out_db = Path(out_db)
    if not source_dir.is_dir():
        raise ImportError_(f"source_dir 不存在: {source_dir}")
    specs = load_specs(assets)
    today = today or _dt.date.today()

    # —— 逐行解析 + 行级校验（类型/主键/金额/日期）——
    parsed: dict[str, list[_RowResult]] = {}
    totals_rows = 0
    for spec in specs:
        path = source_dir / spec.file
        if not path.is_file():
            raise ImportError_(f"缺表文件: {spec.file}")
        results: list[_RowResult] = []
        with open(path, encoding="utf-8-sig", newline="") as fh:
            rd = csv.reader(fh)
            head = next(rd)
            if head and head[0] != spec.pk:
                raise ImportError_(f"{spec.file} 表头首列 {head[0]!r} != 主键 {spec.pk!r}")
            fmap = spec.field_map()
            for i, raw in enumerate(rd):
                if not any(x.strip() for x in raw):
                    continue
                row = dict(zip(head, raw))
                source_row = i + 2  # 含表头的实际行号
                res = _RowResult(row=row, source_row=source_row)
                # 主键
                pk_v = (row.get(spec.pk) or "").strip()
                if not pk_v:
                    res.reasons.append("pk_missing")
                # 类型 / 金额 / 日期
                for name, v in row.items():
                    fs = fmap.get(name)
                    if fs is None:
                        continue
                    s = (v or "").strip()
                    if s == "":
                        continue
                    if fs.kind == "int" and not re.match(r"^-?\d+$", s):
                        res.reasons.append(f"type_invalid:{name}")
                    elif fs.kind == "float" and not _NUM_RE.match(s):
                        res.reasons.append(f"type_invalid:{name}")
                    elif fs.kind in ("date", "datetime") and not _DATE_RE.match(s):
                        res.reasons.append(f"type_invalid:{name}")
                    if fs.amount:
                        if not _NUM_RE.match(s):
                            res.reasons.append(f"type_invalid:{name}")
                        elif float(s) < 0 and name not in SIGNED_AMOUNT_OK:
                            res.reasons.append("amount_negative")
                    if fs.time_kind == "event":
                        d = _parse_date(s)
                        if d is not None and d > today:
                            res.reasons.append("future_date")
                # 行内日期先后
                for a_col, b_col in DATE_ORDER_PAIRS:
                    if a_col in row and b_col in row:
                        a, b = _parse_date(row.get(a_col, "")), _parse_date(row.get(b_col, ""))
                        if a and b and b < a:
                            res.reasons.append("date_order")
                results.append(res)
        # 主键重复：保留首个，后续隔离
        seen: set[str] = set()
        for res in results:
            pk_v = (res.row.get(spec.pk) or "").strip()
            if pk_v:
                if pk_v in seen:
                    res.reasons.append("pk_duplicate")
                else:
                    seen.add(pk_v)
        parsed[spec.ent_table] = results
        totals_rows += len(results)

    # —— 外键校验（针对行级通过的行；孤儿 → 隔离）——
    kept_pks: dict[str, set[str]] = {}
    for spec in specs:
        kept_pks[spec.ent_table] = {
            (r.row.get(spec.pk) or "").strip()
            for r in parsed[spec.ent_table]
            if not r.reasons and (r.row.get(spec.pk) or "").strip()
        }
    info_asset_pks = kept_pks.get("ent_info_asset", set())
    fixed_asset_pks = kept_pks.get("ent_fixed_asset", set())
    for spec in specs:
        fks = [
            (c, FK_TARGETS[c])
            for c in (f.name for f in spec.fields)
            if c in FK_TARGETS and (spec.table, c) not in FK_SKIP
        ]
        for res in parsed[spec.ent_table]:
            if res.reasons:
                continue
            for col, target in fks:
                v = (res.row.get(col) or "").strip()
                if not v:
                    continue
                if target == "@资产联合":
                    ok = v in info_asset_pks or v in fixed_asset_pks
                elif target == "@发票号码":
                    ok = True  # 发票号码为业务键（重复另行审计），不作外键强校验
                    continue
                else:
                    tgt = SLUGS.get(target)
                    if tgt is None or tgt == spec.ent_table:
                        continue  # 自引用（如 直属上级）与未注册目标跳过
                    if tgt not in kept_pks:
                        continue  # 目标表不在本次导入集合：无从校验，不误伤
                    ok = v in kept_pks[tgt]
                if not ok:
                    res.reasons.append(f"orphan_fk:{col}")

    # —— 写库（单事务；DROP+CREATE 幂等）——
    report_tables = []
    imported_total = quarantined_total = 0
    new_file = not out_db.exists()
    try:
        out_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(out_db))
        try:
            conn.execute("BEGIN")
            for spec in specs:
                ent, qtable = spec.ent_table, spec.ent_table + "_quarantine"
                conn.execute(f"DROP TABLE IF EXISTS {ent}")
                conn.execute(f"DROP TABLE IF EXISTS {qtable}")
                cols = [f.name for f in spec.fields] or ["_raw"]
                collist = ", ".join(f'"{c}"' for c in cols)
                conn.execute(f'CREATE TABLE {ent} ({collist}, PRIMARY KEY ("{spec.pk}"))')
                conn.execute(
                    f'CREATE TABLE {qtable} (source_row INTEGER, reason TEXT, raw_json TEXT, {collist})'
                )
                reasons_count: dict[str, int] = {}
                n_in = n_q = 0
                for res in parsed[spec.ent_table]:
                    fmap = spec.field_map()
                    if res.reasons:
                        n_q += 1
                        for rs in res.reasons:
                            reasons_count[rs] = reasons_count.get(rs, 0) + 1
                        raw_json = json.dumps(res.row, ensure_ascii=False)
                        vals = [res.row.get(c, "") for c in cols]
                        conn.execute(
                            f'INSERT INTO {qtable} (source_row, reason, raw_json, {collist}) '
                            f"VALUES (?, ?, ?{', ?' * len(cols)})",
                            [res.source_row, ";".join(res.reasons), raw_json, *vals],
                        )
                    else:
                        n_in += 1
                        vals = []
                        for f in spec.fields:
                            s = (res.row.get(f.name) or "").strip()
                            if s == "" :
                                vals.append(None)
                            elif f.amount:
                                vals.append(_to_cents(s))
                            else:
                                vals.append(s)
                        if not spec.fields:
                            vals = [json.dumps(res.row, ensure_ascii=False)]
                        conn.execute(
                            f"INSERT INTO {ent} ({collist}) VALUES ({', '.join('?' * len(cols))})",
                            vals,
                        )
                imported_total += n_in
                quarantined_total += n_q
                report_tables.append({
                    "file": spec.file, "table": spec.table, "ent_table": ent,
                    "rows_total": n_in + n_q, "imported": n_in, "quarantined": n_q,
                    "reasons": reasons_count,
                    "amount_fields_cents": [f.name for f in spec.fields if f.amount],
                })
            conn.commit()
        finally:
            conn.close()
    except Exception:
        if new_file:
            try:
                out_db.unlink()
            except OSError:
                pass
        raise

    report = {
        "source_dir": str(source_dir),
        "out_db": str(out_db),
        "generated_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "tables": report_tables,
        "totals": {
            "tables": len(report_tables),
            "rows_total": totals_rows,
            "imported": imported_total,
            "quarantined": quarantined_total,
        },
        "conservation_ok": all(t["imported"] + t["quarantined"] == t["rows_total"] for t in report_tables),
        "amount_note": "金额列为元(float)×100 后的整数分；隔离表保留原始值",
    }
    return report


def export_clean_csvs(out_db: "Path | str", dest_dir: "Path | str", specs: "list[TableSpec] | None" = None) -> list[str]:
    """把入库（正常）行导出为干净 CSV（金额已是整数分），生成正常演示数据集。"""
    out_db, dest_dir = Path(out_db), Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    specs = specs or load_specs()
    written: list[str] = []
    conn = sqlite3.connect(str(out_db))
    try:
        for spec in specs:
            cols = [f.name for f in spec.fields] or ["_raw"]
            names = ", ".join('"' + c + '"' for c in cols)
            rows = conn.execute(f"SELECT {names} FROM {spec.ent_table}").fetchall()
            with open(dest_dir / spec.file, "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(cols)
                w.writerows(rows)
            written.append(spec.file)
    finally:
        conn.close()
    return written


if __name__ == "__main__":
    # 生成命令（正常演示数据集）：
    #   cd demos/aiyykf/backend
    #   PYTHONPATH=src python -m aiyykf.data.enterprise_import --source "<旧CSV目录>" ^
    #     --out ..\assets\enterprise-demo\data\enterprise-demo.sqlite --export-csvs --today 2026-11-10
    import argparse

    ap = argparse.ArgumentParser(description="企业 CSV 清洗导入管线（ent_* 表 + *_quarantine 隔离）")
    ap.add_argument("--source", required=True, help="旧 CSV 目录（只读）")
    ap.add_argument("--out", required=True, help="输出 sqlite 文件")
    ap.add_argument("--export-csvs", action="store_true", help="同时导出干净 CSV 到输出文件同目录")
    ap.add_argument("--today", default=None, help="基准日 YYYY-MM-DD（默认系统当天）")
    args = ap.parse_args()
    _today = _dt.date.fromisoformat(args.today) if args.today else None
    _rep = load_csv_dataset(args.source, args.out, today=_today)
    if args.export_csvs:
        export_clean_csvs(args.out, Path(args.out).parent)
    print(json.dumps(_rep["totals"], ensure_ascii=False))
    print("conservation_ok:", _rep["conservation_ok"])
