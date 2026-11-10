"""P3-B 企业主题受控查询服务测试。

独立 oracle：用干净 CSV（**整数分**，与 manifest 一致）做 Python 求和对比，
SQL 结果必须与 oracle 逐值一致（**不得重复 ×100**）。覆盖：分组=总计、
期间左闭右开、未知指标/维度/主题、不支持组合、空结果不补 0、单位一致、
注入式输入拒绝、真实演示 CSV oracle。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from aiyykf.analysis.enterprise_query import (
    SUBJECTS,
    EnterpriseQueryError,
    load_csv_dir,
    query,
)

DEMO_DIR = Path(__file__).resolve().parents[2] / "assets" / "enterprise-demo" / "data"

# —— 合成干净 CSV（金额已是整数分，与 P2 导出格式一致）——
RECV_ROWS = [
    # 回款编号, 合同编号, 客户编号, 金额(分), 应收日期, 实收日期, 状态, 逾期天数
    ["CP001", "CT01", "C001", "100000", "2026-01-20", "2026-02-01", "已收", "0"],
    ["CP002", "CT01", "C001", "250000", "2026-01-25", "2026-02-28", "已收", "5"],
    ["CP003", "CT02", "C002", "400000", "2026-02-10", "2026-03-01", "已收", "0"],  # end 边界：排除
    ["CP004", "CT02", "C002", "80000", "2026-02-15", "", "待收", "45"],            # 无实收日期：不计入
    ["CP005", "CT03", "C001", "12345", "2026-02-20", "2026-01-31", "已收", "0"],  # start 前一天：排除
]
CLAIM_ROWS = [
    # 报销编号, 员工编号, 部门编号, 费用类别编号, 金额(分), 申请日期, 状态, 审批人, 付款日期, 发票号码
    ["C001", "E01", "D01", "EC01", "123400", "2026-02-03", "已支付", "E09", "2026-02-05", "INV1"],
    ["C002", "E02", "D01", "EC02", "500", "2026-02-10", "已通过", "E09", "", "INV2"],
    ["C003", "E03", "D02", "EC01", "70000", "2026-03-01", "已支付", "E09", "2026-03-03", "INV3"],  # end 边界排除
]


def _write_csvs(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "回款记录表.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["回款编号", "合同编号", "客户编号", "金额", "应收日期", "实收日期", "状态", "逾期天数"])
        w.writerows(RECV_ROWS)
    with open(root / "费用报销表.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["报销编号", "员工编号", "部门编号", "费用类别编号", "金额", "申请日期", "状态", "审批人", "付款日期", "发票号码"])
        w.writerows(CLAIM_ROWS)
    # 其余主题表：最小合法样例行（供单位/组合校验用）
    extras = {
        "招聘需求表.csv": (
            ["招聘需求编号", "部门编号", "招聘岗位", "招聘人数", "招聘渠道", "状态", "发布日期", "到岗日期", "招聘成本", "招聘负责人"],
            [["R001", "D01", "数据工程师", "2", "内推", "招聘中", "2026-02-05", "2026-04-01", "500000", "E01"],
             ["R002", "D02", "会计", "1", "社招", "已到岗", "2026-02-15", "2026-03-20", "300000", "E02"]]),
        "考勤记录表.csv": (
            ["考勤编号", "员工编号", "日期", "上班打卡", "下班打卡", "考勤状态", "加班时长"],
            [["A001", "E01", "2026-02-03", "08:55", "18:10", "正常", "1.5"],
             ["A002", "E02", "2026-02-04", "09:30", "18:00", "迟到", "0"]]),
        "缺陷表.csv": (
            ["缺陷编号", "项目编号", "用例编号", "缺陷标题", "严重度", "优先级", "状态", "报告人编号", "负责人编号", "创建日期", "解决日期"],
            [["B001", "PRJ01", "U001", "崩溃", "高", "P1", "已修复", "E01", "E02", "2026-02-02", "2026-02-05"]]),
        "测试执行表.csv": (
            ["执行编号", "用例编号", "执行日期", "结果", "测试人编号", "耗时分钟"],
            [["X001", "U001", "2026-02-03", "通过", "E01", "12"],
             ["X002", "U002", "2026-02-10", "失败", "E01", "30"]]),
        "漏洞表.csv": (
            ["漏洞编号", "资产编号", "漏洞标题", "严重度", "CVSS评分", "状态", "发现日期", "修复日期", "负责人编号"],
            [["V001", "AS001", "XSS", "高", "8.1", "已修复", "2026-02-01", "2026-02-08", "E01"]]),
        "安全事件表.csv": (
            ["事件编号", "事件类型", "严重度", "资产编号", "发现日期", "遏制日期", "解决日期", "负责人编号", "状态"],
            [["I001", "入侵", "高", "AS001", "2026-02-02", "2026-02-02", "2026-02-06", "E01", "已解决"]]),
        "权限记录表.csv": (
            ["权限编号", "员工编号", "系统", "角色", "授权日期", "回收日期", "状态", "审批人"],
            [["P001", "E01", "财务系统", "管理员", "2026-01-01", "", "生效", "E09"]]),
    }
    for name, (head, data) in extras.items():
        with open(root / name, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(head)
            w.writerows(data)
    return root


def _oracle_recv(start: str, end: str) -> dict:
    """独立 oracle：Python csv 求和（分），期间左闭右开，实收日期为空不计入。"""
    total = 0
    overdue = 0
    by_cust: dict[str, int] = {}
    for r in RECV_ROWS:
        d, amt, od = r[5], int(r[3]), int(r[7])
        if not d or not (start <= d < end):
            continue
        total += amt
        if od > 0:
            overdue += amt
        by_cust[r[2]] = by_cust.get(r[2], 0) + amt
    return {"received_amount": total, "overdue_amount": overdue, "by_customer": by_cust}


def _oracle_claim(start: str, end: str) -> dict:
    total = 0
    paid = 0
    by_dept: dict[str, int] = {}
    for r in CLAIM_ROWS:
        d, amt = r[5], int(r[4])
        if not (start <= d < end):
            continue
        total += amt
        if r[8]:
            paid += amt
        by_dept[r[2]] = by_dept.get(r[2], 0) + amt
    return {"claim_amount": total, "paid_amount": paid, "by_dept": by_dept}


@pytest.fixture()
def db(tmp_path: Path) -> Path:
    return load_csv_dir(_write_csvs(tmp_path / "csv"), tmp_path / "ent.sqlite")


PERIOD = {"start": "2026-02-01", "end": "2026-03-01"}


# ---------------------------------------------------------------------------
# 分组 = 总计；oracle 一致（分）
# ---------------------------------------------------------------------------


def test_group_rows_sum_equals_totals_and_python_oracle(db: Path) -> None:
    out = query("sales_received", ["received_amount", "overdue_amount"], PERIOD,
                group_by=["customer"], db_path=db)
    o = _oracle_recv(**PERIOD)
    assert out["status"] == "completed"
    # 分组之和 == totals
    assert sum(r["received_amount"] for r in out["rows"]) == out["totals"]["received_amount"]
    # 与独立 oracle 逐值一致（整数分，无二次换算）
    assert out["totals"]["received_amount"] == o["received_amount"]
    assert out["totals"]["overdue_amount"] == o["overdue_amount"]
    by_cust = {r["customer"]: r["received_amount"] for r in out["rows"]}
    assert by_cust == o["by_customer"]


def test_expense_groups_match_oracle(db: Path) -> None:
    out = query("expense", ["claim_amount", "paid_amount"], PERIOD, group_by=["department"], db_path=db)
    o = _oracle_claim(**PERIOD)
    assert out["totals"]["claim_amount"] == o["claim_amount"]
    assert out["totals"]["paid_amount"] == o["paid_amount"]
    assert sum(r["claim_amount"] for r in out["rows"]) == o["claim_amount"]
    assert {r["department"]: r["claim_amount"] for r in out["rows"]} == o["by_dept"]


# ---------------------------------------------------------------------------
# 期间：Asia/Shanghai 左闭右开
# ---------------------------------------------------------------------------


def test_period_is_left_closed_right_open(db: Path) -> None:
    out = query("sales_received", ["received_amount"], PERIOD, db_path=db)
    # 包含 2026-02-01 与 2026-02-28；排除 2026-03-01（end）与 2026-01-31
    assert out["totals"]["received_amount"] == 100000 + 250000
    assert out["period"] == {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}
    # 邻接区间不重叠：上一区间不含 2/1，下一区间才含 3/1
    prev = query("sales_received", ["received_amount"], {"start": "2026-01-01", "end": "2026-02-01"}, db_path=db)
    nxt = query("sales_received", ["received_amount"], {"start": "2026-03-01", "end": "2026-04-01"}, db_path=db)
    assert prev["totals"]["received_amount"] == 12345
    assert nxt["totals"]["received_amount"] == 400000
    all_sum = (
        prev["totals"]["received_amount"]
        + out["totals"]["received_amount"]
        + nxt["totals"]["received_amount"]
    )
    assert all_sum == sum(int(r[3]) for r in RECV_ROWS if r[5])  # 全部有实收日的行，无重不漏


# ---------------------------------------------------------------------------
# 明确拒绝：未知指标/维度/主题/组合/注入
# ---------------------------------------------------------------------------


def test_unknown_metric_dimension_subject_rejected(db: Path) -> None:
    with pytest.raises(EnterpriseQueryError) as e1:
        query("sales_received", ["nope"], PERIOD, db_path=db)
    assert e1.value.code == "UNKNOWN_METRIC"
    with pytest.raises(EnterpriseQueryError) as e2:
        query("sales_received", ["received_amount"], PERIOD, group_by=["table_name"], db_path=db)
    assert e2.value.code == "UNKNOWN_DIMENSION"
    with pytest.raises(EnterpriseQueryError) as e3:
        query("no_such_subject", ["received_amount"], PERIOD, db_path=db)
    assert e3.value.code == "UNKNOWN_SUBJECT"


def test_unsupported_combinations_rejected(db: Path) -> None:
    # 跨表指标组合
    with pytest.raises(EnterpriseQueryError) as e1:
        query("quality", ["defect_count", "test_executions"], PERIOD, db_path=db)
    assert e1.value.code == "UNSUPPORTED_COMBINATION"
    # 维度不在来源表（security 的 system 维度只在 ent_access_grant）
    with pytest.raises(EnterpriseQueryError) as e2:
        query("security", ["vuln_count"], PERIOD, group_by=["system"], db_path=db)
    assert e2.value.code == "UNSUPPORTED_COMBINATION"
    # 重复维度明确拒绝
    with pytest.raises(EnterpriseQueryError) as e3:
        query("sales_received", ["received_amount"], PERIOD, group_by=["customer", "customer"], db_path=db)
    assert e3.value.code == "INVALID_INPUT"


def test_injection_like_inputs_rejected_and_db_intact(db: Path) -> None:
    for bad_subject in ("sales_received'; DROP TABLE ent_payment_received;--", "1=1"):
        with pytest.raises(EnterpriseQueryError):
            query(bad_subject, ["received_amount"], PERIOD, db_path=db)
    for bad_metric in ("金额; DROP TABLE ent_payment_received", "received_amount OR 1=1"):
        with pytest.raises(EnterpriseQueryError):
            query("sales_received", [bad_metric], PERIOD, db_path=db)
    for bad_dim in ("客户编号; DELETE FROM ent_payment_received", "1=1"):
        with pytest.raises(EnterpriseQueryError):
            query("sales_received", ["received_amount"], PERIOD, group_by=[bad_dim], db_path=db)
    with pytest.raises(EnterpriseQueryError):
        query("sales_received", ["received_amount"], {"start": "2026-02-01' OR '1", "end": "2026-03-01"}, db_path=db)
    # 库未被破坏
    import sqlite3

    conn = sqlite3.connect(str(db))
    try:
        n = conn.execute("SELECT COUNT(*) FROM ent_payment_received").fetchone()[0]
    finally:
        conn.close()
    assert n == len(RECV_ROWS)


# ---------------------------------------------------------------------------
# 空结果 / 单位 / 缺失不补 0
# ---------------------------------------------------------------------------


def test_empty_result_is_no_data_and_never_zero_fills(db: Path) -> None:
    out = query("sales_received", ["received_amount", "overdue_amount"],
                {"start": "2030-01-01", "end": "2030-02-01"}, db_path=db)
    assert out["status"] == "no_data"
    assert out["rows"] == []
    assert out["totals"] == {"received_amount": None, "overdue_amount": None}  # 不补 0
    assert any("不补 0" in x for x in out["limitations"])
    # 实收日期为空的行（CP004）不计入任何期间 —— 缺失不是 0
    feb = query("sales_received", ["received_amount"], PERIOD, db_path=db)
    assert feb["totals"]["received_amount"] == 350000


def test_units_are_consistent_with_spec(db: Path) -> None:
    out = query("sales_received", ["received_amount", "received_count"], PERIOD, db_path=db)
    assert out["unit"] == {"received_amount": "cent", "received_count": "count"}
    out2 = query("recruitment", ["recruit_cost", "open_positions"], PERIOD, db_path=db)
    assert out2["unit"] == {"recruit_cost": "cent", "open_positions": "count"}
    for sid, s in SUBJECTS.items():
        for m in s.metrics.values():
            assert m.unit in ("cent", "count", "hour", "minute"), (sid, m.id)


def test_result_carries_run_id_period_source(db: Path) -> None:
    out = query("sales_received", ["received_amount"], PERIOD, group_by=["customer"], as_of="2026-02-15", db_path=db)
    assert out["run_id"].startswith("entq-")
    assert out["source"]["tables"] == ["ent_payment_received"]
    assert out["source"]["as_of"] == "2026-02-15"
    assert any("as_of" in x for x in out["limitations"])


# ---------------------------------------------------------------------------
# 金额 = 整数分，不重复 ×100（对真实干净 CSV 的独立 oracle）
# ---------------------------------------------------------------------------


def test_clean_csv_units_are_cents_not_yuan() -> None:
    manifest = json.loads((DEMO_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert "整数分" in manifest["amount_note"]  # P2 约定：CSV/SQLite 均为分


def test_real_demo_csvs_match_oracle_without_double_conversion(tmp_path: Path) -> None:
    if not (DEMO_DIR / "回款记录表.csv").is_file():
        pytest.skip("演示数据集未生成（NOT RUN）")
    db = load_csv_dir(DEMO_DIR, tmp_path / "demo.sqlite")
    out = query("sales_received", ["received_amount", "overdue_amount"], PERIOD,
                group_by=["customer"], db_path=db)
    # 独立 oracle：直接对干净 CSV（分）求和 —— 无任何换算
    total = overdue = 0
    by_cust: dict[str, int] = {}
    with open(DEMO_DIR / "回款记录表.csv", encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            d = (r.get("实收日期") or "").strip()
            if not d or not (PERIOD["start"] <= d < PERIOD["end"]):
                continue
            amt = int(r["金额"])
            total += amt
            if int(r.get("逾期天数") or 0) > 0:
                overdue += amt
            by_cust[r["客户编号"]] = by_cust.get(r["客户编号"], 0) + amt
    assert out["totals"]["received_amount"] == total
    assert out["totals"]["overdue_amount"] == overdue
    assert sum(r["received_amount"] for r in out["rows"]) == total
    assert {r["customer"]: r["received_amount"] for r in out["rows"]} == by_cust
    assert out["totals"]["received_amount"] > 1000000  # 量级是分（不是元）
