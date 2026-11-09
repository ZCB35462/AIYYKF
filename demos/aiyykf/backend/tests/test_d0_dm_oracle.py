"""D0 Task 4 oracle（test-only 微任务）：独立核数 + 缺失侧语义红灯捕获。

验收锚点（对应 18-D0 计划 Task 4，本轮只写测试、不动生产代码）：

- 期望值只用 sqlite3 对 cash_events 原始事件求和（支付和、退款和、支付−退款），
  **不 import 编译器公式/聚合表达式**算期望；catalog/context 构造沿用
  test_d0_dm_query_boundary.py 的模式。
- query_metrics 的 M01/M02/M03 必须与独立期望完全一致（retail-demo-v1，
  2026-02 期间，Asia/Shanghai 左闭右开）。
- 缺失侧（复制库后删 dm_payment_daily 视图 / 清空其支付侧行）不得伪装完整：
  要么显式失败（如 DM_UNAVAILABLE），要么 status 非 completed 或
  limitations 明确承认不完整 —— 不允许把缺失侧补 0 后给出看似完整的净值。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

# 仅取异常类型用于判定“显式失败”；期望值不使用任何编译器公式。
from aiyykf.analysis.compiler import CompileError
from aiyykf.analysis.executor import ExecutionError, query_metrics
from aiyykf.analysis.query_spec import QuerySpec
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}

# 结果自认不完整时的 limitation 标记族（沿用现有 limitation 用语）
_INCOMPLETE_MARKERS = (
    "不完整",
    "未加工",
    "不等于业务为 0",
    "非实际零",
    "不可认定",
    "缺失",
    "缺 DM",
    "不可用",
    "DM_UNAVAILABLE",
    "insufficient",
)


# ---------------------------------------------------------------------------
# fixtures（catalog/context 模式与 test_d0_dm_query_boundary.py 一致）
# ---------------------------------------------------------------------------


@pytest.fixture
def catalog():
    from aiyykf.analysis.catalog import load_catalog

    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    return load_catalog(path)


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-dm-oracle",
        budget=Budget(),
    )


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    return manifest.database_path


# ---------------------------------------------------------------------------
# 独立核数：只读 cash_events 原始事件
# ---------------------------------------------------------------------------


def _raw_event_sums(db: Path) -> tuple[int, int]:
    """独立核数：期间内支付和、退款和（分）。只查原始事件，不借编译器公式。

    期间语义与口径一致：business_date = substr(occurred_at, 1, 10)，
    Asia/Shanghai 左闭右开 [2026-02-01, 2026-03-01)。
    """
    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT "
            "COALESCE(SUM(CASE WHEN event_type='payment' THEN amount_cent ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN event_type='refund' THEN amount_cent ELSE 0 END), 0) "
            "FROM cash_events "
            "WHERE substr(occurred_at, 1, 10) >= '2026-02-01' "
            "AND substr(occurred_at, 1, 10) < '2026-03-01'"
        ).fetchone()
    finally:
        conn.close()
    return int(row[0]), int(row[1])


def _run_m01_m02_m03(db: Path, ctx, catalog, *, dataset_id: str):
    """调用主问数；显式失败原样返回异常对象，交断言统一判定。"""
    try:
        return query_metrics(
            QuerySpec(metric_ids=["M01", "M02", "M03"], period=FEB),
            ctx,
            database_path=db,
            dataset_id=dataset_id,
            catalog=catalog,
        )
    except (CompileError, ExecutionError) as exc:
        return exc


def _assert_not_falsely_complete(outcome, *, case: str) -> None:
    """缺失侧不得伪装完整：显式失败，或结果自认不完整。"""
    if isinstance(outcome, (CompileError, ExecutionError)):
        # 显式失败（如 DM_UNAVAILABLE）本身就是非伪装完整
        assert outcome.code, f"{case}: 显式失败缺错误码: {outcome!r}"
        return
    joined = " | ".join(outcome.limitations)
    assert outcome.status != "completed" or any(m in joined for m in _INCOMPLETE_MARKERS), (
        f"{case}: 缺失侧被伪装成完整结果 —— "
        f"status={outcome.status}, totals={outcome.totals}, limitations={outcome.limitations}"
    )


def _copy_db(src: Path, dst: Path) -> None:
    with sqlite3.connect(src) as s, sqlite3.connect(dst) as d:
        s.backup(d)


# ---------------------------------------------------------------------------
# 独立核数：M01/M02/M03 与原始事件手算一致
# ---------------------------------------------------------------------------


def test_m03_matches_raw_event_oracle(retail_db, ctx, catalog):
    expected_payment, expected_refund = _raw_event_sums(retail_db)
    expected_net = expected_payment - expected_refund
    # 保证核数不是空跑：2 月有真实的支付与退款（含跨期退款）
    assert expected_payment > 0
    assert expected_refund > 0

    result = _run_m01_m02_m03(retail_db, ctx, catalog, dataset_id="retail-demo-v1")
    assert not isinstance(result, (CompileError, ExecutionError)), result
    assert result.status == "completed"
    assert result.totals["M01"] == expected_payment
    assert result.totals["M02"] == expected_refund
    assert result.totals["M03"] == expected_net


# ---------------------------------------------------------------------------
# 缺失侧：不伪装完整、不把缺失补 0 再给出净值
# ---------------------------------------------------------------------------


def test_missing_payment_view_is_not_falsely_complete(retail_db, tmp_path, ctx, catalog):
    """支付视图整体缺失：显式失败或结果自认不完整。"""
    legacy = tmp_path / "no-payment-view.sqlite"
    _copy_db(retail_db, legacy)
    with sqlite3.connect(legacy) as db:
        db.execute("DROP VIEW dm_payment_daily")
        db.commit()

    outcome = _run_m01_m02_m03(legacy, ctx, catalog, dataset_id="no-payment-view")
    _assert_not_falsely_complete(outcome, case="缺 dm_payment_daily 视图")


def test_empty_payment_rows_are_not_falsely_complete(retail_db, tmp_path, ctx, catalog):
    """支付侧行被清空（视图在、源事件在）：不得按 0 支付算出完整净值。"""
    isolated = tmp_path / "payment-side-empty.sqlite"
    _copy_db(retail_db, isolated)
    with sqlite3.connect(isolated) as db:
        # 清空 dm_payment_daily 的支付侧行（其投影源为 ads_cash_metric）
        db.execute("DELETE FROM ads_cash_metric WHERE metric_id IN ('M01', 'M04')")
        db.commit()
    # 支付侧确实为空、退款侧仍有事实 —— 样例本身有效
    with sqlite3.connect(isolated) as db:
        assert db.execute("SELECT COUNT(*) FROM dm_payment_daily").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM dm_refund_daily").fetchone()[0] > 0

    outcome = _run_m01_m02_m03(isolated, ctx, catalog, dataset_id="payment-side-empty")
    _assert_not_falsely_complete(outcome, case="支付侧行被清空")
    # 精确语义：缺失支付侧 → insufficient_evidence；基数/净值留空，不补 0。
    assert not isinstance(outcome, (CompileError, ExecutionError)), outcome
    assert outcome.status == "insufficient_evidence"
    assert outcome.totals["M01"] is None
    assert outcome.totals["M02"] == _raw_event_sums(retail_db)[1]
    assert outcome.totals["M03"] is None
    assert any("缺失" in x for x in outcome.limitations)


def test_zero_valued_rows_are_real_zero_not_missing(retail_db, tmp_path, ctx, catalog):
    """0 值行是真零：行在（值为 0）≠ 缺行 —— 不得触发缺失侧语义。"""
    isolated = tmp_path / "payment-zeroed.sqlite"
    _copy_db(retail_db, isolated)
    with sqlite3.connect(isolated) as db:
        db.execute("UPDATE ads_cash_metric SET metric_value = 0 WHERE metric_id IN ('M01','M04')")
        db.commit()
    # 行还在、值为 0 —— 与「删行」是两种完全不同的事实状态
    with sqlite3.connect(isolated) as db:
        assert db.execute("SELECT COUNT(*) FROM dm_payment_daily").fetchone()[0] > 0

    outcome = _run_m01_m02_m03(isolated, ctx, catalog, dataset_id="payment-zeroed")
    assert not isinstance(outcome, (CompileError, ExecutionError)), outcome
    assert outcome.status == "completed"
    assert outcome.totals["M01"] == 0  # 真零，不是 None
    expected_refund = _raw_event_sums(retail_db)[1]
    assert outcome.totals["M02"] == expected_refund
    assert outcome.totals["M03"] == -expected_refund  # 真零 − 退款

    grouped = query_metrics(
        QuerySpec(metric_ids=["M01"], period=FEB, group_by=["channel"]),
        ctx,
        database_path=isolated,
        dataset_id="payment-zeroed",
        catalog=catalog,
    )
    assert grouped.rows
    assert all(r["M01"] == 0 for r in grouped.rows)  # 真零行保留 0


def test_grouped_missing_side_stays_none_not_zero(retail_db, tmp_path, ctx, catalog):
    """分组行：缺失支付侧留空 None 不补 0，净收款同行留空，退款侧不动。"""
    isolated = tmp_path / "grouped-missing-pay.sqlite"
    _copy_db(retail_db, isolated)
    with sqlite3.connect(isolated) as db:
        db.execute("DELETE FROM ads_cash_metric WHERE metric_id IN ('M01','M04')")
        db.commit()

    result = query_metrics(
        QuerySpec(metric_ids=["M01", "M02", "M03"], period=FEB, group_by=["channel"]),
        ctx,
        database_path=isolated,
        dataset_id="grouped-missing-pay",
        catalog=catalog,
    )
    assert result.status == "insufficient_evidence"
    assert result.rows
    for row in result.rows:
        assert row["M01"] is None, row  # 缺失支付侧不是 0
        assert row["M03"] is None, row  # 缺一侧不给净值
        assert row["M02"] is not None, row  # 真实退款侧不动

# ---------------------------------------------------------------------------
# Review Focus #2 手工样例：一笔支付对两笔退款，不许被关联放大
# ---------------------------------------------------------------------------


def test_two_refunds_do_not_amplify_one_payment(
    retail_db: Path, ctx, catalog
) -> None:
    """10000 支付 + 1000/2000 两笔退款 → 净收 7000，且分组合计同样是 7000。

    手工改写 ADS 的指标行（DM 视图是 ADS 的只读投影），把计划里的样例
    变成可执行的断言：如果支付与退款被放进同一条 SQL 里 JOIN，
    一笔支付会对上两笔退款，净收会被算成 10000-3000 之外的错值。
    """
    with sqlite3.connect(retail_db) as conn:
        conn.execute("DELETE FROM ads_cash_metric")
        conn.executemany(
            "INSERT INTO ads_cash_metric (metric_id, business_date, region_code, "
            "channel, branch_code, store_code, sku_code, metric_value, event_count, "
            "caliber_version) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                ("M01", "2026-02-05", "CN-EAST", "online", "ALL", "ALL", "ALL", 10_000, 1, "1.0.0"),
                ("M02", "2026-02-06", "CN-EAST", "online", "ALL", "ALL", "ALL", 1_000, 1, "1.0.0"),
                ("M02", "2026-02-07", "CN-EAST", "online", "ALL", "ALL", "ALL", 2_000, 1, "1.0.0"),
            ],
        )

    spec = QuerySpec(metric_ids=["M01", "M02", "M03"], period=FEB)
    result = query_metrics(
        spec, ctx, database_path=retail_db, dataset_id="two-refunds", catalog=catalog
    )
    assert result.totals["M01"] == 10_000
    assert result.totals["M02"] == 3_000
    assert result.totals["M03"] == 7_000
