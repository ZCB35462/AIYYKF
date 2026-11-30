import sqlite3

from aiyykf.data.generator import GeneratorConfig, _retail_dims, generate
from aiyykf.data.validators import validate_dataset_detailed

DIM_TABLES = ("dim_region", "dim_branch", "dim_store", "dim_sku")
DIM_KEYS = {
    "dim_region": "region_code",
    "dim_branch": "branch_code",
    "dim_store": "store_code",
    "dim_sku": "sku_code",
}


def _dim_counts(db: sqlite3.Connection) -> dict[str, int]:
    return {
        table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in DIM_TABLES
    }


def test_retail_dim_keys_match_seed_source(tmp_path):
    """维表由生成器直接种入：四张 dim_* 的键集必须与种子行完全一致。"""
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    with sqlite3.connect(manifest.database_path) as db:
        for table, rows in _retail_dims().items():
            seeded = {row[0] for row in rows}
            dim = {row[0] for row in db.execute(f"SELECT {DIM_KEYS[table]} FROM {table}")}
            assert seeded and seeded == dim


def test_generate_twice_same_seed_same_dims(tmp_path):
    """同种子重放：两次生成的维表行数与内容一致（维度种子幂等）。"""
    paths = []
    for name in ("run-a", "run-b"):
        manifest = generate(
            GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
            tmp_path / name,
        )
        paths.append(manifest.database_path)
    with sqlite3.connect(paths[0]) as db_a, sqlite3.connect(paths[1]) as db_b:
        assert all(count > 0 for count in _dim_counts(db_a).values())
        assert _dim_counts(db_a) == _dim_counts(db_b)
        for table, key in DIM_KEYS.items():
            keys_a = {row[0] for row in db_a.execute(f"SELECT {key} FROM {table}")}
            keys_b = {row[0] for row in db_b.execute(f"SELECT {key} FROM {table}")}
            assert keys_a == keys_b


def test_toy_dimensions_have_no_invented_rows(tmp_path):
    manifest = generate(
        GeneratorConfig(template_version="toy-lifecycle-v1", seed=1, schema_version="v1"),
        tmp_path,
    )
    with sqlite3.connect(manifest.database_path) as db:
        for table in DIM_TABLES:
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
