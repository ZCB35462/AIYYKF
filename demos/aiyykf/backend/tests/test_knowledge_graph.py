"""A9: the analysis graph helpers, tested on their own.

Plan 03 (T12) promised 'tests/test_knowledge_graph.py' and named it in
the acceptance command. The file never existed.

The graph is where the model's claim meets the database's number. The
helpers in this file are the ones that keep those two from drifting
apart:

    * a summary that arrives cut mid-JSON must still yield the fields the
      graph needs (otherwise the answer silently loses its result id);
    * a claim that contradicts the evidence must be replaced by the
      evidence, not carried through;
    * a denial must be recognised as a denial, not retried as if the
      tool had failed.

The last one is the quiet one: if an access denial is treated as a
transient failure, the agent will keep retrying a query it is not
allowed to run — which is both noisy and a bad look for an authorization
system.
"""

from __future__ import annotations

import json

from aiyykf.analysis.graph import (
    _contradicts,
    _evidence_trend,
    _extract_result_id,
    _fallback_content,
    _is_denial,
    _looks_like_question,
    _parse_summary,
)
from aiyykf.agents.registry import ToolObservation


# ---------------------------------------------------------------------------
# parsing a summary
# ---------------------------------------------------------------------------


def test_a_valid_json_summary_is_parsed() -> None:
    data = _parse_summary(json.dumps({"result_id": "r1", "status": "completed"}))
    assert data["result_id"] == "r1"
    assert data["status"] == "completed"


def test_a_cut_summary_still_yields_the_result_id() -> None:
    """摘要被截断在中间 —— result_id 仍然要能拿到。"""
    cut = '{"result_id": "res-123", "status": "completed", "rows": [{"a": 1'
    data = _parse_summary(cut)
    assert data["result_id"] == "res-123"


def test_a_cut_summary_still_yields_the_status() -> None:
    cut = '{"result_id": "res-123", "status": "no_data", "rows": [{"a": 1'
    assert _parse_summary(cut)["status"] == "no_data"


def test_an_empty_summary_yields_nothing() -> None:
    assert _parse_summary("") == {}


def test_a_summary_that_is_not_json_at_all_yields_nothing() -> None:
    assert _parse_summary("完全不是 JSON 的东西") == {}


def test_a_json_array_summary_yields_nothing() -> None:
    """摘要必须是对象 —— 数组不是合法的工具结果形状。"""
    assert _parse_summary("[1, 2, 3]") == {}


# ---------------------------------------------------------------------------
# the result id
# ---------------------------------------------------------------------------


def test_the_result_id_is_extracted_from_valid_json() -> None:
    assert _extract_result_id(json.dumps({"result_id": "res-9"})) == "res-9"


def test_the_result_id_is_extracted_from_a_cut_summary() -> None:
    assert _extract_result_id('{"result_id": "res-9", "rows": [') == "res-9"


def test_a_summary_without_a_result_id_yields_none() -> None:
    assert _extract_result_id("{}") is None
    assert _extract_result_id("") is None


# ---------------------------------------------------------------------------
# the evidence trend
# ---------------------------------------------------------------------------


def test_a_rising_series_is_up() -> None:
    evidence = [{"totals": {"M01": 100}}, {"totals": {"M01": 200}}]
    assert _evidence_trend(evidence) == "up"


def test_a_falling_series_is_down() -> None:
    evidence = [{"totals": {"M01": 200}}, {"totals": {"M01": 100}}]
    assert _evidence_trend(evidence) == "down"


def test_a_flat_series_is_flat() -> None:
    evidence = [{"totals": {"M01": 100}}, {"totals": {"M01": 100}}]
    assert _evidence_trend(evidence) == "flat"


def test_one_row_is_not_a_trend() -> None:
    """一行证据说明不了方向。"""
    assert _evidence_trend([{"totals": {"M01": 100}}]) == "unknown"


def test_no_evidence_is_not_a_trend() -> None:
    assert _evidence_trend([]) == "unknown"


def test_rows_without_a_shared_metric_are_not_a_trend() -> None:
    evidence = [{"totals": {"M01": 100}}, {"totals": {"M02": 200}}]
    assert _evidence_trend(evidence) == "unknown"


def test_a_mixed_series_is_mixed() -> None:
    """一个涨一个跌 —— 「上升」是错的。"""
    evidence = [
        {"totals": {"M01": 100, "M02": 200}},
        {"totals": {"M01": 300, "M02": 100}},
    ]
    assert _evidence_trend(evidence) == "mixed"


# ---------------------------------------------------------------------------
# contradiction
# ---------------------------------------------------------------------------


def test_a_decline_claim_contradicts_a_rising_trend() -> None:
    """「已确认下降」遇上「上升」的证据 —— 冲突，必须改写。

    注意措辞是有限的几个标记（确认下降/已确认下降/decline confirmed
    等），不是「看到『下降』两个字就算」—— 后者会把
    「并未下降」也判成冲突。
    """
    assert _contradicts("下降已确认", "up") is True
    assert _contradicts("已确认下降", "up") is True
    assert _contradicts("decline confirmed", "up") is True


def test_a_growth_claim_contradicts_a_falling_trend() -> None:
    assert _contradicts("增长已确认", "down") is True
    assert _contradicts("已确认上升", "down") is True
    assert _contradicts("growth confirmed", "down") is True


def test_a_matching_claim_does_not_contradict() -> None:
    assert _contradicts("增长已确认", "up") is False
    assert _contradicts("下降已确认", "down") is False


def test_an_unrelated_mention_of_the_word_does_not_contradict() -> None:
    """「并未下降」不该被判成「已确认下降」—— 它没有那个措辞。"""
    assert _contradicts("金额并未下降", "up") is False


def test_the_contradiction_markers_are_matched_as_substrings() -> None:
    """**已知局限**：标记是子串匹配，所以「不能确认增长」也会被判成冲突。

    这是有意为之的取舍 —— 宁可多改写一次，也不要让一句
    「已确认增长」和一份下降的证据同时留在答案里。
    但它确实意味着带否定前缀的说法会被误判。

    这条测试把现状钉住：哪天改成更聪明的匹配（比如识别否定前缀），
    这个测试会先红，提醒你同步更新说明。
    """
    assert _contradicts("不能确认增长", "down") is True


def test_an_unknown_trend_contradicts_nothing() -> None:
    assert _contradicts("随便说点什么", "unknown") is False


def test_an_empty_claim_contradicts_nothing() -> None:
    assert _contradicts("", "up") is False


# ---------------------------------------------------------------------------
# the fallback content
# ---------------------------------------------------------------------------


def test_the_fallback_always_says_the_evidence_wins() -> None:
    """证据和结论冲突时，输出必须明确以证据为准。"""
    for trend in ("up", "down", "mixed", "unknown"):
        text = _fallback_content([{"totals": {"M01": 100}}], trend)
        assert text
        assert "证据" in text or "查询结果为准" in text


def test_the_fallback_names_the_metric_and_the_value() -> None:
    text = _fallback_content([{"totals": {"M01": 12345}}], "up")
    assert "M01" in text
    assert "12345" in text


def test_the_fallback_of_no_evidence_still_says_something() -> None:
    text = _fallback_content([], "unknown")
    assert text


# ---------------------------------------------------------------------------
# denial recognition
# ---------------------------------------------------------------------------


def test_an_access_denied_error_code_is_a_denial() -> None:
    assert _is_denial(ToolObservation(call_id="c", tool="t", status="error", error_code="ACCESS_DENIED")) is True


def test_a_scope_denied_error_code_is_a_denial() -> None:
    assert _is_denial(ToolObservation(call_id="c", tool="t", status="error", error_code="SCOPE_DENIED")) is True


def test_a_denial_written_into_the_summary_is_a_denial() -> None:
    obs = ToolObservation(call_id="c", tool="t", status="error", summary="SCOPE_DENIED: 不在范围内")
    assert _is_denial(obs) is True


def test_an_ordinary_error_is_not_a_denial() -> None:
    """普通失败不是拒绝 —— 两者要分开，否则会一直重试一个不该重试的查询。"""
    obs = ToolObservation(call_id="c", tool="t", status="error", error_code="TIMEOUT")
    assert _is_denial(obs) is False


def test_a_successful_observation_is_not_a_denial() -> None:
    obs = ToolObservation(call_id="c", tool="t", status="ok", summary="完成")
    assert _is_denial(obs) is False


# ---------------------------------------------------------------------------
# question detection
# ---------------------------------------------------------------------------


def test_a_chinese_question_mark_is_a_question() -> None:
    assert _looks_like_question("2月支付金额是多少？") is True


def test_an_english_question_mark_is_a_question() -> None:
    assert _looks_like_question("What is the revenue?") is True


def test_a_polite_opening_is_a_question() -> None:
    assert _looks_like_question("请问2月支付金额") is True


def test_a_statement_is_not_a_question() -> None:
    assert _looks_like_question("2月支付金额是800万元。") is False
