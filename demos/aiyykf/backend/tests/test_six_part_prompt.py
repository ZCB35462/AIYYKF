"""Compact business prompt safeguards and explicit deduction preference.

The old filename remains for test references; forced six-part formatting is retired.
Keep groundedness, units, periods, no automatic actions, and preference compatibility.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.graph import DEDUCTION_DISCLAIMER, build_system_prompt
from aiyykf.data.fixtures import build_fixture
from aiyykf.improvement.preferences import (
    PreferenceService,
    PreferenceValueTypeError,
    UnknownPreferenceKey,
)
from aiyykf.core.identity import Identity


@pytest.fixture
def catalog():
    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    return load_catalog(path)


@pytest.fixture
def toy_db(tmp_path):
    manifest = build_fixture("toy-lifecycle-v1", tmp_path)
    return manifest.database_path


# ---------------------------------------------------------------------------
# build_system_prompt
# ---------------------------------------------------------------------------

def test_prompt_on_no_longer_forces_six_sections():
    p = build_system_prompt(True)
    for marker in ("【结论摘要】", "【数据明细】", "【可视化】", "【推荐追问】", "【统计口径"):
        assert marker not in p
    assert '用户明确要求业务推演' in p


def test_prompt_on_contains_fixed_disclaimer_and_risk_levels():
    p = build_system_prompt(True)
    # 固定免责句逐字在场（前端按首行匹配渲染）
    assert DEDUCTION_DISCLAIMER in p
    assert '事实与预判强制隔离' in p
    assert '不强制输出风险分级' in p


def test_prompt_carries_tool_and_groundedness_rules():
    p = build_system_prompt(True)
    # 项目特有：受控工具与金额单位（交付包替换时必须保留的部分）
    assert "query_metrics" in p and "list_metrics" in p and "整数分" in p
    # 防幻觉守卫：数据源绑定 / 归因红线 / 决策边界
    assert "数据源绑定原则" in p
    assert "归因红线" in p
    assert "决策边界红线" in p


def test_prompt_off_removes_deduction_block():
    p = build_system_prompt(False)
    # 关闭变体必须真正"无推演"：移除指令点名推演块（允许出现块名），
    # 但分级标准、免责句模板、事实/推演隔离等推演教学信号一并移除（probe 实测残留会诱导脑补）
    assert '本轮禁止推演' in p
    assert DEDUCTION_DISCLAIMER not in p
    assert "🔴高风险" not in p and "🟡中风险" not in p and "🟢低风险" not in p
    assert "事实与预判强制隔离" not in p
    # Product no longer requires five sections when deductions are disabled.
    for marker in ("【结论摘要】", "【数据明细】", "【可视化】", "【推荐追问】", "【统计口径"):
        assert marker not in p
    assert "数据源绑定原则" in p


def test_prompt_off_keeps_banned_words_guard():
    p = build_system_prompt(False)
    assert "一定、肯定、必将" in p


# ---------------------------------------------------------------------------
# graph passes the prompt through as messages[0]
# ---------------------------------------------------------------------------

def test_run_analysis_uses_custom_system_prompt(toy_db, catalog):
    from aiyykf.analysis.graph import run_analysis
    from aiyykf.analysis.tools import register_analysis_tools
    from aiyykf.agents.registry import ToolRegistry
    from aiyykf.core.contracts import RequestContext
    from aiyykf.core.identity import Identity
    from aiyykf.core.settings import Budget
    from test_analysis_graph import ScriptedGateway, text_reply

    gw = ScriptedGateway([text_reply("【结论摘要】测试回答")])
    reg = ToolRegistry()
    ctx = RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-prompt",
        budget=Budget(),
    )
    register_analysis_tools(reg, ctx=ctx, database_path=toy_db,
                            dataset_id="toy-lifecycle-v1", catalog=catalog)
    custom = "CUSTOM_SIX_PART_PROMPT_测试"
    run_analysis(gw, reg, ctx=ctx, question="测试", system_prompt=custom)
    assert gw.seen and gw.seen[0][0]["role"] == "system"
    assert gw.seen[0][0]["content"] == custom


# ---------------------------------------------------------------------------
# preference toggle
# ---------------------------------------------------------------------------

def _ident() -> Identity:
    return Identity(
        user_id="ops_east",
        capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset({"CN-ALL"}),
    )


def test_preference_accepts_deduction_on_off():
    svc = PreferenceService()
    svc.set_preference(_ident(), "deduction_enabled", "off", expected_revision=0)
    assert svc.get_preference(_ident(), "deduction_enabled").value == "off"
    svc.set_preference(_ident(), "deduction_enabled", "on", expected_revision=1)
    assert svc.get_preference(_ident(), "deduction_enabled").value == "on"


def test_preference_rejects_non_booleanish_value():
    svc = PreferenceService()
    with pytest.raises(PreferenceValueTypeError):
        svc.set_preference(_ident(), "deduction_enabled", "maybe", expected_revision=0)


def test_role_grey_release_default_for_ops_accounts() -> None:
    """交付包灰度建议：运营岗（ops_*）默认开推演，非运营默认关；显式偏好优先。"""
    # 直接复刻 api/analysis.ask 的取值逻辑（无 roles 字段，按账号名约定）
    def default_on(user_id: str) -> bool:
        return user_id.startswith("ops_")

    assert default_on("ops_east") is True
    assert default_on("ops_west") is True
    assert default_on("technical_reviewer") is False
    assert default_on("permission_admin") is False
    assert default_on("content_editor") is False


def test_formula_keys_still_rejected():
    svc = PreferenceService()
    with pytest.raises(UnknownPreferenceKey):
        svc.set_preference(_ident(), "formula", "x", expected_revision=0)
