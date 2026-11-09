import sqlite3

from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.data.transform import build_dimensions
from aiyykf.data.validators import validate_dataset_detailed

DIM_TABLES = ("dim_region", "dim_branch", "dim_store", "dim_sku")


def _dim_counts(db: sqlite3.Connection) -> dict[str, int]:
    return {
        table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in DIM_TABLES
    }


def test_region_keys_match_ods_source(tmp_path):
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    with sqlite3.connect(manifest.database_path) as db:
        ods = {row[0] for row in db.execute("SELECT region_code FROM ods_dim_region")}
        dim = {row[0] for row in db.execute("SELECT region_code FROM dim_region")}
    assert ods and ods == dim


def test_build_dimensions_idempotent(tmp_path):
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    with sqlite3.connect(manifest.database_path) as db:
        original = _dim_counts(db)
        assert all(count > 0 for count in original.values())

        build_dimensions(db)
        assert _dim_counts(db) == original

        build_dimensions(db)
        assert _dim_counts(db) == original


def test_all_four_ods_dim_key_sets(tmp_path):
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    pairs = (
        ("ods_dim_region", "dim_region", "region_code"),
        ("ods_dim_branch", "dim_branch", "branch_code"),
        ("ods_dim_store", "dim_store", "store_code"),
        ("ods_dim_sku", "dim_sku", "sku_code"),
    )
    with sqlite3.connect(manifest.database_path) as db:
        for ods_table, dim_table, key in pairs:
            ods = {row[0] for row in db.execute(f"SELECT {key} FROM {ods_table}")}
            dim = {row[0] for row in db.execute(f"SELECT {key} FROM {dim_table}")}
            assert ods and ods == dim


def test_toy_dimensions_have_no_invented_rows(tmp_path):
    manifest = generate(
        GeneratorConfig(template_version="toy-lifecycle-v1", seed=1, schema_version="v1"),
        tmp_path,
    )
    tables = (
        "ods_dim_region",
        "ods_dim_branch",
        "ods_dim_store",
        "ods_dim_sku",
        "dim_region",
        "dim_branch",
        "dim_store",
        "dim_sku",
    )
    with sqlite3.connect(manifest.database_path) as db:
        for table in tables:
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_deleted_branch_parent_blocks_activation(tmp_path):
    """QR-DIM-013：维度父级缺失的错误种子必须阻断激活。"""
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    with sqlite3.connect(manifest.database_path) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("DELETE FROM dim_branch WHERE branch_code='BR-E1'")
        db.commit()
    report = validate_dataset_detailed(manifest.database_path)
    assert report.ok is False
    assert report.blocking_codes() == ["QR-DIM-013"]
    assert any(
        f.code == "QR-DIM-013" and f.blocks_activation and "BR-E1" in f.detail
        for f in report.findings
    )


def test_missing_fact_branch_code_blocks_activation(tmp_path):
    """QR-DIM-013：事实维度引用缺失的错误种子必须阻断激活。"""
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    with sqlite3.connect(manifest.database_path) as db:
        db.execute("UPDATE cash_events SET branch_code='BR-NOT-THERE'")
        db.commit()
    report = validate_dataset_detailed(manifest.database_path)
    assert report.ok is False
    assert report.blocking_codes() == ["QR-DIM-013"]
    assert any(
        f.code == "QR-DIM-013"
        and f.blocks_activation
        and f.detail.startswith("事实维度缺失：cash_events.branch_code")
        and "BR-NOT-THERE" in f.detail
        for f in report.findings
    )


def test_missing_dwd_fact_branch_code_blocks_activation(tmp_path):
    """QR-DIM-013：DWD 事实维度引用缺失的错误种子必须阻断激活。"""
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    with sqlite3.connect(manifest.database_path) as db:
        db.execute("UPDATE dwd_cash_fact SET branch_code='BR-DWD-NOT-THERE'")
        db.commit()
    report = validate_dataset_detailed(manifest.database_path)
    assert report.ok is False
    assert any(
        f.code == "QR-DIM-013"
        and f.blocks_activation
        and "dwd_cash_fact.branch_code" in f.detail
        for f in report.findings
    )
