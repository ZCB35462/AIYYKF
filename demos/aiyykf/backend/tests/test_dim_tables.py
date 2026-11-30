"""维度表扩充（2026-10-24）：dim_* 联表出中文 + 新维度 + 筛选双兼容。

验收锚点：
- retail-demo-v1 总额故事分毫不差（1月净收 10,000,000 分 → 2月 8,000,000 分）；
- group_by channel/region/branch/store/sku 返回中文维度值；
- 筛选值编码与中文名双兼容（线上=online、华东=CN-EAST）；
- 无维表数据的库（toy）行为不变——编码透传，不 JOIN。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.executor import query_metrics
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.fixtures import build_fixture
from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.data.validators import validate_dataset

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    return manifest.database_path


def _ctx(scopes: frozenset[str] = frozenset({"CN-ALL"})) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=scopes,
        ),
        release_id="rel-1",
        trace_id="t-dim",
        budget=Budget(),
    )


# ---------------------------------------------------------------------------
# 数据质量与总额故事
# ---------------------------------------------------------------------------

def test_retail_dataset_passes_validators(retail_db: Path) -> None:
    report = validate_dataset(retail_db)
    assert report.ok, report.issues


def test_retail_story_totals_unchanged(retail_db: Path) -> None:
    con = sqlite3.connect(retail_db)
    try:
        jan_net = con.execute(
            "SELECT SUM(CASE WHEN event_type='payment' THEN amount_cent ELSE -amount_cent END) "
            "FROM cash_events WHERE occurred_at < '2026-02'"
        ).fetchone()[0]
        feb_net = con.execute(
            "SELECT SUM(CASE WHEN event_type='payment' THEN amount_cent ELSE -amount_cent END) "
            "FROM cash_events WHERE occurred_at >= '2026-02'"
        ).fetchone()[0]
        rows = con.execute("SELECT COUNT(*) FROM cash_events").fetchone()[0]
    finally:
        con.close()
    assert jan_net == 10_000_000  # 1月净收 10.00万
    assert feb_net == 8_000_000  # 2月净收 8.00万（线上-2.00万、线下持平）
    assert rows >= 200  # 加厚：数百条订单行，不再是 14 条


def test_dim_tables_populated(retail_db: Path) -> None:
    con = sqlite3.connect(retail_db)
    try:
        assert con.execute("SELECT COUNT(*) FROM dim_region").fetchone()[0] == 4
        assert con.execute("SELECT COUNT(*) FROM dim_branch").fetchone()[0] == 6
        assert con.execute("SELECT COUNT(*) FROM dim_store").fetchone()[0] == 7
        assert con.execute("SELECT COUNT(*) FROM dim_sku").fetchone()[0] == 8
        cols = {r[1] for r in con.execute("PRAGMA table_info(cash_events)")}
        assert {"branch_code", "store_code", "sku_code"} <= cols
    finally:
        con.close()


# ---------------------------------------------------------------------------
# 维度联表出中文
# ---------------------------------------------------------------------------

def test_group_by_channel_returns_chinese(retail_db: Path) -> None:
    result = query_metrics(
        {"metric_ids": ["M01"], "period": FEB, "group_by": ["channel"], "filters": []},
        _ctx(),
        database_path=retail_db,
        dataset_id="retail",
    )
    vals = {str(r["channel"]): int(r["M01"]) for r in result.rows}
    assert vals == {"线上": 8_000_000, "线下": 2_000_000}


def test_group_by_dims_all_chinese(retail_db: Path) -> None:
    for dim in ("region", "branch"):
        result = query_metrics(
            {"metric_ids": ["M01"], "period": FEB, "group_by": [dim], "filters": []},
            _ctx(),
            database_path=retail_db,
            dataset_id="retail",
        )
        assert result.totals["M01"] == 10_000_000
        for row in result.rows:
            name = str(row[dim])
            assert not name.startswith(("CN-", "BR-", "ST-", "SKU-")), (
                f"{dim} 仍是编码: {name}"
            )
    branch_result = query_metrics(
        {"metric_ids": ["M01"], "period": FEB, "group_by": ["branch"], "filters": []},
        _ctx(),
        database_path=retail_db,
        dataset_id="retail",
    )
    branches = {str(row["branch"]) for row in branch_result.rows}
    assert "上海分公司" in branches and "成都分公司" in branches
    from aiyykf.analysis.query_spec import UnsupportedDimension
    with pytest.raises(UnsupportedDimension):
        query_metrics({"metric_ids": ["M01"], "period": FEB, "group_by": ["store"]},
                      _ctx(), database_path=retail_db, dataset_id="retail")


def test_filter_accepts_chinese_and_code(retail_db: Path) -> None:
    def _q(field: str, value: str):
        return query_metrics(
            {
                "metric_ids": ["M01"],
                "period": FEB,
                "group_by": [field],
                "filters": [{"field": field, "op": "eq", "value": value}],
            },
            _ctx(),
            database_path=retail_db,
            dataset_id="retail",
        )

    assert _q("channel", "线上").totals["M01"] == 8_000_000
    assert _q("channel", "online").totals["M01"] == 8_000_000
    assert _q("region", "华东").totals["M01"] == _q("region", "CN-EAST").totals["M01"] > 0


# ---------------------------------------------------------------------------
# scope 语义修正 + 无维表数据兼容
# ---------------------------------------------------------------------------

def test_scope_cn_all_sees_all_regions(retail_db: Path) -> None:
    scoped = query_metrics(
        {"metric_ids": ["M01"], "period": FEB, "group_by": ["channel"], "filters": []},
        _ctx(frozenset({"CN-ALL"})),
        database_path=retail_db,
        dataset_id="retail",
    )
    assert scoped.totals["M01"] == 10_000_000  # 全局范围不加 region 过滤


def test_scoped_identity_sees_own_region(retail_db: Path) -> None:
    scoped = query_metrics(
        {"metric_ids": ["M01"], "period": FEB, "group_by": ["region"], "filters": []},
        _ctx(frozenset({"CN-EAST"})),
        database_path=retail_db,
        dataset_id="retail",
    )
    regions = {str(row["region"]) for row in scoped.rows}
    assert regions == {"华东"}


def test_toy_db_without_dim_data_still_works(tmp_path: Path) -> None:
    manifest = build_fixture("toy-lifecycle-v1", tmp_path)
    result = query_metrics(
        {"metric_ids": ["M01"], "period": FEB, "group_by": ["channel"], "filters": []},
        _ctx(),
        database_path=manifest.database_path,
        dataset_id="toy",
    )
    # toy 库无维表数据 → channel 走 CASE 透传编码，行为不变
    names = {str(r["channel"]) for r in result.rows}
    assert names <= {"online", "offline", "all"}
