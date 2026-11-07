"""Follow-up: tool payload must include group_by rows (review Important)."""

from __future__ import annotations

from pathlib import Path

from aiyykf.agents.registry import ToolRegistry
from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.tools import register_analysis_tools
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.fixtures import build_fixture


def test_query_metrics_payload_includes_group_rows(tmp_path: Path) -> None:
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    ctx = RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="r",
        trace_id="t",
        budget=Budget(),
    )
    registry = ToolRegistry()
    catalog = load_catalog(
        Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    )
    register_analysis_tools(
        registry,
        ctx=ctx,
        database_path=db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    fn = registry._tools["query_metrics"].fn
    payload = fn(
        metric_ids=["M01"],
        period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
        group_by=["region"],
    )
    assert "rows" in payload
    assert isinstance(payload["rows"], list)
    assert payload["row_count"] >= 1
    assert "M01" in payload["totals"]
    if payload["rows"]:
        assert "M01" in payload["rows"][0] or "region" in payload["rows"][0]
