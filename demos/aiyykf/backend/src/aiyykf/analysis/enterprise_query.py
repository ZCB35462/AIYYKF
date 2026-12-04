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
    unit: str  # cent | count | hour | minute | day | score | ratio
    time_field: str | None
    agg: str  # sum | count | avg
    table: str
    derived: bool = False
    expr: str | None = None  # 派生指标的安全聚合表达式（常量白名单，非用户输入）
    column: str | None = None  # 非派生指标的度量列
    # 时间粒度：date=ISO 日期/时间（严格左闭右开）；month/year=标签粒度
    # （按触达整月/整年计入）；none=快照指标，不按期间过滤
    time_kind: str = "date"
    # P5-C：中文展示名（label）。缺省回落 name —— 不改 id/聚合口径/数值。
    label: str = ""

    def __post_init__(self) -> None:
        if not self.label:
            object.__setattr__(self, "label", self.name)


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


def _m(mid: str, name: str, unit: str, time_field: "str | None", agg: str, table: str,
       column: str | None = None, derived: bool = False, expr: str | None = None,
       time_kind: str = "date") -> MetricSpec:
    return MetricSpec(id=mid, name=name, unit=unit, time_field=time_field,
                      agg=agg, table=table, column=column, derived=derived, expr=expr,
                      time_kind=time_kind)


# P0 判定：这些表**不可作权威对账来源**（仅展示/质量）——查询时如实标注
NON_AUTHORITATIVE_TABLES: frozenset[str] = frozenset({
    "ent_fin_recon", "ent_payroll", "ent_invoice", "ent_expense_claim",
    "ent_dept_budget", "ent_employee", "ent_customer", "ent_payment_received",
    "ent_procurement_payment", "ent_sales_contract", "ent_channel_partner",
    "ent_access_grant",
})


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
            "line_amount": _m("line_amount", "报销明细金额", "cent", "日期", "sum", "ent_expense_line", column="金额"),
            "line_qty": _m("line_qty", "报销明细数量", "count", "日期", "sum", "ent_expense_line", column="数量"),
            "category_daily_limit": _m("category_daily_limit", "类目单日上限(均值)", "cent", None, "avg",
                                       "ent_expense_category", column="单日上限", time_kind="none"),
        },
        dimensions={"department": "部门编号", "category": "费用类别编号", "status": "状态", "item": "项目"},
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
            "case_count": _m("case_count", "用例数", "count", None, "count", "ent_test_case", time_kind="none"),
            "regression_pass_rate": _m("regression_pass_rate", "回归通过率(均值)", "ratio", "日期", "avg", "ent_regression", column="通过率"),
            "regression_coverage": _m("regression_coverage", "回归覆盖率(均值)", "ratio", "日期", "avg", "ent_regression", column="覆盖率"),
        },
        dimensions={"project": "项目编号", "severity": "严重度", "status": "状态", "result": "结果",
                     "module": "模块", "version": "版本"},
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
            "asset_count": _m("asset_count", "信息资产数", "count", None, "count", "ent_info_asset", time_kind="none"),
            "audit_ops": _m("audit_ops", "审计操作数", "count", "时间戳", "count", "ent_audit_log"),
            "audit_failed": _m("audit_failed", "审计失败数", "count", "时间戳", "count", "ent_audit_log",
                               derived=True, expr="COUNT(CASE WHEN \"结果\" = '失败' THEN 1 END)"),
        },
        dimensions={"severity": "严重度", "status": "状态", "system": "系统",
                     "asset_type": "资产类型", "action": "操作"},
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
    # —— P4-B：补齐到 16 主题 ————————————————————————————————
    "customer": SubjectSpec(
        id="customer", name="客户与线索", grain="客户/线索/拜访/成功",
        metrics={
            "customer_count": _m("customer_count", "客户数", "count", None, "count", "ent_customer", time_kind="none"),
            "total_contribution": _m("total_contribution", "年贡献额合计", "cent", None, "sum", "ent_customer", column="年贡献额", time_kind="none"),
            "lead_count": _m("lead_count", "线索数", "count", "创建日期", "count", "ent_lead"),
            "visit_count": _m("visit_count", "拜访次数", "count", "日期", "count", "ent_customer_visit"),
            "avg_nps": _m("avg_nps", "NPS 均值", "score", "期间", "avg", "ent_customer_success", column="NPS", time_kind="month"),
        },
        dimensions={"region": "区域", "industry": "行业", "source": "线索来源",
                     "status": "状态", "visit_type": "拜访类型", "partner_type": "渠道类型"},
    ),
    "opportunity_quote": SubjectSpec(
        id="opportunity_quote", name="商机与报价", grain="商机/报价单",
        metrics={
            "opportunity_amount": _m("opportunity_amount", "商机金额", "cent", "创建日期", "sum", "ent_opportunity", column="金额"),
            "opportunity_count": _m("opportunity_count", "商机数", "count", "创建日期", "count", "ent_opportunity"),
            "weighted_amount": _m("weighted_amount", "加权商机额", "cent", "创建日期", "sum", "ent_opportunity",
                                  derived=True, expr="SUM(\"金额\" * \"赢单概率\")"),
            "quote_amount": _m("quote_amount", "报价金额", "cent", "日期", "sum", "ent_quotation", column="金额"),
            "avg_discount": _m("avg_discount", "平均折扣率", "ratio", "日期", "avg", "ent_quotation", column="折扣率"),
        },
        dimensions={"stage": "阶段", "customer": "客户编号", "status": "状态"},
    ),
    "order_contract": SubjectSpec(
        id="order_contract", name="订单与合同", grain="订单/合同/产品",
        metrics={
            "order_amount": _m("order_amount", "订单金额", "cent", "下单日期", "sum", "ent_sales_order", column="金额"),
            "order_count": _m("order_count", "订单数", "count", "下单日期", "count", "ent_sales_order"),
            "order_qty": _m("order_qty", "订单数量", "count", "下单日期", "sum", "ent_sales_order", column="数量"),
            "contract_amount": _m("contract_amount", "合同金额", "cent", "签署日期", "sum", "ent_sales_contract", column="金额"),
            "contract_count": _m("contract_count", "合同数", "count", "签署日期", "count", "ent_sales_contract"),
            "product_avg_price": _m("product_avg_price", "产品均价", "cent", None, "avg", "ent_product", column="售价", time_kind="none"),
            "product_avg_cost": _m("product_avg_cost", "产品平均成本", "cent", None, "avg", "ent_product", column="成本", time_kind="none"),
        },
        dimensions={"customer": "客户编号", "product": "产品编号", "status": "状态"},
    ),
    "budget_payment": SubjectSpec(
        id="budget_payment", name="预算与付款", grain="预算/付款/备用金/资产",
        metrics={
            "budget_amount": _m("budget_amount", "预算金额", "cent", "年份", "sum", "ent_dept_budget", column="预算金额", time_kind="year"),
            "budget_used": _m("budget_used", "已用预算", "cent", "年份", "sum", "ent_dept_budget", column="已用金额", time_kind="year"),
            "budget_remaining": _m("budget_remaining", "剩余预算", "cent", "年份", "sum", "ent_dept_budget", column="剩余金额", time_kind="year"),
            "payment_amount": _m("payment_amount", "采购付款金额", "cent", "付款日期", "sum", "ent_procurement_payment", column="金额"),
            "payment_count": _m("payment_count", "付款笔数", "count", "付款日期", "count", "ent_procurement_payment"),
            "petty_cash_amount": _m("petty_cash_amount", "备用金金额", "cent", "日期", "sum", "ent_petty_cash", column="金额"),
            "asset_cost": _m("asset_cost", "资产购置成本", "cent", "购置日期", "sum", "ent_fixed_asset", column="购置成本"),
            "asset_net_value": _m("asset_net_value", "资产净值", "cent", "购置日期", "sum", "ent_fixed_asset", column="净值"),
        },
        dimensions={"department": "部门编号", "supplier": "供应商编号", "status": "状态", "category": "资产类别"},
    ),
    "invoice_recon": SubjectSpec(
        id="invoice_recon", name="发票与对账", grain="发票/对账行（仅展示，不作权威对账）",
        metrics={
            "invoice_amount": _m("invoice_amount", "发票金额", "cent", "开票日期", "sum", "ent_invoice", column="金额"),
            "invoice_count": _m("invoice_count", "发票张数", "count", "开票日期", "count", "ent_invoice"),
            "avg_tax_rate": _m("avg_tax_rate", "平均税率", "ratio", "开票日期", "avg", "ent_invoice", column="税率"),
            "recon_debit": _m("recon_debit", "借方合计", "cent", "期间", "sum", "ent_fin_recon", column="借方", time_kind="month"),
            "recon_credit": _m("recon_credit", "贷方合计", "cent", "期间", "sum", "ent_fin_recon", column="贷方", time_kind="month"),
            "recon_diff": _m("recon_diff", "对账差异合计", "cent", "期间", "sum", "ent_fin_recon", column="差异", time_kind="month"),
        },
        dimensions={"invoice_type": "发票类型", "status": "状态", "account": "会计科目"},
    ),
    "rd_project": SubjectSpec(
        id="rd_project", name="研发项目", grain="项目/迭代/需求/提交/债务",
        metrics={
            "project_budget": _m("project_budget", "项目预算", "cent", "开始日期", "sum", "ent_rd_project", column="项目预算"),
            "project_count": _m("project_count", "项目数", "count", "开始日期", "count", "ent_rd_project"),
            "sprint_velocity": _m("sprint_velocity", "迭代速率(均值)", "score", "开始日期", "avg", "ent_sprint", column="速率"),
            "requirement_count": _m("requirement_count", "需求数", "count", "创建日期", "count", "ent_requirement"),
            "commit_count": _m("commit_count", "代码提交数", "count", "提交时间", "count", "ent_code_commit"),
            "changed_lines": _m("changed_lines", "新增行数", "count", "提交时间", "sum", "ent_code_commit", column="新增行数"),
            "deleted_lines": _m("deleted_lines", "删除行数", "count", "提交时间", "sum", "ent_code_commit", column="删除行数"),
            "tech_debt_days": _m("tech_debt_days", "技术债务工作量", "day", None, "sum", "ent_tech_debt", column="工作量人天", time_kind="none"),
        },
        dimensions={"project": "项目编号", "status": "状态", "priority": "优先级",
                     "owner": "负责人编号", "severity": "严重度"},
    ),
    "compliance_supplier": SubjectSpec(
        id="compliance_supplier", name="合规与供应商", grain="供应商/评分/风险/检查/知产",
        metrics={
            "supplier_count": _m("supplier_count", "供应商数", "count", None, "count", "ent_supplier", time_kind="none"),
            "high_risk_suppliers": _m("high_risk_suppliers", "高风险供应商数", "count", None, "count", "ent_supplier",
                                      derived=True, expr="COUNT(CASE WHEN \"风险等级\" = '高' THEN 1 END)", time_kind="none"),
            "supplier_avg_score": _m("supplier_avg_score", "供应商总分(均值)", "score", "期间", "avg", "ent_supplier_score", column="总分", time_kind="month"),
            "risk_count": _m("risk_count", "风险事件数", "count", "发现日期", "count", "ent_risk_event"),
            "compliance_checks": _m("compliance_checks", "合规检查次数", "count", "日期", "count", "ent_compliance_check"),
            "ip_count": _m("ip_count", "知识产权件数", "count", "申请日期", "count", "ent_ip_asset"),
        },
        dimensions={"risk_level": "风险等级", "supplier": "供应商编号", "status": "状态",
                     "check_type": "检查类型", "ip_type": "类型"},
    ),
    "admin_office": SubjectSpec(
        id="admin_office", name="行政办公", grain="会议室/用品/访客/用印/快递/会议",
        metrics={
            "room_bookings": _m("room_bookings", "会议室预订数", "count", "日期", "count", "ent_room_booking"),
            "supply_qty": _m("supply_qty", "办公用品申领量", "count", "日期", "sum", "ent_office_supply", column="数量"),
            "visitor_count": _m("visitor_count", "访客数", "count", "日期", "count", "ent_visitor"),
            "seal_uses": _m("seal_uses", "用印次数", "count", "日期", "count", "ent_seal_use"),
            "courier_count": _m("courier_count", "快递单量", "count", "日期", "count", "ent_courier"),
            "meeting_count": _m("meeting_count", "会议次数", "count", "日期", "count", "ent_meeting"),
            "decision_due_count": _m("decision_due_count", "决策事项数(按截止)", "count", "截止日期", "count", "ent_decision"),
        },
        dimensions={"room": "会议室", "status": "状态", "seal_type": "印章类型",
                     "courier_type": "类型", "meeting_type": "会议类型"},
    ),
    "training": SubjectSpec(
        id="training", name="培训", grain="培训记录/课程",
        metrics={
            "training_records": _m("training_records", "培训人次", "count", "日期", "count", "ent_training_record"),
            "training_hours": _m("training_hours", "培训学时", "hour", "日期", "sum", "ent_training_record", column="学时"),
            "avg_score": _m("avg_score", "平均成绩", "score", "日期", "avg", "ent_training_record", column="成绩"),
            "course_count": _m("course_count", "课程数", "count", None, "count", "ent_training_course", time_kind="none"),
            "course_hours": _m("course_hours", "课程总课时", "hour", None, "sum", "ent_training_course", column="课时", time_kind="none"),
        },
        dimensions={"course": "课程编号", "status": "状态", "employee": "员工编号", "category": "课程类别"},
    ),
    "org_hr": SubjectSpec(
        id="org_hr", name="组织人事", grain="员工/薪酬/请假/绩效/入职/部门",
        metrics={
            "employee_count": _m("employee_count", "员工数", "count", None, "count", "ent_employee", time_kind="none"),
            "payroll_net": _m("payroll_net", "实发工资", "cent", "发放周期", "sum", "ent_payroll", column="实发工资", time_kind="month"),
            "payroll_gross": _m("payroll_gross", "基本工资", "cent", "发放周期", "sum", "ent_payroll", column="基本工资", time_kind="month"),
            "leave_days": _m("leave_days", "请假天数", "day", "开始日期", "sum", "ent_leave", column="天数"),
            "leave_count": _m("leave_count", "请假单数", "count", "开始日期", "count", "ent_leave"),
            "avg_perf_score": _m("avg_perf_score", "平均绩效得分", "score", None, "avg", "ent_performance", column="得分", time_kind="none"),
            "dept_headcount": _m("dept_headcount", "编制人数", "count", None, "sum", "ent_dept_dim", column="编制人数", time_kind="none"),
            "dept_budget": _m("dept_budget", "部门年度预算", "cent", None, "sum", "ent_dept_dim", column="年度预算", time_kind="none"),
            "onboarding_count": _m("onboarding_count", "入职赋能人数", "count", "入职日期", "count", "ent_onboarding"),
        },
        dimensions={"department": "部门编号", "job_level": "职级代码", "status": "状态",
                     "employ_status": "在职状态", "leave_type": "请假类型", "rating": "评级"},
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
    # Rebuild the complete clean pack, including lookup tables without metrics.
    tables = sorted(by_ent)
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




# ---------------------------------------------------------------------------
# K2：维度值中文标签（只读映射表，白名单常量）
# ---------------------------------------------------------------------------

#: dim_id → (映射表, 编码列, 名称列)。表/列名只来自本常量 —— 不接受任何
#: 用户输入进标识符位；取值参数化。缺失映射表不编造，如实进 limitations。
DIMENSION_LABEL_SOURCES: dict[str, tuple[str, str, str]] = {
    "department": ("ent_dept_dim", "部门编号", "部门名称"),
    "region": ("ent_region_dim", "区域编号", "区域名称"),
}


def _dimension_labels(
    db: Path, dim_cols: list[tuple[str, str]], rows: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, str]], list[str]]:
    """维度代码 → 中文名（仅出现过的代码；只读、参数化、白名单表名）。"""
    out: dict[str, dict[str, str]] = {}
    notes: list[str] = []
    wanted = [dim for dim, _col in dim_cols if dim]
    if not wanted:
        return out, notes
    conn = sqlite3.connect(str(db))
    try:
        for dim in wanted:
            source = DIMENSION_LABEL_SOURCES.get(dim)
            if source is None:
                notes.append(
                    f"维度 {dim} 无标签映射来源（白名单未登记），保持代码展示（不编造）"
                )
                continue
            table, code_col, name_col = source
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if exists is None:
                notes.append(f"维度 {dim} 的标签映射表缺失，保持代码展示（不编造）")
                continue
            codes = sorted({str(r.get(dim)) for r in rows if r.get(dim) is not None})
            if not codes:
                out[dim] = {}
                continue
            marks = ",".join("?" * len(codes))
            mapping = {
                str(row[0]): str(row[1])
                for row in conn.execute(
                    f'SELECT "{code_col}", "{name_col}" FROM "{table}" '
                    f'WHERE "{code_col}" IN ({marks})',
                    codes,
                ).fetchall()
                if row[0] is not None
            }
            out[dim] = mapping
    finally:
        conn.close()
    return out, notes


def _resolve_source_db(db_path: "Path | str | None", csv_dir: "Path | str | None") -> Path:
    if db_path is not None:
        return Path(db_path)
    if csv_dir:
        data_dir = Path(csv_dir)
    else:
        # H1-A：路径解析统一走 core.assets（T44 约束：任何模块不得自己写 parents[N]）。
        # 容器布局（/app/assets）与源码检出布局（demos/aiyykf/assets）由解析器统一探测；
        # 都不存在时解析器返回预期路径，由调用方显式失败（SOURCE_MISSING），不造数据。
        from ..core.assets import resolve_asset_dir

        data_dir = resolve_asset_dir("enterprise-demo", "data")
    db = data_dir / "enterprise-demo.sqlite"
    if not db.is_file():
        db = load_csv_dir(data_dir, db)
    return db


def _source_columns(db: Path, table: str) -> tuple[str, ...]:
    """来源表列（运行时校验）：表/列名均来自代码常量，PRAGMA 只做存在性验证。"""
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    finally:
        conn.close()
    if not rows:
        raise EnterpriseQueryError("SOURCE_MISSING", f"来源表 {table} 未生成/缺失")
    return tuple(r[1] for r in rows)


def _time_clause(time_field: "str | None", time_kind: str, start: str, end: str):
    """时间过滤（参数化）：date 严格左闭右开；month/year 按触达整期计入；none 不过滤。"""
    if time_kind == "none" or time_field is None:
        return "1=1", []
    if time_kind == "month":
        last = (_dt.date.fromisoformat(end) - _dt.timedelta(days=1)).strftime("%Y-%m")
        return f'"{time_field}" >= ? AND "{time_field}" <= ?', [start[:7], last]
    if time_kind == "year":
        last = (_dt.date.fromisoformat(end) - _dt.timedelta(days=1)).strftime("%Y")
        return f'"{time_field}" >= ? AND "{time_field}" <= ?', [int(start[:4]), int(last)]
    return f'"{time_field}" >= ? AND "{time_field}" < ?', [start, end]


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


def derive_chart_hint(
    *,
    group_by: "list[str]",
    dim_columns: "dict[str, str]",
    metrics: "list[MetricSpec]",
    rows: "list[dict[str, Any]]",
    totals: "dict[str, Any]",
) -> dict[str, Any]:
    """G1-B：前端选图元信息（纯函数，只描述形状，不改聚合口径/数值）。

    规则：
      * 无 group_by 且单指标 → kind=kpi（grain="single"，单值卡）；
      * group_by 命中时间字段 → kind=trend —— 时间字段=metric.time_field
        （month/year 标签粒度的时间字段同样算时间轴，见 MetricSpec.time_kind）；
      * 其余 → kind=category（grain=分组维度，多指标无分组时 grain="metric"）。
      * has_negative 取自数值（行值与合计任一为负即 True）；unit=首指标单位。
    """
    mspecs = list(metrics)
    time_cols = {m.time_field for m in mspecs if m.time_field}
    time_hit = any(dim_columns.get(d) in time_cols for d in group_by) or any(
        d in ("month", "year") for d in group_by
    )
    time_kind = mspecs[0].time_kind if mspecs else "date"
    if not group_by and len(mspecs) == 1:
        kind = "kpi"
        grain = "single"
    elif time_hit:
        kind = "trend"
        grain = time_kind if time_kind in ("month", "year") else "date"
    else:
        kind = "category"
        grain = "+".join(group_by) if group_by else "metric"
    values: list[float] = []
    metric_ids = [m.id for m in mspecs]
    for row in rows:
        for mid in metric_ids:
            v = row.get(mid)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                values.append(float(v))
    for mid in metric_ids:
        v = totals.get(mid)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            values.append(float(v))
    return {
        "kind": kind,
        "grain": grain,
        "has_negative": any(v < 0 for v in values),
        "unit": mspecs[0].unit if mspecs else "",
    }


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
    source_db = _resolve_source_db(db_path, csv_dir)
    cols = _source_columns(source_db, table)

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
    time_kind = mspecs[0].time_kind
    if any((m.time_field, m.time_kind) != (time_field, time_kind) for m in mspecs):
        raise EnterpriseQueryError("UNSUPPORTED_COMBINATION", "指标时间字段/粒度不一致，需分次查询")
    if time_field is not None and time_field not in cols:
        raise EnterpriseQueryError("UNSUPPORTED_COMBINATION", f"时间字段 {time_field} 不在来源表")

    where_sql, where_params = _time_clause(time_field, time_kind, start, end)
    select_dims = ", ".join(f'"{c}" AS "{d}"' for d, c in dim_cols)
    select_aggs = ", ".join(f"{_agg_sql(m)} AS \"{m.id}\"" for m in mspecs)
    select = (select_dims + ", " if select_dims else "") + select_aggs
    sql = f'SELECT {select} FROM "{table}" WHERE {where_sql}'
    params: list[Any] = list(where_params)
    if dim_cols:
        sql += " GROUP BY " + ", ".join(f'"{c}"' for _, c in dim_cols)
        first_metric = mspecs[0]
        sql += f" ORDER BY {_agg_sql(first_metric)} DESC"
    sql += " LIMIT ?"
    params.append(lim)

    conn = sqlite3.connect(str(source_db))
    try:
        matched = conn.execute(
            f'SELECT COUNT(*) FROM "{table}" WHERE {where_sql}', where_params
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

    limitations = []
    if time_kind == "none":
        limitations.append("快照指标不按期间过滤（该表无事件时间字段）")
    elif time_kind in ("month", "year"):
        limitations.append(
            f"标签粒度（{time_kind}）按触达整{ '月' if time_kind == 'month' else '年' }计入"
        )
    else:
        limitations.append(
            f"期间按 {TZ_NAME} 左闭右开 [{start}, {end})；时间字段 {time_field} 为空的记录不计入"
        )
    if table in NON_AUTHORITATIVE_TABLES:
        limitations.append("来源表按 P0 判定不可作权威对账来源（仅展示/质量）")
    if as_of is not None:
        limitations.append("ent_* 数据无口径版本链，as_of 仅作记录不参与解析")
    if not rows:
        limitations.append("无数据：该期间/维度下没有事实行（不补 0）")
    # K2：维度值中文标签（纯新增；rows 仍是代码，不改任何取值）
    dimension_labels, label_notes = _dimension_labels(source_db, dim_cols, rows)
    limitations.extend(label_notes)
    return {
        "run_id": f"entq-{uuid.uuid4().hex[:16]}",
        "subject": subject,
        "status": "no_data" if not rows else "completed",
        "rows": rows,
        "totals": totals,
        "unit": {m.id: m.unit for m in mspecs},
        # P5-C：中文展示标签（新增字段，不破坏现有键）
        "labels": {m.id: m.label for m in mspecs},
        # K2：维度值中文标签（如 {"department": {"D03": "财务部"}}）；
        # rows 取值不变（仍为代码），映射表缺失时为空并进 limitations
        "dimension_labels": dimension_labels,
        # G1-B：选图元信息（新增键；kpi/trend/category + grain/has_negative/unit）
        "chart_hint": derive_chart_hint(
            group_by=group_by,
            dim_columns=dict(dim_cols),
            metrics=mspecs,
            rows=rows,
            totals=totals,
        ),
        "subject_name": spec.name,
        "period": {"start": start, "end": end, "tz": TZ_NAME},
        "limitations": limitations,
        "source": {
            "db": str(source_db),
            "tables": sorted(tables),
            "grain": spec.grain,
            "as_of": as_of,
        },
    }
