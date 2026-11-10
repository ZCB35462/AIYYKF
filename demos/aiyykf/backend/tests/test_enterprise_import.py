"""P2-A 企业 CSV 清洗导入管线测试。

覆盖：元→整数分换算、负金额/重复主键/孤儿外键/未来事件日期隔离、
计划日期不误伤、BOM 处理、幂等重建、报告计数与源行守恒（入+隔离=源行）、
失败不产出半成品库、销售回款与费用报销两条链跑通。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from aiyykf.data.enterprise_import import ImportError, load_csv_dataset, load_specs


def _fields(*specs):
    out = []
    for name, kind, amount, time_kind in specs:
        out.append(
            {
                "name": name,
                "type": kind,
                "amount": amount,
                "time": time_kind != "none",
                "planned_time": time_kind == "planned",
            }
        )
    return out


def _assets(*tables):
    return {"tables": list(tables)}


def _write(path: Path, header, rows, *, bom: bool = True):
    import csv

    with open(path, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def _dump(db: Path, table: str):
    conn = sqlite3.connect(str(db))
    try:
        return conn.execute(f"SELECT * FROM {table}").fetchall()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 元→整数分
# ---------------------------------------------------------------------------


def test_amount_yuan_converted_to_integer_cents(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    _write(
        src / "备用金表.csv",
        ["备用金编号", "员工编号", "部门编号", "金额", "日期", "用途", "状态"],
        [["PC001", "E0001", "D01", "12.34", "2026-01-05", "差旅", "已核销"],
         ["PC002", "E0002", "D01", "0.01", "2026-01-06", "杂费", "已核销"],
         ["PC003", "E0003", "D01", "100", "2026-01-07", "差旅", "已核销"]],
    )
    assets = _assets(
        {
            "file": "备用金表.csv", "table": "备用金表", "pk": "备用金编号",
            "fields": _fields(("备用金编号", "text", False, "none"), ("员工编号", "text", False, "none"),
                              ("部门编号", "text", False, "none"), ("金额", "float", True, "none"),
                              ("日期", "date", False, "event"), ("用途", "text", False, "none"),
                              ("状态", "text", False, "none")),
        }
    )
    report = load_csv_dataset(src, tmp_path / "ent.sqlite", assets=assets)
    assert report["totals"]["imported"] == 3
    rows = _dump(tmp_path / "ent.sqlite", "ent_petty_cash")
    cents = sorted(r[3] for r in rows)
    assert cents == [1, 1234, 10000]  # 0.01→1、12.34→1234、100→10000（元×100）


# ---------------------------------------------------------------------------
# 隔离（不删除）：负金额 / 重复主键 / 孤儿外键 / 未来事件日期
# ---------------------------------------------------------------------------


def _employee_assets():
    return _assets(
        {
            "file": "部门维度表.csv", "table": "部门维度表", "pk": "部门编号",
            "fields": _fields(("部门编号", "text", False, "none"), ("部门名称", "text", False, "none")),
        },
        {
            "file": "员工信息表.csv", "table": "员工信息表", "pk": "员工编号",
            "fields": _fields(("员工编号", "text", False, "none"), ("姓名", "text", False, "none"),
                              ("部门编号", "text", False, "none"), ("入职日期", "date", False, "event"),
                              ("月薪", "float", True, "none")),
        },
    )


def test_negative_amount_is_quarantined_not_deleted(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    _write(src / "部门维度表.csv", ["部门编号", "部门名称"], [["D01", "财务部"]])
    _write(
        src / "员工信息表.csv",
        ["员工编号", "姓名", "部门编号", "入职日期", "月薪"],
        [["E0001", "张三", "D01", "2024-01-01", "1000.50"],
         ["E0002", "李四", "D01", "2024-02-01", "-5000"]],
    )
    report = load_csv_dataset(src, tmp_path / "ent.sqlite", assets=_employee_assets())
    emp = [t for t in report["tables"] if t["table"] == "员工信息表"][0]
    assert emp["imported"] == 1 and emp["quarantined"] == 1
    assert emp["reasons"]["amount_negative"] == 1
    q = _dump(tmp_path / "ent.sqlite", "ent_employee_quarantine")
    assert len(q) == 1
    assert q[0][1] == "amount_negative"  # reason
    assert q[0][0] == 3  # 源行号（表头=1）
    assert json.loads(q[0][2])["月薪"] == "-5000"  # 原始值保留
    assert len(_dump(tmp_path / "ent.sqlite", "ent_employee")) == 1  # 隔离不删除


def test_duplicate_pk_keeps_first_and_quarantines_rest(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    _write(src / "部门维度表.csv", ["部门编号", "部门名称"], [["D01", "财务部"]])
    _write(
        src / "员工信息表.csv",
        ["员工编号", "姓名", "部门编号", "入职日期", "月薪"],
        [["E0001", "张三", "D01", "2024-01-01", "1000"],
         ["E0001", "张三副本", "D01", "2024-01-01", "1000"],
         ["E0002", "李四", "D01", "2024-02-01", "2000"]],
    )
    report = load_csv_dataset(src, tmp_path / "ent.sqlite", assets=_employee_assets())
    emp = [t for t in report["tables"] if t["table"] == "员工信息表"][0]
    assert emp["imported"] == 2 and emp["quarantined"] == 1
    assert emp["reasons"]["pk_duplicate"] == 1
    kept = _dump(tmp_path / "ent.sqlite", "ent_employee")
    assert [r[0] for r in kept] == ["E0001", "E0002"]
    assert kept[0][1] == "张三"  # 保留首个
    q = _dump(tmp_path / "ent.sqlite", "ent_employee_quarantine")
    assert q[0][1] == "pk_duplicate"


def test_orphan_fk_is_quarantined(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    _write(src / "部门维度表.csv", ["部门编号", "部门名称"], [["D01", "财务部"]])
    _write(
        src / "员工信息表.csv",
        ["员工编号", "姓名", "部门编号", "入职日期", "月薪"],
        [["E0001", "张三", "D01", "2024-01-01", "1000"],
         ["E0002", "李四", "D99", "2024-02-01", "2000"]],  # D99 不存在
    )
    report = load_csv_dataset(src, tmp_path / "ent.sqlite", assets=_employee_assets())
    emp = [t for t in report["tables"] if t["table"] == "员工信息表"][0]
    assert emp["imported"] == 1 and emp["quarantined"] == 1
    assert emp["reasons"]["orphan_fk:部门编号"] == 1
    q = _dump(tmp_path / "ent.sqlite", "ent_employee_quarantine")
    assert q[0][1] == "orphan_fk:部门编号"
    assert json.loads(q[0][2])["部门编号"] == "D99"


def test_future_event_date_quarantined_but_planned_not(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    _write(src / "部门维度表.csv", ["部门编号", "部门名称"], [["D01", "财务部"]])
    _write(
        src / "员工信息表.csv",
        ["员工编号", "姓名", "部门编号", "入职日期", "月薪"],
        [["E0001", "张三", "D01", "2024-01-01", "1000"],
         ["E0002", "李四", "D01", "2099-01-01", "2000"]],  # 入职=未来事件日
    )
    report = load_csv_dataset(
        src, tmp_path / "ent.sqlite", assets=_employee_assets(),
        today=__import__("datetime").date(2026, 11, 10),
    )
    emp = [t for t in report["tables"] if t["table"] == "员工信息表"][0]
    assert emp["reasons"]["future_date"] == 1
    assert emp["imported"] == 1

    # 计划类日期（planned_time）不隔离
    _write(
        src / "商机表.csv",
        ["商机编号", "客户编号", "商机名称", "金额", "阶段", "赢单概率", "负责人编号", "预计成交", "创建日期"],
        [["OPP00001", "C0001", "试点", "100", "赢单", "0.5", "E0001", "2099-01-01", "2026-01-01"]],
    )
    _write(src / "客户信息表.csv", ["客户编号", "客户名称"], [["C0001", "甲公司"]])
    assets2 = _assets(
        *(_employee_assets()["tables"]),
        {"file": "客户信息表.csv", "table": "客户信息表", "pk": "客户编号",
         "fields": _fields(("客户编号", "text", False, "none"), ("客户名称", "text", False, "none"))},
        {
            "file": "商机表.csv", "table": "商机表", "pk": "商机编号",
            "fields": _fields(("商机编号", "text", False, "none"), ("客户编号", "text", False, "none"),
                              ("商机名称", "text", False, "none"), ("金额", "float", True, "none"),
                              ("阶段", "text", False, "none"), ("赢单概率", "float", False, "none"),
                              ("负责人编号", "text", False, "none"),
                              ("预计成交", "date", False, "planned"), ("创建日期", "date", False, "event")),
        },
    )
    report2 = load_csv_dataset(src, tmp_path / "ent2.sqlite", assets=assets2,
                               today=__import__("datetime").date(2026, 11, 10))
    opp = [t for t in report2["tables"] if t["table"] == "商机表"][0]
    assert opp["imported"] == 1 and opp["quarantined"] == 0  # 预计成交 2099 是计划日期，不隔离


# ---------------------------------------------------------------------------
# BOM / 幂等 / 守恒 / 失败不半成品
# ---------------------------------------------------------------------------


def test_bom_utf8_sig_parses(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    _write(src / "部门维度表.csv", ["部门编号", "部门名称"], [["D01", "财务部"]], bom=True)
    _write(
        src / "员工信息表.csv",
        ["员工编号", "姓名", "部门编号", "入职日期", "月薪"],
        [["E0001", "张三", "D01", "2024-01-01", "1000.5"]],
        bom=True,
    )
    report = load_csv_dataset(src, tmp_path / "ent.sqlite", assets=_employee_assets())
    assert report["totals"]["imported"] == 2
    dept = _dump(tmp_path / "ent.sqlite", "ent_dept_dim")
    assert dept[0][0] == "D01" and dept[0][1] == "财务部"  # BOM 未污染首列名/值


def test_report_counts_are_conserved(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    _write(src / "部门维度表.csv", ["部门编号", "部门名称"], [["D01", "财务部"], ["D02", "销售部"]])
    _write(
        src / "员工信息表.csv",
        ["员工编号", "姓名", "部门编号", "入职日期", "月薪"],
        [["E0001", "张三", "D01", "2024-01-01", "1000"],
         ["E0001", "重复", "D01", "2024-01-01", "1000"],
         ["E0002", "负薪", "D01", "2024-02-01", "-1"],
         ["E0003", "孤儿", "D99", "2024-02-01", "100"],
         ["E0004", "未来", "D02", "2099-02-01", "100"],
         ["E0005", "王五", "D02", "2024-03-01", "3000"]],
    )
    report = load_csv_dataset(src, tmp_path / "ent.sqlite", assets=_employee_assets(),
                              today=__import__("datetime").date(2026, 11, 10))
    for t in report["tables"]:
        assert t["imported"] + t["quarantined"] == t["rows_total"], t
    assert report["conservation_ok"] is True
    assert report["totals"]["rows_total"] == 8  # 2 部门 + 6 员工
    assert report["totals"]["imported"] + report["totals"]["quarantined"] == 8
    emp = [t for t in report["tables"] if t["table"] == "员工信息表"][0]
    assert emp["imported"] == 2 and emp["quarantined"] == 4


def test_import_is_idempotent(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    _write(src / "部门维度表.csv", ["部门编号", "部门名称"], [["D01", "财务部"]])
    _write(
        src / "员工信息表.csv",
        ["员工编号", "姓名", "部门编号", "入职日期", "月薪"],
        [["E0001", "张三", "D01", "2024-01-01", "1000"],
         ["E0002", "坏行", "D01", "2024-02-01", "-5"]],
    )
    db = tmp_path / "ent.sqlite"
    r1 = load_csv_dataset(src, db, assets=_employee_assets())
    dump1 = (_dump(db, "ent_employee"), _dump(db, "ent_employee_quarantine"))
    r2 = load_csv_dataset(src, db, assets=_employee_assets())
    dump2 = (_dump(db, "ent_employee"), _dump(db, "ent_employee_quarantine"))
    assert dump1 == dump2  # 幂等：重复跑结果一致
    assert r1["totals"] == r2["totals"]


def test_failure_produces_no_half_baked_db(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    _write(src / "部门维度表.csv", ["部门编号", "部门名称"], [["D01", "财务部"]])
    # 缺 员工信息表.csv → 应抛错且不留下半成品库
    db = tmp_path / "ent.sqlite"
    with pytest.raises(ImportError):
        load_csv_dataset(src, db, assets=_employee_assets())
    assert not db.exists(), "失败不得产出半成品库"


# ---------------------------------------------------------------------------
# 两条链表：销售回款、费用报销
# ---------------------------------------------------------------------------

CHAIN_ASSETS = _assets(
    {"file": "客户信息表.csv", "table": "客户信息表", "pk": "客户编号",
     "fields": _fields(("客户编号", "text", False, "none"), ("客户名称", "text", False, "none"),
                       ("区域", "text", False, "none"), ("年贡献额", "float", True, "none"))},
    {"file": "销售合同表.csv", "table": "销售合同表", "pk": "合同编号",
     "fields": _fields(("合同编号", "text", False, "none"), ("客户编号", "text", False, "none"),
                       ("金额", "float", True, "none"), ("签署日期", "date", False, "event"),
                       ("开始日期", "date", False, "event"), ("结束日期", "date", False, "planned"),
                       ("状态", "text", False, "none"))},
    {"file": "回款记录表.csv", "table": "回款记录表", "pk": "回款编号",
     "fields": _fields(("回款编号", "text", False, "none"), ("合同编号", "text", False, "none"),
                       ("客户编号", "text", False, "none"), ("金额", "float", True, "none"),
                       ("应收日期", "date", False, "planned"), ("实收日期", "date", False, "event"),
                       ("状态", "text", False, "none"))},
    {"file": "费用类别表.csv", "table": "费用类别表", "pk": "费用类别编号",
     "fields": _fields(("费用类别编号", "text", False, "none"), ("费用类别名称", "text", False, "none"),
                       ("单日上限", "float", True, "none"))},
    {"file": "费用报销表.csv", "table": "费用报销表", "pk": "报销编号",
     "fields": _fields(("报销编号", "text", False, "none"), ("员工编号", "text", False, "none"),
                       ("费用类别编号", "text", False, "none"), ("金额", "float", True, "none"),
                       ("申请日期", "date", False, "event"), ("状态", "text", False, "none"))},
    {"file": "报销明细表.csv", "table": "报销明细表", "pk": "明细编号",
     "fields": _fields(("明细编号", "text", False, "none"), ("报销编号", "text", False, "none"),
                       ("项目", "text", False, "none"), ("数量", "int", False, "none"),
                       ("单价", "float", True, "none"), ("金额", "float", True, "none"),
                       ("日期", "date", False, "event"))},
    {"file": "发票台账表.csv", "table": "发票台账表", "pk": "发票编号",
     "fields": _fields(("发票编号", "text", False, "none"), ("发票号码", "text", False, "none"),
                       ("报销编号", "text", False, "none"), ("金额", "float", True, "none"),
                       ("开票日期", "date", False, "event"), ("状态", "text", False, "none"))},
)


def test_two_chains_import_end_to_end(tmp_path: Path) -> None:
    """销售回款链（客户→合同→回款）与费用报销链（类别→报销→明细→发票）跑通。"""
    src = tmp_path / "data"
    src.mkdir()
    _write(src / "客户信息表.csv", ["客户编号", "客户名称", "区域", "年贡献额"],
           [["C0001", "甲公司", "华东", "100000"]])
    _write(src / "销售合同表.csv", ["合同编号", "客户编号", "金额", "签署日期", "开始日期", "结束日期", "状态"],
           [["CT00001", "C0001", "50000.50", "2026-01-01", "2026-01-01", "2026-12-31", "执行中"]])
    _write(src / "回款记录表.csv", ["回款编号", "合同编号", "客户编号", "金额", "应收日期", "实收日期", "状态"],
           [["CP00001", "CT00001", "C0001", "20000", "2026-02-01", "2026-02-05", "已收"],
            ["CP00002", "CT99999", "C0001", "100", "2026-02-01", "2026-02-05", "已收"]])  # 孤儿合同
    _write(src / "费用类别表.csv", ["费用类别编号", "费用类别名称", "单日上限"],
           [["EC01", "差旅", "2000"]])
    _write(src / "费用报销表.csv", ["报销编号", "员工编号", "费用类别编号", "金额", "申请日期", "状态"],
           [["C00001", "E0001", "EC01", "800.25", "2026-01-10", "已支付"],
            ["C00002", "E0001", "EC99", "100", "2026-01-11", "已支付"]])  # 孤儿类别
    _write(src / "报销明细表.csv", ["明细编号", "报销编号", "项目", "数量", "单价", "金额", "日期"],
           [["L00001", "C00001", "打车", "2", "100.125", "200.25", "2026-01-10"],
            ["L00002", "C99999", "打车", "1", "10", "10", "2026-01-10"]])  # 孤儿报销
    _write(src / "发票台账表.csv", ["发票编号", "发票号码", "报销编号", "金额", "开票日期", "状态"],
           [["IV000001", "INV-1", "C00001", "800.25", "2026-01-09", "已认证"],
            ["IV000002", "INV-2", "C99999", "10", "2026-01-09", "已认证"]])  # 孤儿报销
    report = load_csv_dataset(src, tmp_path / "ent.sqlite", assets=CHAIN_ASSETS,
                              today=__import__("datetime").date(2026, 11, 10))
    by = {t["table"]: t for t in report["tables"]}
    # 销售回款链
    assert by["客户信息表"]["imported"] == 1
    assert by["销售合同表"]["imported"] == 1
    assert by["回款记录表"]["imported"] == 1 and by["回款记录表"]["quarantined"] == 1
    # 费用报销链
    assert by["费用类别表"]["imported"] == 1
    assert by["费用报销表"]["imported"] == 1 and by["费用报销表"]["quarantined"] == 1
    assert by["报销明细表"]["imported"] == 1 and by["报销明细表"]["quarantined"] == 1
    assert by["发票台账表"]["imported"] == 1 and by["发票台账表"]["quarantined"] == 1
    assert report["conservation_ok"] is True
    # 金额入账为整数分
    recv = _dump(tmp_path / "ent.sqlite", "ent_payment_received")
    assert recv[0][3] == 2000000  # 20000 元 → 2000000 分
    claim = _dump(tmp_path / "ent.sqlite", "ent_expense_claim")
    assert claim[0][3] == 80025  # 800.25 元 → 80025 分
