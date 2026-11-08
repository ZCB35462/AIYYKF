"""截断的答案不能当成完整答案返回（A15，运行层那一半）。

`test_model_truncation.py` 盯的是网关认不认得出 finish_reason；
这一份盯的是**认出之后怎么办**：

  · 状态必须是 `truncated`，不能是 `completed`
  · 半截内容不能当成答案返回
  · 必须给出可执行的下一步（缩小范围重试），不是一句干巴巴的「失败了」

真实模型上的现象（2026-11-08）：max_tokens=2048 时，
reasoning 吃掉 1860，正文只剩约 190 token，六段式答案在第二节断掉；
而网关不看 finish_reason，于是 status=completed，半截答案被当成完整的返回。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.agents.model_gateway import ModelGateway, ModelReply

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.graph import run_analysis
from aiyykf.data.fixtures import build_fixture

from test_query import ScriptedGateway, _ctx, _registry


@pytest.fixture
def catalog():
    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    return load_catalog(path)


@pytest.fixture
def toy_db(tmp_path) -> Path:
    return build_fixture("toy-lifecycle-v1", tmp_path).database_path


def test_a_truncated_reply_is_refused_not_returned(toy_db, catalog) -> None:
    """被 token 上限切断的模型回复不能作为答案返回。"""
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            ModelReply(
                content="【结论摘要】2 月净收款 80,000 元",
                model="scripted",
                truncated=True,
                finish_reason="length",
            )
        ]
    )
    final = run_analysis(gateway, registry, ctx=ctx, question="2月净收款是多少？")
    assert final["status"] == "truncated"
    # 半截内容不能被当成答案交出去
    assert "80,000" not in (final.get("content") or "")


def test_a_truncated_reply_explains_what_to_do_next(toy_db, catalog) -> None:
    """截断要给出可执行的下一步 —— 不是一句「失败了」。"""
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [ModelReply(content="半截", model="scripted", truncated=True, finish_reason="length")]
    )
    final = run_analysis(gateway, registry, ctx=ctx, question="2月净收款是多少？")
    error = final.get("error") or ""
    assert error
    assert "截断" in error
    assert "缩小" in error


def test_a_complete_reply_is_unaffected(toy_db, catalog) -> None:
    """正常回答不受影响 —— 这个闸门不能变成「一律拒绝」。"""
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    from test_query import FEB, tool_call

    gateway = ScriptedGateway(
        [
            tool_call(
                "query_metrics",
                {"metric_ids": ["M03"], "period": FEB},
                "c1",
            ),
            ModelReply(
                content="【结论摘要】2 月期间净收款 200 元。",
                model="scripted",
            ),
        ]
    )
    final = run_analysis(gateway, registry, ctx=ctx, question="2月净收款是多少？")
    assert final["status"] == "completed"
