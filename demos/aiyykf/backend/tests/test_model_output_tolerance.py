"""回归测试：模型输出容错与期间口径自愈。

覆盖三个真实缺陷：
1. LLM 输出 SQL 风格操作符 "=" 导致过滤器被拒（UNSUPPORTED_OP）
2. LLM 不知道 period 是左闭右开，把 end 写成当月最后一天 -> 静默漏一天
3. list_metrics 的 topic 为通用词（"指标"/"metric"）时返回空列表，
   模型误判"无可用指标"而放弃
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from aiyykf.analysis.query_spec import Filter, QuerySpec, _normalize_month_period
from aiyykf.analysis.tools import make_list_metrics_tool


class TestOperatorNormalization:
    """操作符别名归一化：模型侧不可控，服务端必须容错。"""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("=", "eq"),
            ("==", "eq"),
            ("eq", "eq"),
            ("in", "in"),
            (">=", "gte"),
            ("<=", "lte"),
            (">", "gt"),
            ("<", "lt"),
        ],
    )
    def test_sql_style_aliases_normalized(self, raw: str, expected: str) -> None:
        assert Filter(field="channel", op=raw, value=["线上"]).op == expected

    def test_unknown_op_not_silently_rewritten(self) -> None:
        """未知操作符必须原样透传，由下游显式报错——不能猜。"""
        assert Filter(field="channel", op="contains", value="x").op == "contains"

    def test_non_string_op_passthrough(self) -> None:
        with pytest.raises(ValidationError):
            Filter(field="channel", op=123, value="x")

    def test_normalization_survives_full_spec_build(self) -> None:
        spec = QuerySpec(
            metric_ids=["M01"],
            period={"start": "2026-02-01", "end": "2026-03-01"},
            filters=[{"field": "channel", "op": "=", "value": ["线上"]}],
        )
        assert spec.filters[0].op == "eq"


class TestMonthPeriodNormalization:
    """期间左闭右开自愈：end 写成当月最后一天时补齐到下月 1 号。"""

    def test_end_on_last_day_extends_to_next_month(self) -> None:
        spec = QuerySpec(
            metric_ids=["M01"], period={"start": "2026-02-01", "end": "2026-02-28"}
        )
        _normalize_month_period(spec)
        assert spec.period.end == "2026-03-01"

    def test_already_correct_end_untouched(self) -> None:
        spec = QuerySpec(
            metric_ids=["M01"], period={"start": "2026-02-01", "end": "2026-03-01"}
        )
        _normalize_month_period(spec)
        assert spec.period.end == "2026-03-01"

    def test_non_month_start_untouched(self) -> None:
        """起点不是 1 号就不是"整月"语义，不能动。"""
        spec = QuerySpec(
            metric_ids=["M01"], period={"start": "2026-02-10", "end": "2026-02-28"}
        )
        _normalize_month_period(spec)
        assert spec.period.end == "2026-02-28"

    def test_mid_month_window_untouched(self) -> None:
        spec = QuerySpec(
            metric_ids=["M01"], period={"start": "2026-02-01", "end": "2026-02-15"}
        )
        _normalize_month_period(spec)
        assert spec.period.end == "2026-02-15"

    def test_december_rolls_into_next_year(self) -> None:
        spec = QuerySpec(
            metric_ids=["M01"], period={"start": "2026-12-01", "end": "2026-12-31"}
        )
        _normalize_month_period(spec)
        assert spec.period.end == "2027-01-01"

    def test_leap_year_february_month_end(self) -> None:
        """闰年 2 月月末是 29 号：模型写对时同样应补齐到 3 月 1 号。"""
        spec = QuerySpec(
            metric_ids=["M01"], period={"start": "2028-02-01", "end": "2028-02-29"}
        )
        _normalize_month_period(spec)
        assert spec.period.end == "2028-03-01"

    def test_leap_year_february_day28_not_treated_as_month_end(self) -> None:
        """2028-02-28 不是闰年 2 月的月末（月末是 29 号），不能当成整月意图。

        宁可漏归一化，也不要把一个真实存在的 28 号窗口错扩成整月——
        静默多算一天比少算一天更危险（会虚增营收口径）。
        """
        spec = QuerySpec(
            metric_ids=["M01"], period={"start": "2028-02-01", "end": "2028-02-28"}
        )
        _normalize_month_period(spec)
        assert spec.period.end == "2028-02-28"

    def test_malformed_date_left_alone(self) -> None:
        spec = QuerySpec(
            metric_ids=["M01"], period={"start": "not-a-date", "end": "2026-02-28"}
        )
        _normalize_month_period(spec)
        assert spec.period.end == "2026-02-28"


class TestListMetricsFallback:
    """list_metrics 通用词兜底：命中为空时回退全量，避免模型误判无指标。"""

    def test_exact_match_not_fallback(self) -> None:
        result = make_list_metrics_tool()(topic="GMV")
        assert result["count"] == 1
        assert result["fallback_full_catalog"] is False

    def test_generic_term_falls_back_to_full_catalog(self) -> None:
        tool = make_list_metrics_tool()
        full = tool(topic="")["count"]
        for generic in ("指标", "metric", "数据"):
            result = tool(topic=generic)
            assert result["count"] == full
            assert result["fallback_full_catalog"] is True

    def test_empty_topic_is_not_fallback(self) -> None:
        result = make_list_metrics_tool()(topic="")
        assert result["count"] > 0
        assert result["fallback_full_catalog"] is False

    def test_no_topic_returns_every_metric(self) -> None:
        result = make_list_metrics_tool()()
        assert result["count"] > 0
        assert len(result["metrics"]) == min(result["count"], 20)
