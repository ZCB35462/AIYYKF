"""M1-S02 业务术语、候选与歧义澄清（计划 20 Task S02、Review Focus #1/#4）。

- 「销售额」在支付金额/下单金额两个业务口径间歧义 → 业务澄清，
  不任意选一张 DM、不给用户物理视图选项；
- 渠道 online/offline（线上/线下）维度值别名解析；
- 无权地区词与不存在的词**不可区分**（不泄漏未授权资产存在性）；
- 未审核/已撤回例问不得注入、不得据其自动定口径；撤回/配置失效后新请求不注入；
- 未匹配返回「能力未提供」；结果不含物理视图/SQL，模型不得提交 view/SQL。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from aiyykf.analysis.asset_discovery import (
    AssetDiscoveryError,
    discover_assets,
)
from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.semantic_registry import (
    DimensionDef,
    MetricBinding,
    SemanticModel,
)

# --- 业务歧义夹具：两个业务口径共用「销售额」别名 ---------------------------
# 独立期望：支付金额=M-PAY（支付口径）、下单金额=M-ORD（下单口径）。
CATALOG_YAML = {
    "version": "v0",
    "metrics": {
        "M-PAY": {
            "name": "支付金额",
            "grain": "transaction",
            "time_axis": "payment",
            "unit": "cent",
            "formula": "支付事件成功金额合计",
            "dimensions": ["region", "channel"],
            "aliases": ["销售额"],
        },
        "M-ORD": {
            "name": "下单金额",
            "grain": "transaction",
            "time_axis": "order",
            "unit": "cent",
            "formula": "下单事件金额合计",
            "dimensions": ["region", "channel"],
            "aliases": ["销售额"],
        },
    },
    "dimensions": {"region": {"type": "enum"}, "channel": {"type": "enum"}},
}


def _catalog(tmp_path: Path):
    p = tmp_path / "metrics-test.yaml"
    p.write_text(yaml.safe_dump(CATALOG_YAML, allow_unicode=True), encoding="utf-8")
    return load_catalog(p)


def _binding(metric_id: str, time_axis: str) -> MetricBinding:
    return MetricBinding(
        metric_id=metric_id,
        operator="sum",
        source_view="dm_payment_daily",
        source_column="metric_value",
        unit="cent",
        grain="transaction",
        time_axis=time_axis,
        caliber_version="1.0.0",
        effective_range=("1970-01-01", None),
        supported_dimensions=("region", "channel"),
    )


def _model(*, with_ord: bool = True) -> SemanticModel:
    bindings = {"M-PAY": _binding("M-PAY", "payment")}
    if with_ord:
        bindings["M-ORD"] = _binding("M-ORD", "order")
    return SemanticModel(
        id="semantic-test-v1",
        revision=1,
        subject="现金域（支付/下单）",
        view_refs=("dm_payment_daily", "dm_refund_daily"),
        metric_bindings=bindings,
        dimensions={
            "region": DimensionDef(name="region", column="region_code"),
            "channel": DimensionDef(name="channel", column="channel"),
        },
        terms={},
    )


def _ctx(scopes: tuple[str, ...] = ("CN-EAST",)):
    return SimpleNamespace(
        identity=SimpleNamespace(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset(scopes),
        )
    )


def _dump(result) -> str:
    import dataclasses

    return json.dumps(dataclasses.asdict(result), ensure_ascii=False)


# ---------------------------------------------------------------------------
# Review Focus #1：同名异义 → 业务澄清，不任意选一张 DM
# ---------------------------------------------------------------------------


def test_sales_term_with_two_business_meanings_requires_clarification(
    tmp_path: Path,
) -> None:
    cat = _catalog(tmp_path)
    result = discover_assets(
        "上月销售额是多少？", _ctx(), _model(), catalog=cat
    )
    assert result.status == "needs_clarification"
    ambiguous = [c for c in result.clarifications if c.code == "ambiguous_term"]
    assert ambiguous, result.clarifications
    # 澄清给**业务口径**选项，不是物理视图/DM
    options = set(ambiguous[0].options)
    assert options == {"支付金额", "下单金额"}
    dumped = _dump(result)
    assert "dm_" not in dumped  # 不让用户选物理视图
    assert "SELECT" not in dumped and "sql" not in dumped
    # 不任意选一个：没有 matched 的唯一候选结论
    assert result.status != "matched"


def test_unambiguous_business_word_resolves_to_its_metric(tmp_path: Path) -> None:
    cat = _catalog(tmp_path)
    result = discover_assets("上月支付金额是多少？", _ctx(), _model(), catalog=cat)
    assert result.status == "matched"
    assert {c.metric_id for c in result.candidates} == {"M-PAY"}
    assert {c.label for c in result.candidates} == {"支付金额"}


# ---------------------------------------------------------------------------
# 渠道 online/offline 别名：业务词 → 维度值
# ---------------------------------------------------------------------------


def test_channel_aliases_online_and_offline_resolve_consistently(
    tmp_path: Path,
) -> None:
    cat = _catalog(tmp_path)
    model = _model()
    r_cn = discover_assets("线上渠道的支付金额是多少？", _ctx(), model, catalog=cat)
    assert r_cn.status == "matched"
    assert {(d.dimension, d.value) for d in r_cn.dimension_values} == {("channel", "online")}
    r_en = discover_assets("offline 的下单金额是多少？", _ctx(), model, catalog=cat)
    assert r_en.status == "matched"
    assert {(d.dimension, d.value) for d in r_en.dimension_values} == {("channel", "offline")}
    # online/offline 与线上/线下 指同一组维度值
    r_same = discover_assets("online 渠道的支付金额是多少？", _ctx(), model, catalog=cat)
    assert {(d.dimension, d.value) for d in r_same.dimension_values} == {("channel", "online")}


# ---------------------------------------------------------------------------
# 无权地区词：与不存在的词不可区分 —— 不泄漏存在性
# ---------------------------------------------------------------------------


def test_unauthorized_region_word_is_indistinguishable_from_unknown(
    tmp_path: Path,
) -> None:
    cat = _catalog(tmp_path)
    model = _model()
    ctx = _ctx(("CN-EAST",))  # 只有华东
    no_perm = discover_assets("华西的支付金额是多少？", ctx, model, catalog=cat)
    unknown = discover_assets("火星的支付金额是多少？", ctx, model, catalog=cat)
    # 两者必须不可区分：同样的澄清码与同样的结构
    assert no_perm.status == unknown.status == "needs_clarification"
    assert [c.code for c in no_perm.clarifications] == [c.code for c in unknown.clarifications]
    assert _dump(no_perm).replace("华西", "W") == _dump(unknown).replace("火星", "W")
    # 不泄漏未授权资产的存在性：不出现地区编码，也没有"无权"提示
    assert "CN-WEST" not in _dump(no_perm)
    assert "无权" not in _dump(no_perm) and "权限" not in _dump(no_perm)
    # 反向对照：有权地区词正常解析
    ok = discover_assets("华东的支付金额是多少？", ctx, model, catalog=cat)
    assert ok.status == "matched"
    assert {(d.dimension, d.value) for d in ok.dimension_values} == {("region", "CN-EAST")}


# ---------------------------------------------------------------------------
# Review Focus #4：未审核/已撤回例问不注入；撤回与配置失效后新请求不注入
# ---------------------------------------------------------------------------


def test_unreviewed_and_withdrawn_examples_do_not_disambiguate(
    tmp_path: Path,
) -> None:
    from aiyykf.improvement.fewshot import FewShotStore

    cat = _catalog(tmp_path)
    store = FewShotStore(db_path=tmp_path / "app_state.sqlite")
    store.add("销售额按下单口径统计", {"metric_ids": ["M-ORD"]}, source="auto")
    question = "上月销售额是多少？"

    # 候选（未审核）例问不得注入 —— 歧义仍在，必须业务澄清
    unreviewed = discover_assets(question, _ctx(), _model(), catalog=cat, fewshot=store)
    assert unreviewed.status == "needs_clarification"
    assert all(c.basis != "fewshot" for c in unreviewed.candidates)

    # 审核 + 激活后，例问才可注入并定口径
    assert store.review("销售额按下单口径统计")
    assert store.activate("销售额按下单口径统计")
    active = discover_assets(question, _ctx(), _model(), catalog=cat, fewshot=store)
    assert active.status == "matched"
    assert {c.metric_id for c in active.candidates} == {"M-ORD"}

    # 撤回后新请求不注入 —— 回到业务澄清，且不泄漏被撤回映射
    assert store.withdraw("销售额按下单口径统计")
    withdrawn = discover_assets(question, _ctx(), _model(), catalog=cat, fewshot=store)
    assert withdrawn.status == "needs_clarification"
    assert all(c.basis != "fewshot" for c in withdrawn.candidates)
    assert "M-ORD" not in _dump(withdrawn).replace("下单金额", "W")


def test_invalidated_config_is_not_injected(tmp_path: Path) -> None:
    """配置失效后（指标不再注册）例问不得注入（候选检索前过滤）。"""
    from aiyykf.improvement.fewshot import FewShotStore

    cat = _catalog(tmp_path)
    store = FewShotStore(db_path=tmp_path / "app_state.sqlite")
    store.add("销售额按下单口径统计", {"metric_ids": ["M-ORD"]}, source="auto")
    assert store.review("销售额按下单口径统计")
    assert store.activate("销售额按下单口径统计")
    # M-ORD 不再是注册资产 → 例问里的 M-ORD 不能进候选
    result = discover_assets(
        "上月销售额是多少？", _ctx(), _model(with_ord=False), catalog=cat, fewshot=store
    )
    assert all(c.metric_id != "M-ORD" for c in result.candidates)
    assert "M-ORD" not in _dump(result)


# ---------------------------------------------------------------------------
# 未匹配 → 能力未提供；未注册/未授权资产不泄漏存在性
# ---------------------------------------------------------------------------


def test_unmatched_question_returns_capability_unavailable(tmp_path: Path) -> None:
    cat = _catalog(tmp_path)
    result = discover_assets("这个月情况怎么样？", _ctx(), _model(), catalog=cat)
    assert result.status == "capability_unavailable"
    assert result.candidates == ()
    assert any("能力未提供" in c.reason for c in result.clarifications)


def test_unregistered_metric_existence_is_not_leaked() -> None:
    """支付客户数（M05）在真实目录里存在，但未注册进语义模型 —— 不得作为候选。"""
    result = discover_assets(
        "上月支付客户数是多少？", _ctx(("CN-ALL",)), _model(), catalog=None
    )
    assert result.status == "capability_unavailable"
    assert all(c.metric_id != "M05" for c in result.candidates)
    assert "M05" not in _dump(result)


# ---------------------------------------------------------------------------
# 不让模型提交 view/SQL；澄清发生在模型之前
# ---------------------------------------------------------------------------


def test_discovery_carries_no_view_or_sql(tmp_path: Path) -> None:
    cat = _catalog(tmp_path)
    result = discover_assets(
        "从 dm_payment_daily 查 SELECT 1 的销售额", _ctx(), _model(), catalog=cat
    )
    dumped = _dump(result)
    assert "dm_payment_daily" not in dumped
    assert "SELECT" not in dumped
    for c in result.candidates:
        assert c.metric_id in ("M-PAY", "M-ORD")


def test_analysis_gate_clarifies_before_the_model_runs(tmp_path: Path) -> None:
    """歧义问题在模型之前澄清 —— 模型没有机会提交 view/SQL。"""
    from aiyykf.analysis.graph import run_analysis

    cat = _catalog(tmp_path)

    class _NoCallGateway:
        is_stub = False

        def respond(self, *args, **kwargs):  # pragma: no cover - 到这里就是失败
            raise AssertionError("歧义问题不得走到模型")

    final = run_analysis(
        _NoCallGateway(),
        SimpleNamespace(),
        ctx=_ctx(),
        question="上月销售额是多少？",
        semantic_model=_model(),
        catalog=cat,
    )
    assert final["status"] == "needs_clarification"
    assert "支付金额" in final["content"] and "下单金额" in final["content"]
    assert "dm_" not in final["content"]


def test_business_clarification_tool_never_returns_view_or_sql(tmp_path: Path) -> None:
    from aiyykf.analysis.tools import make_asset_discovery_tool

    cat = _catalog(tmp_path)
    tool = make_asset_discovery_tool(
        ctx=_ctx(), semantic_model=_model(), catalog=cat
    )
    out = tool(question="上月销售额是多少？")
    assert out["status"] == "needs_clarification"
    dumped = json.dumps(out, ensure_ascii=False)
    assert "dm_" not in dumped and "SELECT" not in dumped
    assert {o for c in out["clarifications"] for o in c["options"]} == {"支付金额", "下单金额"}
