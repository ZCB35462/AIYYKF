"""T02 contracts: business projection strips technical fields; schema strictness."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from aiyykf.core.contracts import (
    AnalysisResult,
    ErrorBody,
    RequestContext,
    project_business_result,
)
from aiyykf.core.identity import Identity


def make_identity() -> Identity:
    return Identity(
        user_id="ops_east",
        capabilities={"run_analysis"},
        data_scopes={"CN-EAST"},
        doc_scopes=set(),
        grant_revision=1,
    )


def test_project_business_result_strips_sql_and_prompt() -> None:
    result = AnalysisResult(
        result_id="res-1",
        run_id="run-1",
        query_hash="qh",
        dataset_id="ds-1",
        catalog_version="c1",
        metric_definitions={"M03": "期间净收款"},
        rows=[{"channel": "online", "M03": 56500}],
        totals={"M03": 56500},
        period_or_as_of={"start": "2026-02-01", "end": "2026-03-01"},
        scope_summary="2026-02 线上",
        data_cutoff="2026-03-02T00:00:00+08:00",
        status="completed",
        limitations=[],
        record_refs=["ord-1"],
        compiled_sql="SELECT secret",
        sql_params={"uid": 1},
        system_prompt="You are ...",
    )
    projected = project_business_result(result, make_identity())
    assert "compiled_sql" not in projected
    assert "sql_params" not in projected
    assert "system_prompt" not in projected
    assert projected["result_id"] == "res-1"
    assert projected["totals"]["M03"] == 56500


def test_analysis_result_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        AnalysisResult(
            result_id="res-1",
            run_id="run-1",
            query_hash="qh",
            dataset_id="ds-1",
            catalog_version="c1",
            metric_definitions={},
            rows=[],
            totals={},
            period_or_as_of={},
            scope_summary="",
            data_cutoff="",
            status="completed",
            limitations=[],
            record_refs=[],
            unexpected_field="nope",
        )


def test_error_body_safe_details_only() -> None:
    err = ErrorBody(code="ACCESS_DENIED", message="无权访问", trace_id="t-1")
    assert err.retryable is False
    assert err.safe_details == {}
    dumped = err.model_dump()
    assert "sql" not in dumped


def test_request_context_carries_budget() -> None:
    from aiyykf.core.settings import Budget

    ctx = RequestContext(
        identity=make_identity(),
        release_id="rel-1",
        trace_id="t-2",
        budget=Budget(),
    )
    # 默认预算来自 server-policy.yaml（A8）；这里断言它是个有限值。
    assert 0 < ctx.budget.max_model_requests_per_turn <= 100
