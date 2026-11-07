"""T08 review fixes: claim numeric scrub, export gates, comparability required."""

from __future__ import annotations

import re

import pytest

from aiyykf.analysis.comparison import complete_comparison
from aiyykf.analysis.render import (
    ModelClaim,
    RenderError,
    ResultFact,
    build_export_payload,
    render_analysis,
)
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget


def make_ctx(caps: frozenset[str] = frozenset({"run_analysis"})) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=caps,
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="r",
        trace_id="t",
        budget=Budget(),
    )


def facts() -> list[ResultFact]:
    return [
        ResultFact(result_id="res-1", metric_id="M01", value_cents=30000, label="支付成功金额"),
        ResultFact(result_id="res-2", metric_id="M03", value_cents=20000, label="期间净收款"),
    ]


CAUSAL = re.compile(r"(因为|由于|导致|原因在于|根本原因|因此)")
MONEY = re.compile(r"\d+(?:\.\d+)?\s*(?:元|万元|亿元)")


def test_unsupported_causal_language_stripped() -> None:
    view = render_analysis(
        [facts()[0]],
        [
            ModelClaim(
                kind="explain",
                text="由于渠道下降导致利润减少",
                result_refs=("res-1",),
            )
        ],
        make_ctx(),
    )
    assert not any(CAUSAL.search(t) for t in view.model_text_safe)
    assert view.requires_manual_review is True


def test_money_numbers_without_result_binding_not_shown() -> None:
    view = render_analysis(
        [facts()[0]],
        [
            ModelClaim(kind="explain", text="支付为 300 元", result_refs=("res-1",)),
            ModelClaim(kind="explain", text="利润 999 元", result_refs=()),
        ],
        make_ctx(),
    )
    # bound claim may keep qualitative text; free amounts in unbound claim dropped
    assert not any("999" in t for t in view.model_text_safe)
    # if money remains in bound text, it must match a fact display value
    for t in view.model_text_safe:
        for m in MONEY.findall(t):
            num = float(re.match(r"[\d.]+", m).group())
            assert any(
                abs(num - f.value_cents / 100) < 0.011 for f in [facts()[0]]
            ) or num in (300.0, 300)


def test_change_hint_requires_explicit_comparability() -> None:
    with pytest.raises(RenderError) as exc:
        render_analysis(
            facts(),
            [],
            make_ctx(),
            base_fact=facts()[0],
            current_fact=ResultFact("res-1", "M01", 8000),
        )
    assert "COMPARABILITY" in exc.value.code or "比较" in exc.value.message


def test_base_current_must_be_known_result_ids() -> None:
    with pytest.raises(RenderError):
        render_analysis(
            facts(),
            [],
            make_ctx(),
            comparability=complete_comparison(),
            base_fact=ResultFact("res-unknown", "M01", 100000),
            current_fact=ResultFact("res-1", "M01", 80000),
        )


def test_export_field_allowlist_and_row_cap() -> None:
    many = [
        ResultFact(result_id=f"res-{i}", metric_id="M01", value_cents=i)
        for i in range(60)
    ]
    view = render_analysis(many, [], make_ctx())
    with pytest.raises(RenderError) as exc:
        build_export_payload(view, make_ctx(), max_rows=20)
    assert "ROW_LIMIT" in exc.value.code

    payload = build_export_payload(render_analysis(facts(), [], make_ctx()), make_ctx())
    assert set(payload.keys()) <= {
        "kpis",
        "table_rows",
        "change_hint",
        "evidence",
        "contains_sql",
    }
    assert payload["contains_sql"] is False
    assert "compiled_sql" not in str(payload)
