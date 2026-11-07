"""T08 business projection: AnalysisResultView has no technical SQL."""

from __future__ import annotations

from aiyykf.analysis.render import ModelClaim, ResultFact, render_analysis
from aiyykf.core.contracts import AnalysisResult, project_business_result
from aiyykf.core.identity import Identity
from aiyykf.core.contracts import RequestContext
from aiyykf.core.settings import Budget


def test_business_projection_strips_sql_fields() -> None:
    result = AnalysisResult(
        result_id="res-1",
        run_id="run-1",
        query_hash="qh",
        dataset_id="ds",
        catalog_version="v1",
        metric_definitions={"M01": "支付成功金额"},
        rows=[{"M01": 1}],
        totals={"M01": 1},
        period_or_as_of={"start": "a", "end": "b"},
        scope_summary="s",
        data_cutoff="t",
        status="completed",
        compiled_sql="SELECT 1",
        sql_params={"x": 1},
        system_prompt="secret",
    )
    projected = project_business_result(result, Identity(user_id="u", capabilities=frozenset(), data_scopes=frozenset()))
    assert "compiled_sql" not in projected
    assert "sql_params" not in projected
    assert "system_prompt" not in projected
    assert projected["result_id"] == "res-1"


def test_render_view_dict_export_safe() -> None:
    ctx = RequestContext(
        identity=Identity(
            user_id="ops",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="r",
        trace_id="t",
        budget=Budget(),
    )
    view = render_analysis(
        [ResultFact("res-1", "M01", 100, label="支付成功金额")],
        [ModelClaim(kind="explain", text="ok", result_refs=("res-1",))],
        ctx,
    )
    dumped = str(view.evidence) + str(view.kpis) + str(view.model_text_safe)
    assert "SELECT" not in dumped
    assert "api_key" not in dumped
