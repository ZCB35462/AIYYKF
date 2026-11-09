"""M1-S03：两张 DM 的结构化计划与派生指标（分别聚合、全外对齐、不造假净额）。

核心口径（计划 20 Task S03 / Review Focus #2、#3）：
- 100 元支付 − 10/20 元退款 = 70 元：**分别聚合再相减** ——
  一支付多退款 JOIN 放大、宽表二次累计都是禁止路径；
- 缺失 ≠ 真实 0：某渠道只在一侧出现时分组不丢、缺失不补零；
- 部分失败/水位不齐/跨口径版本/无权/去重跨组/比率/库存：
  **正确值或明确拒绝**，绝不静默出数。

计划只接受语义注册里已发布且授权的指标/字段/算子/维度；编译产物
逐条过 D0 DM AST 白名单（guard_chatbi_compiled）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.compiler import CompileError
from aiyykf.analysis.query_plan import (
    ControlledPlan,
    DerivedStep,
    PlanError,
    build_plan,
    compile_plan,
    execute_plan,
)
from aiyykf.analysis.reconcile import SideResult, reconcile
from aiyykf.analysis.semantic_registry import SemanticRegistryError, load_semantic_model
from aiyykf.analysis.sql_guard import guard_chatbi_compiled
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.releases import ReleaseManifest

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}
JAN = {"start": "2026-01-01", "end": "2026-02-01", "tz": "Asia/Shanghai"}
JAN_FEB = {"start": "2026-01-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}


def _ctx(scopes: frozenset[str] | set[str] = frozenset({"CN-ALL"}),
         caps: frozenset[str] | set[str] = frozenset({"run_analysis"})) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset(caps),
            data_scopes=frozenset(scopes),
        ),
        release_id="rel-m1",
        trace_id="t-m1-s03",
    )


def _release() -> ReleaseManifest:
    return ReleaseManifest(
        release_id="rel-m1",
        candidate_hash="c" * 64,
        revision=1,
        state="active",
        created_by="admin",
        created_at=0.0,
    )


def _model():
    return load_semantic_model()


# ---------------------------------------------------------------------------
# 隔离库：原始事件 → D0 分层加工 → 已发布 DM 视图（独立 oracle 在现金事件上）
# ---------------------------------------------------------------------------


def _event_db(tmp_path: Path, payments: list[tuple], refunds: list[tuple]) -> Path:
    """generate(retail-demo-v1) 后重写现金事件并重建分层；DM 视图保持发布定义。"""
    from aiyykf.data.generator import GeneratorConfig, generate
    from aiyykf.data.transform import build_all, caliber_rules_from_catalog

    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    db = manifest.database_path
    conn = sqlite3.connect(str(db))
    for table in (
        "cash_events", "inventory_events",
        "ods_cash_events", "ods_inventory_events",
        "dwd_cash_fact", "dwd_inventory_fact",
        "dws_cash_daily_dim", "dws_inventory_daily_dim",
        "ads_cash_metric", "ads_inventory_metric",
    ):
        conn.execute(f"DELETE FROM {table}")
    rows = []
    for eid, amount, occurred, channel in payments:
        rows.append((eid, "payment", amount, occurred, eid, "CN-ALL", channel, "ALL", "ALL", "ALL"))
    for eid, amount, occurred, channel in refunds:
        rows.append((eid, "refund", amount, occurred, eid, "CN-ALL", channel, "ALL", "ALL", "ALL"))
    conn.executemany(
        "INSERT INTO cash_events(event_id,event_type,amount_cent,occurred_at,"
        "source_ref,region_code,channel,branch_code,store_code,sku_code)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        rows,
    )
    conn.commit()
    build_all(conn, caliber_rules_from_catalog())
    conn.commit()
    conn.close()
    return db


def _oracle(db: Path, start: str, end: str, channel: str | None = None) -> dict[str, int]:
    """独立 oracle：直接对原始现金事件求和（不经过 transform/ADS/DM）。"""
    conn = sqlite3.connect(str(db))
    where = "event_type=? AND occurred_at>=? AND occurred_at<?"
    params: tuple = ("payment", start, end)
    if channel:
        where += " AND channel=?"
        params = ("payment", start, end, channel)
    pay = conn.execute(
        f"SELECT COALESCE(SUM(amount_cent),0) FROM cash_events WHERE {where}", params
    ).fetchone()[0]
    where = where.replace("event_type=?", "event_type=?")
    params = ("refund", start, end) if not channel else ("refund", start, end, channel)
    ref = conn.execute(
        f"SELECT COALESCE(SUM(amount_cent),0) FROM cash_events WHERE {where}", params
    ).fetchone()[0]
    conn.close()
    return {"M01": int(pay), "M02": int(ref), "M03": int(pay) - int(ref)}


def _run(tmp_path: Path, metric_ids, *, period=FEB, dimensions=(), payments=(), refunds=(),
         ctx=None, filters=None):
    db = _event_db(tmp_path, list(payments), list(refunds))
    plan = build_plan(
        _model(),
        metric_ids=list(metric_ids),
        period=period,
        dimensions=tuple(dimensions),
        filters=filters or {},
        ctx=ctx or _ctx(),
        release=_release(),
    )
    queries = compile_plan(plan)
    sides = execute_plan(plan, queries, database_path=db)
    return db, plan, queries, sides, reconcile(sides, plan)


# ---------------------------------------------------------------------------
# 1) 100 元支付 − 10/20 元退款 = 70 元（分别聚合，无 JOIN 放大）
# ---------------------------------------------------------------------------


def test_cross_dm_net_is_100_minus_two_refunds_equals_70(tmp_path: Path) -> None:
    payments = [("p1", 10000, "2026-02-05T10:00:00", "offline")]
    refunds = [
        ("r1", 1000, "2026-02-08T10:00:00", "offline"),
        ("r2", 2000, "2026-02-10T10:00:00", "offline"),
    ]
    db, plan, queries, sides, out = _run(tmp_path, ["M01", "M02", "M03"],
                                         payments=payments, refunds=refunds)
    oracle = _oracle(db, "2026-02-01", "2026-03-01")

    assert out.status == "completed", out.limitations
    assert out.totals["M01"] == oracle["M01"] == 10000, "一付多退 JOIN 放大了支付侧"
    assert out.totals["M02"] == oracle["M02"] == 3000
    assert out.totals["M03"] == oracle["M03"] == 7000, "净额 70 元必须由分别聚合后相减得到"

    # 编译产物逐条过 D0 DM AST 白名单，且只落在两张 DM 视图上
    for q in queries:
        guard_chatbi_compiled(q.sql, q.params, q.allowed_tables)
        assert set(q.allowed_tables) <= {"dm_payment_daily", "dm_refund_daily"}
    assert all(q.params for q in queries), "参数化查询 —— 用户值不进 SQL 文本"


# ---------------------------------------------------------------------------
# 2) 跨期版本：分期正确值 + 跨版本不给裸差值
# ---------------------------------------------------------------------------


def test_cross_period_versions_label_per_period_and_withhold_mixed(
    tmp_path: Path,
) -> None:
    payments = [
        ("p1", 10000, "2026-01-10T10:00:00", "offline"),
        ("p2", 5000, "2026-02-05T10:00:00", "offline"),
    ]
    refunds = [
        ("r1", 500, "2026-01-20T10:00:00", "offline"),
        ("r2", 1000, "2026-02-08T10:00:00", "offline"),
    ]
    # 单月查询：各自口径版本内正确
    _, _, _, _, jan = _run(tmp_path, ["M01", "M02", "M03"], period=JAN,
                           payments=payments, refunds=refunds)
    db, _, _, _, feb = _run(tmp_path, ["M01", "M02", "M03"], period=FEB,
                            payments=payments, refunds=refunds)
    assert jan.totals["M03"] == _oracle(db, "2026-01-01", "2026-02-01")["M03"] == 9500
    assert feb.totals["M03"] == _oracle(db, "2026-02-01", "2026-03-01")["M03"] == 4000
    jan_v = {v for row in jan.rows for v in row.versions.get("M02", ())}
    feb_v = {v for row in feb.rows for v in row.versions.get("M02", ())}
    assert jan_v == {"1.0.0"}, jan_v
    assert feb_v == {"2.0.0"}, feb_v

    # 跨版本窗口：各侧混版本 → 不给裸差值（明确拒绝），分侧值仍照报
    _, _, _, _, mixed = _run(tmp_path, ["M01", "M02", "M03"], period=JAN_FEB,
                             payments=payments, refunds=refunds)
    assert mixed.totals["M01"] == 15000 and mixed.totals["M02"] == 1500
    assert mixed.totals["M03"] is None, "跨口径版本不出裸差值"
    assert any("版本" in n for n in mixed.limitations)


# ---------------------------------------------------------------------------
# 3) 某渠道只在一侧：分组不丢、缺失不补零、不做宽表二次累计
# ---------------------------------------------------------------------------


def test_channel_on_one_side_only_keeps_group_and_zero_stays_real(
    tmp_path: Path,
) -> None:
    """某渠道只在一侧出现：分组不丢；该侧的 0 与原始事件一致（真零）。"""
    payments = [("p1", 10000, "2026-02-05T10:00:00", "offline")]
    refunds = [("r1", 1000, "2026-02-08T10:00:00", "online")]
    db, plan, queries, sides, out = _run(
        tmp_path, ["M01", "M02", "M03"], dimensions=("channel",),
        payments=payments, refunds=refunds
    )
    groups = {row.dims.get("channel"): row for row in out.rows}
    assert set(groups) == {"online", "offline"}, "只在一侧的渠道分组不能丢"

    off = _oracle(db, "2026-02-01", "2026-03-01", channel="offline")
    on = _oracle(db, "2026-02-01", "2026-03-01", channel="online")
    offline = groups["offline"]
    assert offline.values["M01"] == off["M01"] == 10000
    assert offline.values["M02"] == off["M02"] == 0, "该渠道退款确实为 0 —— 真零"
    assert offline.derived.get("M03") == off["M03"] == 10000, "真零参与派生"
    online = groups["online"]
    assert online.values["M01"] == on["M01"] == 0
    assert online.values["M02"] == on["M02"] == 1000
    assert online.derived.get("M03") == on["M03"] == -1000

    oracle = _oracle(db, "2026-02-01", "2026-03-01")
    assert out.totals["M01"] == oracle["M01"] == 10000
    assert out.totals["M02"] == oracle["M02"] == 1000
    assert out.totals["M03"] == oracle["M03"] == 9000


def test_missing_group_is_missing_and_totals_do_not_reaccumulate_groups() -> None:
    """真缺失（一组在一侧根本没有事实行）：缺失 ≠ 0，且禁止宽表二次累计。"""
    plan = build_plan(_model(), metric_ids=["M01", "M02", "M03"], period=FEB,
                      dimensions=("channel",), ctx=_ctx(), release=_release())
    sides = (
        SideResult(view="dm_payment_daily", metric_id="M01",
                   rows=({"channel": "offline", "caliber_version": "1.0.0", "value": 10000},)),
        SideResult(view="dm_refund_daily", metric_id="M02",
                   rows=(
                       {"channel": "offline", "caliber_version": "1.0.0", "value": 1000},
                       {"channel": "online", "caliber_version": "1.0.0", "value": 500},
                   )),
    )
    out = reconcile(sides, plan)
    groups = {r.dims["channel"]: r for r in out.rows}
    assert set(groups) == {"online", "offline"}, "全外对齐：分组不丢"
    assert groups["online"].values["M01"] is None, "缺失是缺失，不是 0"
    assert groups["online"].derived.get("M03") is None, "缺一侧不出净额假象"
    assert groups["offline"].derived["M03"] == 9000

    assert out.totals["M03"] == 10000 - 1500 == 8500, "合计 = 各侧自身合计相减"
    naive = sum(r.derived["M03"] for r in out.rows if r.derived.get("M03") is not None)
    assert naive == 9000 != out.totals["M03"], "禁止把分组派生再累加（宽表二次累计）"


# ---------------------------------------------------------------------------
# 4) 真实 0 保留（与缺失分开）
# ---------------------------------------------------------------------------


def test_real_zero_rows_are_kept_as_zero_not_missing() -> None:
    plan = build_plan(_model(), metric_ids=["M01", "M02", "M03"], period=FEB,
                      ctx=_ctx(), release=_release())
    sides = (
        SideResult(view="dm_payment_daily", metric_id="M01",
                   rows=({"channel": "online", "caliber_version": "1.0.0", "value": 0},)),
        SideResult(view="dm_refund_daily", metric_id="M02",
                   rows=({"channel": "online", "caliber_version": "1.0.0", "value": 0},)),
    )
    out = reconcile(sides, plan)
    row = out.rows[0]
    assert row.values["M01"] == 0 and row.values["M02"] == 0, "事实行的 0 是真零"
    assert row.derived["M03"] == 0, "真零参与派生：0 − 0 = 0"


# ---------------------------------------------------------------------------
# 5) 来源超时：部分失败显式保留，失败侧不当 0
# ---------------------------------------------------------------------------


def test_source_timeout_is_partial_failure_not_a_zero(tmp_path: Path) -> None:
    from aiyykf.analysis.executor import ExecutionError
    import aiyykf.analysis.query_plan as qp

    payments = [("p1", 10000, "2026-02-05T10:00:00", "offline")]
    refunds = [("r1", 1000, "2026-02-08T10:00:00", "offline")]
    db = _event_db(tmp_path, payments, refunds)
    plan = build_plan(_model(), metric_ids=["M01", "M02", "M03"], period=FEB,
                      ctx=_ctx(), release=_release())
    queries = compile_plan(plan)

    real_fetch = qp._fetch_side

    def flaky(conn, compiled):
        if compiled.allowed_tables == ("dm_refund_daily",):
            raise ExecutionError("BUDGET_EXCEEDED", "来源超时")
        return real_fetch(conn, compiled)

    import unittest.mock as mock
    with mock.patch.object(qp, "_fetch_side", flaky):
        sides = execute_plan(plan, queries, database_path=db)
    out = reconcile(sides, plan)

    assert out.status == "partial_failure", out.status
    assert out.totals["M01"] == 10000, "未失败侧照常报数"
    assert out.totals["M02"] is None, "失败侧不当 0"
    assert out.totals["M03"] is None, "失败侧不参与净额"
    assert any("BUDGET_EXCEEDED" in lim for lim in out.limitations)


# ---------------------------------------------------------------------------
# 6) 两侧水位不齐：不声称同快照
# ---------------------------------------------------------------------------


def test_mismatched_watermarks_are_flagged_not_same_snapshot() -> None:
    plan = build_plan(_model(), metric_ids=["M01", "M02", "M03"], period=FEB,
                      ctx=_ctx(), release=_release())
    sides = (
        SideResult(view="dm_payment_daily", metric_id="M01", watermark="2026-02-20T18:00:00+08:00",
                   rows=({"channel": "online", "caliber_version": "1.0.0", "value": 100},)),
        SideResult(view="dm_refund_daily", metric_id="M02", watermark="2026-02-10T18:00:00+08:00",
                   rows=({"channel": "online", "caliber_version": "1.0.0", "value": 30},)),
    )
    out = reconcile(sides, plan)
    assert out.watermarks["dm_payment_daily"] != out.watermarks["dm_refund_daily"]
    assert any("水位" in lim and "快照" in lim for lim in out.limitations), out.limitations


# ---------------------------------------------------------------------------
# 7) 重复维度映射：拒绝
# ---------------------------------------------------------------------------


def test_duplicate_dimension_mapping_is_refused() -> None:
    from aiyykf.analysis.semantic_registry import DimensionDef, SemanticModel

    model = _model()
    with pytest.raises(PlanError) as exc:
        build_plan(model, metric_ids=["M01"], period=FEB,
                   dimensions=("channel", "channel"), ctx=_ctx(), release=_release())
    assert exc.value.code == "DUPLICATE_DIMENSION"

    dup = SemanticModel(
        id="dup", revision=1, subject="s", view_refs=model.view_refs,
        metric_bindings=dict(model.metric_bindings),
        dimensions={
            "channel": DimensionDef(name="channel", column="channel"),
            "渠道": DimensionDef(name="渠道", column="channel"),
        },
    )
    with pytest.raises(PlanError) as exc2:
        build_plan(dup, metric_ids=["M01"], period=FEB,
                   dimensions=("channel", "渠道"), ctx=_ctx(), release=_release())
    assert exc2.value.code == "DUPLICATE_DIMENSION"

    with pytest.raises(PlanError) as exc3:
        build_plan(model, metric_ids=["M01"], period=FEB,
                   dimensions=("不存在的维度",), ctx=_ctx(), release=_release())
    assert exc3.value.code == "UNSUPPORTED_DIMENSION"


# ---------------------------------------------------------------------------
# 8) 无权 DM：拒绝且不泄漏存在性
# ---------------------------------------------------------------------------


def test_unauthorized_dm_is_refused_without_leaking_existence() -> None:
    model = _model()
    # 缺 run_analysis 能力
    with pytest.raises(PlanError) as exc:
        build_plan(model, metric_ids=["M01"], period=FEB,
                   ctx=_ctx(caps=frozenset()), release=_release())
    assert exc.value.code in ("UNAUTHORIZED", "CAPABILITY_NOT_PROVIDED")
    assert "dm_" not in str(exc.value).lower()

    # 空数据范围
    with pytest.raises(PlanError) as exc2:
        build_plan(model, metric_ids=["M01"], period=FEB,
                   ctx=_ctx(scopes=frozenset()), release=_release())
    assert "dm_" not in str(exc2.value).lower()

    # 未发布（无活动 release）
    with pytest.raises(PlanError) as exc3:
        build_plan(model, metric_ids=["M01"], period=FEB, ctx=_ctx(), release=None)
    assert "dm_" not in str(exc3.value).lower()

    # 完全未知指标：统一能力口径，不报视图/来源
    with pytest.raises(PlanError) as exc4:
        build_plan(model, metric_ids=["M99"], period=FEB, ctx=_ctx(), release=_release())
    assert "dm_" not in str(exc4.value).lower()
    assert "dm_payment" not in str(exc4.value).lower()


# ---------------------------------------------------------------------------
# 9) 客户去重跨组 / 比率分母为零 / 库存跨日求和：明确拒绝
# ---------------------------------------------------------------------------


def test_customer_dedup_across_groups_is_refused() -> None:
    with pytest.raises(PlanError) as exc:
        build_plan(_model(), metric_ids=["M05"], period=FEB,
                   dimensions=("channel",), ctx=_ctx(), release=_release())
    assert exc.value.code == "UNSUPPORTED_COMBINATION"
    assert "去重" in str(exc.value)


def test_ratio_with_zero_denominator_prone_metric_is_refused() -> None:
    with pytest.raises(PlanError) as exc:
        build_plan(_model(), metric_ids=["M06"], period=FEB, ctx=_ctx(), release=_release())
    assert exc.value.code == "UNSUPPORTED_COMBINATION"
    assert "比率" in str(exc.value) or "分母" in str(exc.value)

    # 算子白名单：除法类派生步骤不存在 —— 造也造不出来
    from dataclasses import replace

    good = build_plan(_model(), metric_ids=["M03"], period=FEB, ctx=_ctx(), release=_release())
    forged = replace(
        good,
        derived_steps=(
            DerivedStep(metric_id="M99", operator="derived_divide", bases=("M01", "M02")),
        ),
    )
    with pytest.raises((PlanError, CompileError, ValueError)):
        compile_plan(forged)


def test_inventory_point_in_time_sum_across_days_is_refused() -> None:
    with pytest.raises(PlanError) as exc:
        build_plan(_model(), metric_ids=["M14"], period=FEB, ctx=_ctx(), release=_release())
    assert exc.value.code == "UNSUPPORTED_COMBINATION"
    assert "库存" in str(exc.value) or "时点" in str(exc.value)
