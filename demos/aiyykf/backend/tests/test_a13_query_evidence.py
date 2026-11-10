"""A13 证据规则：受控数据查询就是「查询证据」—— 反向找数不被误判无证据。

holdout-002（M03 20000 分对应哪个会计期间）实测：模型正确调用了
find_metric_periods（受控查询，按月扫描数据集），但证据构建只认带 totals 的
query_metrics 摘要 → evidence 为空 → A13 判 ungrounded → 固定拒答文案。
过不过全看模型是否会「顺手再调一次 query_metrics」——评测因此抖动。

本文件钉住修复后的语义（A13 强度不变）：
* 只调 find_metric_periods（+list_metrics）→ **有证据，不拒答**；
* 什么工具都没调就报数字 → **仍然拒答**（不是一律放行）；
* 无 totals 的证据条目不破坏证据格式化。
"""

from __future__ import annotations

import json
from pathlib import Path

from aiyykf.agents.model_gateway import ModelGateway, ModelReply
from aiyykf.agents.registry import ToolRegistry
from aiyykf.analysis.graph import _fmt_evidence, run_analysis
from aiyykf.analysis.tools import register_analysis_tools
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.fixtures import build_fixture


class ScriptedGateway(ModelGateway):
    def __init__(self, replies: list[ModelReply]) -> None:
        super().__init__(api_key="scripted")
        self._replies = list(replies)

    @property
    def is_stub(self) -> bool:
        return False

    @property
    def execution_kind(self) -> str:
        return "test-double"

    def respond(self, messages, tool_schemas=None, *, deadline=None) -> ModelReply:
        if self._replies:
            return self._replies.pop(0)
        return ModelReply(content="（无更多回复）", model="scripted")


def tool_call(name: str, args: dict, call_id: str) -> ModelReply:
    return ModelReply(
        content=None,
        tool_calls=[
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
            }
        ],
        model="scripted",
    )


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="eval-runner",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset({"*"}),
        ),
        release_id=None,
        trace_id="t-a13",
        budget=Budget(),
    )


def _run(tmp_path: Path, replies: list[ModelReply]) -> dict:
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    ctx = _ctx()
    registry = ToolRegistry()
    register_analysis_tools(
        registry, ctx=ctx, database_path=db, dataset_id="toy-lifecycle-v1"
    )
    return run_analysis(
        ScriptedGateway(replies), registry, ctx=ctx,
        question="M03 20000 分对应的是哪个会计期间？",
    )


def test_find_metric_periods_is_query_evidence_not_ungrounded(tmp_path: Path) -> None:
    """只调反向找数（+目录）也有查询证据 —— 合法答案不得被 A13 拒答。"""
    final = _run(
        tmp_path,
        [
            tool_call(
                "find_metric_periods",
                {"metric_id": "M03", "target_cents": 20000},
                "tc-1",
            ),
            tool_call("list_metrics", {"topic": "收款"}, "tc-2"),
            ModelReply(content="M03 20000 分对应的是 2026 年 2 月。", model="scripted"),
        ],
    )
    text = str(final.get("display_text") or final.get("content") or "")
    assert final.get("status") != "ungrounded", "受控查询已有证据，不得判 ungrounded"
    assert "结果校验" not in text, "不得输出 A13 拒答文案"
    assert "2026 年 2 月" in text
    assert final.get("evidence"), "查询证据必须入账"


def test_an_answer_without_any_query_is_still_refused(tmp_path: Path) -> None:
    """A13 强度不变：什么工具都没调就报数字 → 仍然拒答。"""
    final = _run(
        tmp_path,
        [ModelReply(content="M03 20000 分对应的是 2026 年 2 月。", model="scripted")],
    )
    text = str(final.get("display_text") or final.get("content") or "")
    assert final.get("status") == "ungrounded"
    assert "结果校验" in text


def test_evidence_entries_without_totals_do_not_break_formatting() -> None:
    """反向找数证据没有 totals —— 证据格式化不得报错（守 _fmt_evidence）。"""
    out = _fmt_evidence(
        [
            {"result_id": None, "status": "ok", "totals": None, "period_or_as_of": None},
            {"result_id": "r1", "status": "ok", "totals": {"M01": 1}, "period_or_as_of": None},
        ]
    )
    assert isinstance(out, str) and out
