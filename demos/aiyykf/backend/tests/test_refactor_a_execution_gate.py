import pytest

from aiyykf.analysis.executor import query_metrics
from aiyykf.analysis.query_spec import ValidationException
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate


@pytest.mark.parametrize("mid", ["M15", "M05"])
def test_unavailable_metric_is_denied_at_execution(tmp_path, mid):
    db = generate(GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"), tmp_path).database_path
    ctx = RequestContext(identity=Identity(user_id="all", capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset({"CN-ALL"})), release_id=None, trace_id="gate", budget=Budget())
    spec = {"metric_ids": [mid], **({"as_of": "2026-02-28"} if mid == "M15" else
        {"period": {"start": "2026-02-01", "end": "2026-03-01"}})}
    with pytest.raises(ValidationException) as exc:
        query_metrics(spec, ctx, database_path=db, dataset_id="test")
    assert exc.value.code == "METRIC_UNAVAILABLE"


def test_cached_query_rechecks_dm_fingerprint(tmp_path):
    import sqlite3
    from aiyykf.analysis.tools import make_query_metrics_tool
    db = generate(GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"), tmp_path).database_path
    ctx = RequestContext(identity=Identity(user_id="all", capabilities=frozenset({"run_analysis"}), data_scopes=frozenset({"CN-ALL"})), release_id=None, trace_id="cache", budget=Budget())
    tool = make_query_metrics_tool(ctx=ctx, database_path=db, dataset_id="test")
    args = {"metric_ids": ["M01"], "period": {"start": "2026-02-01", "end": "2026-03-01"}}
    assert tool(**args)["totals"]
    with sqlite3.connect(db) as conn:
        conn.execute("DROP VIEW dm_cash")
        conn.execute("CREATE VIEW dm_cash AS SELECT * FROM cash_events")
    with pytest.raises(ValidationException):
        tool(**args)


def test_record_fetch_rechecks_region_and_view(tmp_path):
    import sqlite3
    from aiyykf.analysis.compare import _fetch_records
    db = generate(GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"), tmp_path).database_path
    ctx = RequestContext(identity=Identity(user_id="east", capabilities=frozenset({"run_analysis"}), data_scopes=frozenset({"CN-EAST"})), release_id=None, trace_id="records", budget=Budget())
    with sqlite3.connect(db) as conn:
        refs = [r[0] for r in conn.execute("SELECT event_id FROM cash_events WHERE region_code!='CN-EAST' LIMIT 3")]
    assert refs
    assert _fetch_records(db, refs, ctx=ctx) == []
    with sqlite3.connect(db) as conn:
        conn.execute("DROP VIEW dm_cash")
        conn.execute("CREATE VIEW dm_cash AS SELECT * FROM cash_events")
    from aiyykf.analysis.executor import ExecutionError
    with pytest.raises(ExecutionError) as exc:
        _fetch_records(db, refs, ctx=ctx)
    assert exc.value.code == "DM_VIEW_DRIFT"


def test_tool_cache_does_not_survive_dataset_content_change(tmp_path):
    import sqlite3
    from aiyykf.analysis.tools import make_query_metrics_tool
    db = generate(GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"), tmp_path).database_path
    ctx = RequestContext(identity=Identity(user_id="all", capabilities=frozenset({"run_analysis"}), data_scopes=frozenset({"CN-ALL"})), release_id=None, trace_id="data-change", budget=Budget())
    tool = make_query_metrics_tool(ctx=ctx, database_path=db, dataset_id="unchanged-id")
    args = {"metric_ids": ["M01"], "period": {"start": "2026-02-01", "end": "2026-03-01"}}
    before = tool(**args)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE cash_events SET amount_cent=amount_cent+100 WHERE event_type='payment'")
    after = tool(**args)
    assert after["totals"]["M01"] > before["totals"]["M01"]
    assert not after["cached"]

