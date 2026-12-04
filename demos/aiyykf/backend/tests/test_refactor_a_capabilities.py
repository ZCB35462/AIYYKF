import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.core.assets import catalog_path
from aiyykf.core.identity import Identity
from aiyykf.data.generator import GeneratorConfig, generate


@pytest.fixture
def database(tmp_path):
    return generate(GeneratorConfig(template_version="retail-demo-v1", seed=42,
                                   schema_version="v1"), tmp_path).database_path


def identity(scopes=frozenset({"CN-ALL"}), caps=frozenset({"run_analysis"})):
    return Identity(user_id="viewer", capabilities=caps, data_scopes=scopes)


def resolve(database, who=None):
    from aiyykf.analysis.capabilities import resolve_capabilities
    return {c.metric_id: c for c in resolve_capabilities(catalog=load_catalog(catalog_path()),
        database_path=database, identity=who or identity())}


def test_only_supported_cash_metrics_are_exposed(database):
    caps = resolve(database)
    assert {mid for mid, c in caps.items() if c.available} == {"M01", "M02", "M03", "M04", "M06"}
    assert "customer" not in caps["M01"].dimensions
    assert "sku" not in caps["M01"].dimensions
    assert "region" in caps["M01"].dimensions


@pytest.mark.parametrize("who", [identity(frozenset()), identity(caps=frozenset())])
def test_no_authority_no_capabilities(database, who):
    assert not any(c.available for c in resolve(database, who).values())


def test_missing_order_identity_disables_count_and_average(database):
    with sqlite3.connect(database) as conn:
        conn.execute("UPDATE cash_events SET source_ref=NULL WHERE event_type='payment'")
    caps = resolve(database)
    assert caps["M01"].available
    assert not caps["M04"].available
    assert not caps["M06"].available


def test_view_drift_is_rechecked(database):
    assert resolve(database)["M01"].available
    with sqlite3.connect(database) as conn:
        conn.execute("DROP VIEW dm_cash")
        conn.execute("CREATE VIEW dm_cash AS SELECT * FROM cash_events")
    assert not resolve(database)["M01"].available


def test_missing_view_is_not_created(database):
    with sqlite3.connect(database) as conn:
        conn.execute("DROP VIEW dm_cash")
    assert not resolve(database)["M01"].available
    with sqlite3.connect(database) as conn:
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='dm_cash'").fetchone()


def test_missing_database_is_not_created(tmp_path):
    path = tmp_path / "missing.sqlite"
    assert not any(c.available for c in resolve(path).values())
    assert not path.exists()


def test_unmapped_region_disables_data(database):
    with sqlite3.connect(database) as conn:
        conn.execute("UPDATE cash_events SET region_code='UNKNOWN'")
    assert not resolve(database)["M01"].available


def test_missing_records_preserves_queryable_schema(database):
    with sqlite3.connect(database) as conn:
        conn.execute("DELETE FROM cash_events")
    assert resolve(database)["M01"].available


def test_global_fixture_remains_queryable_only_for_global_scope(tmp_path):
    from aiyykf.data.fixtures import build_fixture
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    assert resolve(db)["M01"].available
    assert not resolve(db, identity(frozenset({"CN-EAST"})))["M01"].available


def test_missing_base_computation_disables_derived(database):
    from dataclasses import replace
    from aiyykf.analysis.capabilities import resolve_capabilities
    cat = load_catalog(catalog_path())
    cat.metrics["M01"] = replace(cat.get("M01"), computation=None)
    caps = {c.metric_id: c for c in resolve_capabilities(catalog=cat, database_path=database, identity=identity())}
    assert not caps["M01"].available
    assert not caps["M03"].available
    assert not caps["M06"].available


def test_independent_inventory_failure_does_not_hide_cash(database):
    with sqlite3.connect(database) as conn:
        conn.execute("DROP VIEW dm_inventory")
    assert resolve(database)["M01"].available


def test_missing_region_dimension_is_safe_unavailable(database):
    with sqlite3.connect(database) as conn:
        conn.execute("DROP TABLE dim_region")
    assert not resolve(database)["M01"].available


def test_governed_inventory_flow_can_be_enabled_without_snapshot(database):
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE dim_location(location_code TEXT PRIMARY KEY, region_code TEXT)")
        conn.execute("INSERT INTO dim_location SELECT DISTINCT location_id, region_code FROM inventory_events")
        conn.execute("INSERT OR IGNORE INTO dim_sku SELECT DISTINCT sku_id, sku_id, 'fixture' FROM inventory_events")
    caps = resolve(database)
    assert caps["M08"].available
    assert not caps["M14"].available
    assert not caps["M15"].available


def test_exclusion_fixture_has_governed_regions(tmp_path):
    db = generate(GeneratorConfig(template_version="retail-excludes-v1", seed=42, schema_version="v1"), tmp_path).database_path
    assert resolve(db)["M01"].available


def test_bad_measure_does_not_become_discoverable(database):
    from dataclasses import replace
    from aiyykf.analysis.capabilities import resolve_capabilities
    cat = load_catalog(catalog_path())
    metric = cat.get("M01")
    cat.metrics["M01"] = replace(metric, computation=replace(metric.computation, measure="qty"))
    caps = {c.metric_id: c for c in resolve_capabilities(catalog=cat, database_path=database, identity=identity())}
    assert not caps["M01"].available
    assert not caps["M03"].available


def test_invalid_branch_mapping_hides_dimension_without_hiding_metric(database):
    with sqlite3.connect(database) as conn:
        conn.execute("DELETE FROM dim_branch")
    cap = resolve(database)["M01"]
    assert cap.available
    assert "branch" not in cap.dimensions

