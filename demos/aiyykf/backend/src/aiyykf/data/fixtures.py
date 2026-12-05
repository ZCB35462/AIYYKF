"""Named fixtures for acceptance/oracle tests (T03 + S01–S10 retail scenarios)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .generator import DatasetManifest, GeneratorConfig, generate


@dataclass(frozen=True)
class ScenarioSpec:
    """Registry entry for a named scenario fixture.

    isolated=True marks a negative fixture (orphan / duplicate / over-refund /
    illegal transfer). Isolated fixtures are for rejection tests only and must
    not be activated as a normal display dataset.
    """

    name: str
    config: GeneratorConfig
    summary: str
    isolated: bool = False
    tags: tuple[str, ...] = field(default_factory=tuple)


def _spec(
    name: str,
    summary: str,
    *,
    isolated: bool = False,
    seed: int = 1,
    tags: tuple[str, ...] = (),
) -> ScenarioSpec:
    return ScenarioSpec(
        name=name,
        config=GeneratorConfig(
            seed=seed, schema_version="v1", template_version=name
        ),
        summary=summary,
        isolated=isolated,
        tags=tags,
    )


SCENARIOS: dict[str, ScenarioSpec] = {
    spec.name: spec
    for spec in (
        _spec(
            "retail-demo-v1",
            "零售演示故事：1月净收18.00万→2月16.00万，线上-2.00万、线下持平；含跨期退款",
            seed=2,
            tags=("demo", "channel"),
        ),
        _spec(
            "retail-demo-v2",
            "12个月零售演示集：四区域、两渠道、全门店/SKU，含部分/全额退款与测试单",
            seed=2,
            tags=("demo", "channel", "long-range", "aggregate"),
        ),
        _spec(
            "retail-excludes-v1",
            "零售演示故事 + 可被口径排除的测试订单（test- 前缀 500,000 分）",
            seed=2,
            tags=("demo", "excludes"),
        ),
        _spec(
            "toy-lifecycle-v1",
            "全流程手算金标准：物理14件/净现金20000分",
            seed=1,
            tags=("oracle",),
        ),
        _spec(
            "S01-normal",
            "S01 正常购销：采购入库→支付履约→无售后",
            tags=("S01", "normal"),
        ),
        _spec(
            "S02-stockout",
            "S02 旺销缺货/采购迟到：售罄后他仓在途+迟到入库",
            tags=("S02", "normal"),
        ),
        _spec(
            "S03-cross-period-refund",
            "S03 跨期退款：历史支付、次期退款",
            tags=("S03", "normal"),
        ),
        _spec(
            "S04-refund-only",
            "S04 仅退款：有退款无实物退回",
            tags=("S04", "normal"),
        ),
        _spec(
            "S05-return-pending",
            "S05 退回待检：实物退回记录，可售/待检拆分不在v1事件schema",
            tags=("S05", "normal"),
        ),
        _spec(
            "S06-transfer-in-transit",
            "S06 调拨未达：transfer_out 无匹配 transfer_in",
            tags=("S06", "normal"),
        ),
        _spec(
            "S07-count-damage",
            "S07 盘差/报损：count_loss + damage 有单据来源",
            tags=("S07", "normal"),
        ),
        _spec(
            "S08a-supplier-return",
            "S08a 退供：supplier_return 不计销售",
            tags=("S08a", "normal"),
        ),
        _spec(
            "S08b-exchange",
            "S08b 换货：原品退回+新品出库，不造0元支付",
            tags=("S08b", "normal"),
        ),
        _spec(
            "S09a-cancel-paid",
            "S09a 取消(已支付未发货)：支付后全额退款、无履约",
            tags=("S09a", "normal"),
        ),
        _spec(
            "S09b-split-partial",
            "S09b 分批履约/多次部分退款",
            tags=("S09b", "normal"),
        ),
        _spec(
            "neg-orphan-refund",
            "隔离负例：孤儿退款（无对应支付）",
            isolated=True,
            tags=("negative", "orphan"),
        ),
        _spec(
            "neg-duplicate-event",
            "隔离负例：重复业务事件（同单据同数量同时点两条）",
            isolated=True,
            tags=("negative", "duplicate"),
        ),
        _spec(
            "neg-over-refund",
            "隔离负例：超额退款（退款>支付）",
            isolated=True,
            tags=("negative", "over-refund"),
        ),
        _spec(
            "neg-transfer-over",
            "隔离负例：非法迁移（transfer_in 无 transfer_out）",
            isolated=True,
            tags=("negative", "illegal-transfer"),
        ),
    )
}

# Back-compat: name -> GeneratorConfig (used by older call sites).
FIXTURES = {name: spec.config for name, spec in SCENARIOS.items()}


def build_fixture(name: str, path: Path) -> DatasetManifest:
    if name not in SCENARIOS:
        raise KeyError(f"unknown fixture: {name}")
    return generate(SCENARIOS[name].config, path / name)


def isolated_fixture_names() -> list[str]:
    return sorted(n for n, s in SCENARIOS.items() if s.isolated)
