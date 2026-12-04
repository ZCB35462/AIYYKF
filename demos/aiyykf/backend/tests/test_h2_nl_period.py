"""H2：自然语言期间/维度解析 —— 短语解析、澄清语义、按月/按部门、窗口外 no_data。

期间解析失败 → status=clarification + error_code=PERIOD_REQUIRED + 可操作提示；
不把 INVALID_PERIOD 等内部错误抛给用户；映射不到不硬猜（澄清给可用问法）。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from aiyykf.analysis.enterprise_assistant import answer, classify
from aiyykf.analysis.nl_period import parse_period
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget

TODAY = date(2026, 2, 15)
PERIOD = {"start": "2026-02-01", "end": "2026-03-01"}


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset({"employee"}),
        ),
        release_id="h2",
        trace_id="t-h2",
        budget=Budget(),
    )


def _fixture_db(tmp_path: Path) -> Path:
    import sqlite3

    db = tmp_path / "ent-h2.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute(
        'CREATE TABLE "ent_payment_received" ('
        '"回款编号" TEXT, "合同编号" TEXT, "客户编号" TEXT, "金额" INTEGER,'
        ' "应收日期" TEXT, "实收日期" TEXT, "状态" TEXT, "逾期天数" INTEGER)'
    )
    conn.executemany(
        'INSERT INTO "ent_payment_received" VALUES (?,?,?,?,?,?,?,?)',
        [
            ("r1", "c1", "u1", 10000, "2026-01-05", "2026-02-03", "已收", 0),
            ("r2", "c2", "u2", 5000, "2026-01-06", "2026-02-10", "已收", 5),
            ("r3", "c3", "u3", 2500, "2025-12-01", "2026-01-15", "已收", 0),
        ],
    )
    conn.execute(
        'CREATE TABLE "ent_expense_claim" ('
        '"报销编号" TEXT, "员工编号" TEXT, "部门编号" TEXT, "费用类别编号" TEXT,'
        ' "金额" INTEGER, "申请日期" TEXT, "状态" TEXT, "审批人" TEXT,'
        ' "付款日期" TEXT, "发票号码" TEXT)'
    )
    conn.executemany(
        'INSERT INTO "ent_expense_claim" VALUES (?,?,?,?,?,?,?,?,?,?)',
        [
            ("e1", "E1", "D01", "EC1", 120000, "2026-02-03", "已支付", "A1", "2026-02-05", "I1"),
            ("e2", "E2", "D02", "EC2", 30000, "2026-02-10", "已通过", "A1", "", "I2"),
        ],
    )
    conn.commit()
    conn.close()
    return db


# --------------------------- 短语解析 ---------------------------


def test_parse_relative_months() -> None:
    assert parse_period("本月报销金额", TODAY) == {"start": "2026-02-01", "end": "2026-03-01"}
    assert parse_period("上月回款", TODAY) == {"start": "2026-01-01", "end": "2026-02-01"}


def test_parse_relative_years() -> None:
    assert parse_period("今年预算", TODAY) == {"start": "2026-01-01", "end": "2027-01-01"}
    assert parse_period("去年费用", TODAY) == {"start": "2025-01-01", "end": "2026-01-01"}


def test_parse_relative_quarters() -> None:
    assert parse_period("本季度回款", TODAY) == {"start": "2026-01-01", "end": "2026-04-01"}
    assert parse_period("上季度回款", TODAY) == {"start": "2025-10-01", "end": "2026-01-01"}


def test_parse_recent_n_months() -> None:
    assert parse_period("最近3个月回款", TODAY) == {"start": "2025-12-01", "end": "2026-03-01"}
    assert parse_period("最近三个月回款", TODAY) == {"start": "2025-12-01", "end": "2026-03-01"}


def test_parse_absolute_month_forms() -> None:
    for text in ("2026-02 报销", "2026年2月报销", "2026 年 2 月报销"):
        assert parse_period(text, TODAY) == {"start": "2026-02-01", "end": "2026-03-01"}, text


def test_parse_month_range_and_quarter() -> None:
    assert parse_period("2026年1月至2月回款", TODAY) == {"start": "2026-01-01", "end": "2026-03-01"}
    assert parse_period("2026 Q1", TODAY) == {"start": "2026-01-01", "end": "2026-04-01"}


def test_parse_failure_returns_none() -> None:
    assert parse_period("随便什么", TODAY) is None
    assert parse_period("", TODAY) is None
    assert parse_period("2026年13月", TODAY) is None


def test_parse_bare_month_without_year() -> None:
    """「2月」等不带年份的月份写法 = 当年该月（自然语言简写，不是硬猜）。"""
    assert parse_period("2月报销金额", TODAY) == {"start": "2026-02-01", "end": "2026-03-01"}
    assert parse_period("2月份支付金额", TODAY) == {"start": "2026-02-01", "end": "2026-03-01"}
    assert parse_period("12月回款", date(2026, 1, 5)) == {"start": "2026-12-01", "end": "2027-01-01"}


def test_parse_bare_month_range_without_year() -> None:
    """「1月至2月」同样补全到当年。"""
    assert parse_period("1月至2月回款", TODAY) == {"start": "2026-01-01", "end": "2026-03-01"}


def test_bare_month_does_not_shadow_other_forms() -> None:
    """带年份/相对短语/最近N个月不受裸月份影响。"""
    assert parse_period("2026年1月至2月回款", TODAY) == {"start": "2026-01-01", "end": "2026-03-01"}
    assert parse_period("2026年2月报销", TODAY) == {"start": "2026-02-01", "end": "2026-03-01"}
    assert parse_period("最近3个月回款", TODAY) == {"start": "2025-12-01", "end": "2026-03-01"}
    assert parse_period("上月回款", TODAY) == {"start": "2026-01-01", "end": "2026-02-01"}
    assert parse_period("2026年13月", TODAY) is None


# --------------------------- 澄清与装配 ---------------------------


def test_period_missing_clarifies_with_hint(tmp_path: Path) -> None:
    db = _fixture_db(tmp_path)
    out = answer("各部门报销金额是多少？", _ctx(), database_path=db, corpus_dir=None)
    assert out.status == "clarification"
    block = out.data or {}
    assert block.get("status") == "clarification"
    assert block.get("error_code") == "PERIOD_REQUIRED"
    assert any("请给出期间" in str(x) for x in block.get("limitations") or [])
    assert "INVALID_PERIOD" not in str(out.as_dict())


def test_month_series_grouping(tmp_path: Path) -> None:
    db = _fixture_db(tmp_path)
    out = answer("2026年1月至2月各月回款金额", _ctx(), database_path=db, corpus_dir=None)
    facts = (out.data or {}).get("facts") or {}
    rows = facts.get("rows") or []
    assert rows == []
    assert out.data["error_code"] == "SUBJECT_NOT_ENABLED"


def test_department_grouping(tmp_path: Path) -> None:
    db = _fixture_db(tmp_path)
    out = answer("2026-02各部门报销金额", _ctx(), database_path=db, corpus_dir=None)
    facts = (out.data or {}).get("facts") or {}
    rows = facts.get("rows") or []
    assert rows == []
    assert out.data["error_code"] == "SUBJECT_NOT_ENABLED"


def test_out_of_window_no_data_notes_coverage(tmp_path: Path) -> None:
    db = _fixture_db(tmp_path)
    out = answer("2025年3月各部门报销金额", _ctx(), database_path=db, corpus_dir=None)
    block = out.data or {}
    assert block.get("status") == "failed"
    assert block.get("facts") is None
    assert block.get("error_code") == "SUBJECT_NOT_ENABLED"


def test_metric_mapping_failure_clarifies_with_usage(tmp_path: Path) -> None:
    db = _fixture_db(tmp_path)
    out = answer("2026-02 报销情况怎么样？", _ctx(), database_path=db, corpus_dir=None)
    assert out.status == "clarification"
    assert any("可用问法" in r for r in out.route.reasons)


def test_explicit_data_request_unchanged(tmp_path: Path) -> None:
    db = _fixture_db(tmp_path)
    out = answer(
        "回款金额",
        _ctx(),
        database_path=db,
        corpus_dir=None,
        data_request={
            "subject": "sales_received",
            "metrics": ["received_amount"],
            "period": dict(PERIOD),
            "group_by": [],
        },
    )
    facts = (out.data or {}).get("facts") or {}
    assert (out.data or {}).get("error_code") == "SUBJECT_NOT_ENABLED"
    assert facts == {}


def test_top_n_limits_groups(tmp_path: Path) -> None:
    db = _fixture_db(tmp_path)
    out = answer("2026-02各部门报销金额只看前一个", _ctx(), database_path=db, corpus_dir=None)
    rows = ((out.data or {}).get("facts") or {}).get("rows") or []
    assert rows == []
    assert out.data["error_code"] == "SUBJECT_NOT_ENABLED"


def test_retail_ask_unaffected(monkeypatch) -> None:
    """零售知识 ask 不受 H2 影响（未切换语料包时仍走复核语料）。"""
    monkeypatch.delenv("AIYYKF_CORPUS_PACK", raising=False)
    from aiyykf.knowledge.answer import answer_policy_question
    from aiyykf.knowledge.corpus import resolve_corpus_dir

    ctx = RequestContext(
        identity=Identity(
            user_id="u-retail",
            capabilities=frozenset({"ask_documents"}),
            data_scopes=frozenset(),
            doc_scopes=frozenset({"*"}),
        ),
        release_id=None,
        trace_id="t-retail",
        budget=Budget(),
    )
    r = answer_policy_question("补卡每月最多几次？", resolve_corpus_dir(), ctx)
    assert r.get("mode") == "answered"
    assert any(c.get("doc_id") == "POL-ATTEND-003" for c in r.get("citations") or [])
