"""K2 维度值中文标签测试（ent_dept_dim / ent_region_dim 只读映射）。

回执约束：dept/region 映射、映射表缺失不编造（labels 空 + limitations 说明）、
rows 取值与既有 oracle 完全一致（仍是代码）、assistant 纯透传、
未知维度无伪映射。表名走白名单常量、取值参数化。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from aiyykf.analysis.enterprise_assistant import answer as run_assistant
from aiyykf.analysis.enterprise_query import (
    DIMENSION_LABEL_SOURCES,
    query,
)
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget

PERIOD = {"start": "2026-02-01", "end": "2026-03-01"}

CLAIM_ROWS = [
    ("e1", "u1", "D03", "c1", 8000, "2026-02-03", "已付", "a1", "2026-02-10", "f1"),
    ("e2", "u2", "D05", "c1", 5000, "2026-02-14", "已付", "a1", "2026-02-20", "f2"),
    ("e3", "u3", "D03", "c2", 3000, "2026-01-15", "已付", "a2", "2026-01-20", "f3"),
]
DEPT_ROWS = [("D03", "财务部", "", "CC-FIN", "总部", "E9003", 10, 100), ("D05", "人力资源部", "", "CC-HR", "成都", "E9005", 8, 80)]
REGION_ROWS = [("R01", "西南", "华中", "成都"), ("R02", "华北", "华中", "北京")]


def _db(tmp_path: Path, *, with_dept_dim: bool = True, with_region_dim: bool = True) -> Path:
    db = tmp_path / "ent.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute(
        'CREATE TABLE "ent_expense_claim" ('
        '"报销编号" TEXT, "员工编号" TEXT, "部门编号" TEXT, "费用类别编号" TEXT,'
        ' "金额" INTEGER, "申请日期" TEXT, "状态" TEXT, "审批人" TEXT,'
        ' "付款日期" TEXT, "发票号码" TEXT)'
    )
    conn.executemany('INSERT INTO "ent_expense_claim" VALUES (?,?,?,?,?,?,?,?,?,?)', CLAIM_ROWS)
    conn.execute('CREATE TABLE "ent_customer" ("客户编号" TEXT, "客户名称" TEXT, "区域" TEXT)')
    conn.executemany(
        'INSERT INTO "ent_customer" VALUES (?,?,?)',
        [("u1", "云栖零售", "R01"), ("u2", "北岭商贸", "R02"), ("u3", "南川电子", "R01")],
    )
    if with_dept_dim:
        conn.execute(
            'CREATE TABLE "ent_dept_dim" ("部门编号" TEXT, "部门名称" TEXT, "上级部门" TEXT,'
            ' "成本中心" TEXT, "所在地" TEXT, "负责人编号" TEXT, "编制人数" INTEGER, "年度预算" INTEGER)'
        )
        conn.executemany('INSERT INTO "ent_dept_dim" VALUES (?,?,?,?,?,?,?,?)', DEPT_ROWS)
    if with_region_dim:
        conn.execute(
            'CREATE TABLE "ent_region_dim" ("区域编号" TEXT, "区域名称" TEXT, "大区" TEXT, "城市" TEXT)'
        )
        conn.executemany('INSERT INTO "ent_region_dim" VALUES (?,?,?,?)', REGION_ROWS)
    conn.commit()
    conn.close()
    return db


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="demo",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset({"employee"}),
        ),
        release_id="k2",
        trace_id="t-k2",
        budget=Budget(),
    )


def test_department_labels_are_mapped(tmp_path: Path) -> None:
    out = query(
        "expense", ["claim_amount"], dict(PERIOD),
        group_by=["department"], db_path=_db(tmp_path),
    )
    assert out["dimension_labels"] == {
        "department": {"D03": "财务部", "D05": "人力资源部"}
    }


def test_region_labels_are_mapped(tmp_path: Path) -> None:
    out = query(
        "customer", ["customer_count"], dict(PERIOD),
        group_by=["region"], db_path=_db(tmp_path),
    )
    assert out["dimension_labels"] == {"region": {"R01": "西南", "R02": "华北"}}


def test_missing_mapping_table_is_not_fabricated(tmp_path: Path) -> None:
    out = query(
        "expense", ["claim_amount"], dict(PERIOD),
        group_by=["department"], db_path=_db(tmp_path, with_dept_dim=False),
    )
    assert out["dimension_labels"] == {}  # 不编造
    assert any("映射表缺失" in x for x in out["limitations"])
    assert any("不编造" in x for x in out["limitations"])


def test_rows_stay_codes_and_match_oracle(tmp_path: Path) -> None:
    """labels 纯新增：rows 取值与既有 oracle 完全一致（仍是代码）。"""
    out = query(
        "expense", ["claim_amount"], dict(PERIOD),
        group_by=["department"], db_path=_db(tmp_path),
    )
    assert out["rows"] == [
        {"department": "D03", "claim_amount": 8000},
        {"department": "D05", "claim_amount": 5000},
    ]
    assert out["totals"]["claim_amount"] == 13000  # 1 月的 3000 不计入


def test_assistant_passes_dimension_labels_through(tmp_path: Path) -> None:
    resp = run_assistant(
        "", _ctx(),
        data_request={
            "subject": "expense",
            "metrics": ["claim_amount"],
            "period": dict(PERIOD),
            "group_by": ["department"],
        },
        database_path=_db(tmp_path),
    )
    assert resp.data is not None
    facts = resp.data["facts"]
    assert facts["dimension_labels"] == {
        "department": {"D03": "财务部", "D05": "人力资源部"}
    }
    assert facts["rows"][0]["department"] == "D03"  # rows 不变


def test_unknown_dimension_gets_no_fake_mapping(tmp_path: Path) -> None:
    """白名单未登记的维度（category）：无伪映射 + 说明。"""
    assert "category" not in DIMENSION_LABEL_SOURCES
    out = query(
        "expense", ["claim_amount"], dict(PERIOD),
        group_by=["category"], db_path=_db(tmp_path),
    )
    assert "category" not in out["dimension_labels"]
    assert any("白名单未登记" in x for x in out["limitations"])
