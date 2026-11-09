"""M2 O01 营销净收款专题与可比对账测试。

Global Constraints（23 计划）：经营专题与差额必须来自已发布 DM 与独立权威对照；
参考源无权或不可比不输出完整差额；贡献是统计贡献，不说成因果/ROI。
Review Focus #1：参考报表期间/口径不同仍给净差 —— 必须拒绝。

独立期望：金额按 M1 oracle 口径（100 元支付−10/20 元退款=70 元，整数分），
参考值由测试侧对原始现金事件独立求和（不经过 transform/ADS/DM）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from aiyykf.analysis.executor import query_metrics
from aiyykf.analysis.reconciliation import (
    ReferenceLine,
    ReferenceReport,
    ReconciliationError,
    build_marketing_topic,
    reconcile,
)
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity

FEB = ("2026-02-01", "2026-03-01")
CUTOFF = "2026-02-28T23:59:59"


def _ctx(scopes: tuple[str, ...] = ("CN-ALL",)) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset(scopes),
        ),
        release_id="rel-m2",
        trace_id="t-m2-o01",
    )


def _run(totals, *, rows=(), versions=None, period=FEB, cutoff=CUTOFF):
    return SimpleNamespace(
        totals=dict(totals),
        rows=list(rows),
        metric_versions=versions
        or {"M01": "1.0.0", "M02": "2.0.0", "M03": "2.0.0"},
        period_or_as_of={"start": period[0], "end": period[1]},
        data_cutoff=cutoff,
        run_id="run-primary",
        dataset_id="ds-m2",
        limitations=[],
    )


def _line(metric_id, value, *, version="2.0.0", **kw) -> ReferenceLine:
    return ReferenceLine(metric_id=metric_id, version=version, value=value, **kw)


def _ref(lines, **kw) -> ReferenceReport:
    base = dict(
        source="营销月报 2026-02（独立对照）",
        period=FEB,
        scope="全渠道",
        version="2.0.0",
        unit="cent",
        batch=CUTOFF,
        access_scopes=("CN-ALL",),
    )
    base.update(kw)
    return ReferenceReport(lines=tuple(lines), **base)


# ---------------------------------------------------------------------------
# 可比：同口径差额零 / 差额来自已发布 DM 与独立权威对照
# ---------------------------------------------------------------------------


def test_same_caliber_delta_is_zero() -> None:
    run = _run({"M01": 10000, "M02": 3000, "M03": 7000})
    ref = _ref([_line("M03", 7000)])
    report = reconcile(run, ref, _ctx())
    assert report["comparable"] is True
    assert report["delta_cents"] == 0
    assert report["lines"][0]["state"] == "zero"
    assert report["explained"] == [] and report["unexplained"] == []


def test_delta_comes_from_published_dm_and_independent_reference(tmp_path: Path) -> None:
    """主侧=已发布 DM 受控查询；参考=测试侧对原始现金事件独立求和。"""
    db = _event_db(
        tmp_path,
        payments=[("p1", 10000, "2026-02-03 10:00:00", "online")],
        refunds=[
            ("r1", 1000, "2026-02-05 10:00:00", "online"),
            ("r2", 2000, "2026-02-06 10:00:00", "offline"),
        ],
    )
    run = query_metrics(
        {"metric_ids": ["M01", "M02", "M03"], "period": {"start": FEB[0], "end": FEB[1]},
         "group_by": [], "filters": []},
        _ctx(),
        database_path=db,
        dataset_id="ds-m2-oracle",
    )
    # 独立期望：100 元支付 − 10/20 元退款 = 70 元净收款（整数分）
    assert run.totals["M01"] == 10000 and run.totals["M02"] == 3000
    assert run.totals["M03"] == 7000

    oracle = _oracle(db, FEB[0], FEB[1])  # 独立权威对照（原始事件）
    ref = _ref(
        [
            _line("M01", oracle["M01"], version="1.0.0"),
            _line("M02", oracle["M02"]),
            _line("M03", oracle["M03"]),
        ],
        version="2.0.0",
    )
    report = reconcile(run, ref, _ctx())
    assert report["comparable"] is True
    assert report["delta_cents"] == 0
    # 差额两侧来源都进证据：已发布 DM 运行 + 独立对照
    assert report["evidence"]["primary"]["run_id"] == run.run_id
    assert report["evidence"]["reference"]["source"] == ref.source


def test_cross_period_refund_delta_is_traceable_to_rule() -> None:
    """历史跨期退款差额可追到规则 —— 解释项引用规则，不留无解释余量。"""
    run = _run({"M02": 3000, "M03": 7000})
    ref = _ref(
        [
            _line(
                "M03",
                7300,
                rule_id="refund-attribution-2026-02",
                rule_note="跨期退款按归属期计入本期对照",
            )
        ]
    )
    report = reconcile(run, ref, _ctx())
    assert report["comparable"] is True
    assert report["delta_cents"] == -300  # 7000 − 7300，负数如实保留
    assert report["unexplained"] == []
    (item,) = report["explained"]
    assert item["rule_id"] == "refund-attribution-2026-02"
    assert item["delta_cents"] == -300


# ---------------------------------------------------------------------------
# 不可比：期间/口径不同 → 拒绝给净差（Review Focus #1）
# ---------------------------------------------------------------------------


def test_different_period_refuses_net_delta() -> None:
    run = _run({"M03": 7000}, period=FEB)
    ref = _ref([_line("M03", 7300)], period=("2026-01-01", "2026-02-01"))
    report = reconcile(run, ref, _ctx())
    assert report["comparable"] is False
    assert report["delta_cents"] is None  # 不可比不给净差
    assert any("期间" in r for r in report["reasons"])


def test_different_caliber_version_refuses_net_delta() -> None:
    run = _run({"M03": 7000}, versions={"M03": "2.0.0"})
    ref = _ref([_line("M03", 7300, version="1.0.0")])
    report = reconcile(run, ref, _ctx())
    assert report["comparable"] is False
    assert report["delta_cents"] is None
    assert any("口径" in r for r in report["reasons"])


def test_incomplete_or_unauthorized_reference_is_refused() -> None:
    run = _run({"M03": 7000})
    with pytest.raises(ReconciliationError) as exc:
        reconcile(run, _ref([_line("M03", 7000)], source=""), _ctx())
    assert exc.value.code == "REFERENCE_INCOMPLETE"

    with pytest.raises(ReconciliationError) as exc2:
        reconcile(
            run,
            _ref([_line("M03", 7000)], access_scopes=("CN-EAST",)),
            _ctx(scopes=("CN-NORTH",)),
        )
    assert exc2.value.code == "REFERENCE_UNAUTHORIZED"


# ---------------------------------------------------------------------------
# 负数/零/缺失分开；未知差额不编原因；水位不同限制严格对账
# ---------------------------------------------------------------------------


def test_negative_zero_and_missing_are_kept_distinct() -> None:
    run = _run(
        {"M01": 10000, "M02": 3000, "M03": 7000},
        rows=[
            {"dims": {"channel": "线上"}, "values": {"M01": 6000}},
            {"dims": {"channel": "线下"}, "values": {"M01": 4000}},
        ],
    )
    ref = _ref(
        [
            _line("M01", 10300, version="1.0.0"),  # 差额 −300：负数
            _line("M02", 3000),  # 差额 0：真零
            _line("M03", None),  # 缺失：不补零
            _line("M01", 5800, version="1.0.0", scope="channel=线上"),  # 分渠道差额 +200
        ]
    )
    report = reconcile(run, ref, _ctx())
    states = {(l["metric_id"], l["scope"]): l["state"] for l in report["lines"]}
    assert states[("M01", "all")] == "unexplained"
    assert states[("M02", "all")] == "zero"
    assert states[("M03", "all")] == "missing"
    assert states[("M01", "channel=线上")] == "unexplained"
    # 缺失不进净差（缺失≠0）；净差= −300 + 200 = −100
    assert report["delta_cents"] == -100
    missing = [l for l in report["lines"] if l["state"] == "missing"]
    assert missing[0]["delta_cents"] is None


def test_unknown_delta_gets_no_invented_cause() -> None:
    run = _run({"M03": 7000})
    ref = _ref([_line("M03", 7100)])
    report = reconcile(run, ref, _ctx())
    assert report["delta_cents"] == -100
    (item,) = report["unexplained"]
    assert item["delta_cents"] == -100
    # 不编原因：只标待核查
    assert "待核查" in item["reason"]
    for banned in ("因为", "由于", "导致"):
        assert banned not in item["reason"]
    assert report["explained"] == []


def test_watermark_difference_limits_reconciliation() -> None:
    run = _run({"M03": 7000}, cutoff="2026-02-27T23:59:59")
    ref = _ref([_line("M03", 7000)], batch="2026-03-01T07:30:00")
    report = reconcile(run, ref, _ctx())
    assert report["comparable"] is True
    assert report["level"] == "limited"  # 严格限制：不声称完整对账
    assert any("水位" in x or "批次" in x for x in report["limitations"])


def test_no_document_level_claim_without_documents() -> None:
    run = _run({"M03": 7000})
    ref = _ref([_line("M03", 7100)])
    report = reconcile(run, ref, _ctx())
    assert report["level"] == "summary"
    assert any("单据" in x for x in report["limitations"])

    ref_docs = _ref([_line("M03", 7100, document_ref="doc-1")])
    report2 = reconcile(run, ref_docs, _ctx())
    assert report2["level"] == "document"


# ---------------------------------------------------------------------------
# 贡献只统计不定因果；合成营销窗口无可靠成本不称 ROI
# ---------------------------------------------------------------------------


def test_contribution_is_statistical_not_causal() -> None:
    run = _run(
        {"M03": 7000},
        rows=[
            {"dims": {"channel": "线上"}, "values": {"M03": 4500}},
            {"dims": {"channel": "线下"}, "values": {"M03": 2500}},
        ],
    )
    ref = _ref(
        [
            _line("M03", 4000, scope="channel=线上"),
            _line("M03", 2800, scope="channel=线下"),  # 2500 − 2800 = −300
        ]
    )
    report = reconcile(run, ref, _ctx())
    assert report["comparable"] is True
    assert report["delta_cents"] == 200  # +500 −300
    contrib = report["contributions"]
    assert contrib["kind"] == "statistical"
    assert "不作因果" in contrib["note"]
    by_scope = {c["scope"]: c for c in contrib["by_scope"]}
    assert by_scope["channel=线上"]["delta_cents"] == 500
    assert by_scope["channel=线下"]["delta_cents"] == -300
    # 只统计不定因果：贡献文本不含因果词
    blob = str(report)
    for banned in ("因为", "由于", "导致", "拉动", "ROI", "roi"):
        assert banned not in blob


def test_marketing_topic_sections_tags_and_no_roi() -> None:
    run = _run({"M01": 10000, "M02": 3000, "M03": 7000})
    ref = _ref([_line("M03", 7100)])
    topic = build_marketing_topic(run, ref, _ctx())
    assert set(topic) >= {"overview", "comparability", "contributions", "reconciliation", "hypotheses"}
    # 事实/推断/建议标记齐全；假设只标待核查，不下因果结论
    tags = {e["tag"] for e in topic["overview"]["facts"]}
    assert tags == {"fact"}
    for h in topic["hypotheses"]:
        assert h["tag"] in ("inference", "suggestion")
        assert "待核查" in h["text"] or "建议" in h["text"]
        for banned in ("因为", "由于", "导致"):
            assert banned not in h["text"]
    # 合成营销窗口无可靠成本 → 不称 ROI
    blob = str(topic).lower()
    assert "roi" not in blob
    assert any("投入产出未评估" in x for x in topic["limitations"])


# ---------------------------------------------------------------------------
# 合成数据工具：独立 oracle（复制自 M1 cross_dm 模式：只信原始事件）
# ---------------------------------------------------------------------------


def _event_db(tmp_path: Path, payments: list[tuple], refunds: list[tuple]) -> Path:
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


def _oracle(db: Path, start: str, end: str) -> dict[str, int]:
    conn = sqlite3.connect(str(db))
    try:
        pay = conn.execute(
            "SELECT COALESCE(SUM(amount_cent),0) FROM cash_events"
            " WHERE event_type='payment' AND occurred_at>=? AND occurred_at<?",
            (start, end),
        ).fetchone()[0]
        ref = conn.execute(
            "SELECT COALESCE(SUM(amount_cent),0) FROM cash_events"
            " WHERE event_type='refund' AND occurred_at>=? AND occurred_at<?",
            (start, end),
        ).fetchone()[0]
        return {"M01": int(pay), "M02": int(ref), "M03": int(pay) - int(ref)}
    finally:
        conn.close()
