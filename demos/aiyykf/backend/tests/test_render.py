"""T08 render/projection tests: no SQL, claim binding, export auth."""

from __future__ import annotations

import pytest

from aiyykf.analysis.comparison import complete_comparison
from aiyykf.analysis.provenance import check_evidence
from aiyykf.analysis.render import (
    ModelClaim,
    RenderError,
    ResultFact,
    build_export_payload,
    render_analysis,
)
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import AccessDenied, Identity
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


def test_render_binds_amounts_from_result_not_model() -> None:
    view = render_analysis(
        facts(),
        [
            ModelClaim(kind="explain", text="支付为 300 元", result_refs=("res-1",)),
            ModelClaim(kind="explain", text="利润 999999 元", result_refs=()),
        ],
        make_ctx(),
    )
    assert view.kpis[0]["value_cents"] == 30000
    assert any("300" in t or "支付" in t for t in view.model_text_safe)
    # unbound claim dropped
    assert not any("999999" in t for t in view.model_text_safe)
    assert view.requires_manual_review is True


def test_render_unknown_result_ref_rejected() -> None:
    with pytest.raises(RenderError):
        render_analysis(
            facts(),
            [ModelClaim(kind="explain", text="x", result_refs=("res-evil",))],
            make_ctx(),
        )


def test_view_and_export_have_no_sql() -> None:
    view = render_analysis(facts(), [], make_ctx(), comparability=complete_comparison(),
                          base_fact=facts()[0], current_fact=ResultFact("res-1", "M01", 8000))
    blob = str(view.__dict__) + str(build_export_payload(view, make_ctx()))
    assert "SELECT" not in blob
    assert "compiled_sql" not in blob
    assert view.change_hint is not None
    assert view.change_hint["state"] == "hit"


def test_export_denied_without_capability() -> None:
    view = render_analysis(facts(), [], make_ctx())
    with pytest.raises(AccessDenied):
        build_export_payload(view, make_ctx(frozenset({"view_history"})))


def test_evidence_requires_core_fields() -> None:
    assert check_evidence({"metric_definitions": {"M01": "x"}, "period_or_as_of": "p",
                           "data_cutoff": "t", "auth_scopes": ["CN-ALL"]}).ok
    assert not check_evidence({"metric_definitions": {}}).ok
