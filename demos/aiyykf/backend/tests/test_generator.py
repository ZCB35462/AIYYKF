"""A9: the data generator, tested on its own.

Plan 01 (T02) promised 'tests/test_generator.py' and named it in the
acceptance command. The file never existed.

The generator is the first link in the chain — everything downstream
(validation, compilation, execution, the numbers in the answer card)
rests on it. So its contract is worth pinning exactly:

    the same seed produces the same dataset, every time;
    different seeds produce different datasets;
    the toy template's totals are exact, not approximate;
    the dataset records its own hash.

The last one matters most: "the dataset changed" has silently invalidated
a performance comparison before, and a dataset that cannot name itself is
a dataset you cannot trust.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from aiyykf.data.generator import GeneratorConfig, generate


def _gen(tmp_path: Path, seed: int = 42, template: str = "toy-v1"):
    return generate(
        GeneratorConfig(template_version=template, seed=seed, schema_version="v1"),
        tmp_path,
    )


# ---------------------------------------------------------------------------
# determinism
# ---------------------------------------------------------------------------


def test_the_same_seed_produces_the_same_dataset(tmp_path: Path) -> None:
    """同一个种子必须逐字节同一个数据集 —— 否则「可复现」是空话。"""
    a = _gen(tmp_path / "a", seed=42)
    b = _gen(tmp_path / "b", seed=42)
    assert a.dataset_hash == b.dataset_hash


def test_different_seeds_produce_different_datasets(tmp_path: Path) -> None:
    """不同的种子必须给出不同的数据集 —— 否则种子是个摆设。"""
    a = _gen(tmp_path / "a", seed=42)
    b = _gen(tmp_path / "b", seed=7)
    assert a.dataset_hash != b.dataset_hash


def test_the_dataset_hash_is_stable_across_runs(tmp_path: Path) -> None:
    manifest = _gen(tmp_path / "a", seed=42)
    again = _gen(tmp_path / "a", seed=42)
    assert manifest.dataset_hash == again.dataset_hash


def test_the_manifest_names_the_seed_it_used(tmp_path: Path) -> None:
    manifest = _gen(tmp_path / "a", seed=42)
    assert manifest.config.seed == 42
    assert manifest.config.template_version == "toy-v1"
    assert manifest.config.schema_version == "v1"


def test_the_dataset_hash_is_a_sha256_hex_string(tmp_path: Path) -> None:
    manifest = _gen(tmp_path / "a", seed=42)
    assert len(manifest.dataset_hash) == 64
    assert all(c in "0123456789abcdef" for c in manifest.dataset_hash)


# ---------------------------------------------------------------------------
# the toy template's exact numbers
# ---------------------------------------------------------------------------


def test_the_toy_dataset_has_the_documented_physical_count(tmp_path: Path) -> None:
    """toy 模板的物理结存是写死的：14 件。

    注意这是**带符号的结存**，不是行数、也不是数量求和：
    入库(+) 10 + 10 + 1，退货出库(-) 3 + 2 + 1 + 1 = 14。
    事件行数是 7 行 —— 「行数」和「结存」是两个数，
    混为一谈就会把一个错的数写进答案卡。
    """
    db = _gen(tmp_path / "a").database_path
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT COUNT(*) FROM inventory_events").fetchone()[0]
        balance = conn.execute(
            "SELECT COALESCE(SUM(CASE "
            "WHEN event_type IN ('receipt', 'return_receipt') THEN qty "
            "WHEN event_type IN ('fulfillment', 'supplier_return', 'count_loss', 'damage') "
            "THEN -qty ELSE 0 END), 0) FROM inventory_events"
        ).fetchone()[0]
    finally:
        conn.close()
    assert rows == 7
    assert balance == 14


def test_the_toy_dataset_has_the_documented_cash_total(tmp_path: Path) -> None:
    """toy 模板的净现金是写死的：30000 - 10000 = 20000 分。"""
    db = _gen(tmp_path / "a").database_path
    conn = sqlite3.connect(db)
    try:
        net = conn.execute(
            "SELECT SUM(CASE WHEN event_type='payment' THEN amount_cent "
            "ELSE -amount_cent END) FROM cash_events"
        ).fetchone()[0]
    finally:
        conn.close()
    assert net == 20000


def test_the_toy_dataset_has_no_transit_anything(tmp_path: Path) -> None:
    """toy 模板没有调拨 —— 在途量必须是 0，不是「没查」。"""
    db = _gen(tmp_path / "a").database_path
    conn = sqlite3.connect(db)
    try:
        n = conn.execute(
            "SELECT COUNT(*) FROM inventory_events WHERE event_type='transfer'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert n == 0


# ---------------------------------------------------------------------------
# the retail template
# ---------------------------------------------------------------------------


def test_the_retail_template_has_the_documented_february_net(tmp_path: Path) -> None:
    """retail 模板 2 月净收 8,000,000 分 —— 这是对外演示的数字。"""
    db = _gen(tmp_path / "r", template="retail-demo-v1").database_path
    conn = sqlite3.connect(db)
    try:
        feb = conn.execute(
            "SELECT SUM(CASE WHEN event_type='payment' THEN amount_cent "
            "ELSE -amount_cent END) FROM cash_events WHERE occurred_at >= '2026-02'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert feb == 8_000_000


def test_the_retail_template_populates_its_dimension_tables(tmp_path: Path) -> None:
    """retail 模板带维表数据 —— 没有它就查不出中文维度名。"""
    db = _gen(tmp_path / "r", template="retail-demo-v1").database_path
    conn = sqlite3.connect(db)
    try:
        counts = {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("dim_region", "dim_branch", "dim_store", "dim_sku")
        }
    finally:
        conn.close()
    assert all(v > 0 for v in counts.values()), counts


def test_the_toy_template_leaves_the_dimension_tables_empty(tmp_path: Path) -> None:
    """toy 模板没有维表数据 —— 老库的行为必须保持不变。"""
    db = _gen(tmp_path / "t").database_path
    conn = sqlite3.connect(db)
    try:
        n = conn.execute("SELECT COUNT(*) FROM dim_region").fetchone()[0]
    finally:
        conn.close()
    assert n == 0


# ---------------------------------------------------------------------------
# the schema
# ---------------------------------------------------------------------------


def test_the_generated_database_has_the_wide_tables(tmp_path: Path) -> None:
    """明细宽表 + 维表 + 清单必须建出来（没有加工链的中间层）。

    计划 25：口径的可执行形态住指标目录（computation/excludes_rules），
    caliber_change_points / caliber_excludes / caliber_settings 三表已删除。
    """
    db = _gen(tmp_path / "a").database_path
    conn = sqlite3.connect(db)
    try:
        names = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    finally:
        conn.close()
    for table in (
        "cash_events",
        "inventory_events",
        "dim_region",
        "dim_branch",
        "dim_store",
        "dim_sku",
        "dataset_manifest",
    ):
        assert table in names, table
    for table in ("caliber_change_points", "caliber_excludes", "caliber_settings"):
        assert table not in names, table


def test_regenerating_over_an_existing_database_replaces_it(tmp_path: Path) -> None:
    """重新生成要覆盖，不能在旧数据上叠加。"""
    target = tmp_path / "cand"
    _gen(target)
    db = target / "business.sqlite"
    conn = sqlite3.connect(db)
    try:
        before = conn.execute("SELECT COUNT(*) FROM cash_events").fetchone()[0]
    finally:
        conn.close()

    _gen(target)
    conn = sqlite3.connect(db)
    try:
        after = conn.execute("SELECT COUNT(*) FROM cash_events").fetchone()[0]
    finally:
        conn.close()
    assert before == after


def test_the_manifest_points_at_an_existing_database(tmp_path: Path) -> None:
    manifest = _gen(tmp_path / "a")
    assert manifest.database_path.is_file()
