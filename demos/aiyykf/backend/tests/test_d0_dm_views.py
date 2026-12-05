"""D0 Task 2（计划 25 R1 重钉）：DM 行级消费视图契约与旧库兼容探针。

验收锚点（对应 18-D0 计划 Task 2）：

- dm_cash / dm_inventory 是明细宽表的**行级拷贝**（裁列 + 计算列），**不聚合**：
  行数/金额/数量与明细宽表分毫不差；指标聚合由受控编译器按指标目录的
  computation 查询时生成（GROUP BY），视图不物化 metric_id/metric_value。
- dm_cash 带事件 id + 归属列 + 授权维度列 —— 下钻（record_refs）与归属期
  过滤都在行级视图上完成；dm_inventory 带快照事件列（M14/M15 余额由
  编译器在事件行上查询时聚合）。M03（净收款）由程序派生，DM 不伪造
  第三份事实。
- 空视图 + 非空明细宽表必须报告「未产出」，不可认定为 0 业务。
- 旧库只在隔离候选副本上迁移/验证；活动库不被修改。
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from aiyykf.data.generator import GeneratorConfig, generate

# DM 行级视图的列契约（与 data/dm_views._CASH_COLS/_INVENTORY_COLS 一致）。
CASH_VIEW_COLS = (
    "event_id",
    "event_type",
    "amount_cent",
    "source_ref",
    "business_date",
    "occurred_at",
    "region_code",
    "channel",
    "branch_code",
    "store_code",
    "sku_code",
    "attributed_period",
    "attributed_date",
)

INVENTORY_VIEW_COLS = (
    "event_id",
    "event_type",
    "sku_id",
    "location_id",
    "qty",
    "business_date",
    "occurred_at",
    "source_ref",
    "region_code",
    "attributed_period",
)


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    return manifest.database_path


def _view_names(db: sqlite3.Connection) -> set[str]:
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='view'")}


def _columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in db.execute(f"PRAGMA table_info({table})")}


# --- 注册表（供任务 3 / 任务 5 消费） --------------------------------------


def test_view_registry_frozen_for_downstream_tasks() -> None:
    from aiyykf.data import dm_views
    from aiyykf.data.dm_views import DM_CASH_VIEWS, DM_INVENTORY_VIEWS

    assert DM_CASH_VIEWS == ("dm_cash", "dm_cash_daily")
    assert DM_INVENTORY_VIEWS == ("dm_inventory", "dm_inventory_daily")
    # 单据/快照专用视图已并入行级视图（dm_cash 就是下钻投影）。
    assert not hasattr(dm_views, "DM_RECORD_VIEWS")


# --- 行级拷贝：与明细宽表独立求和一致（服务不丢数）------------------------


def test_payment_refund_views_match_the_detail_sums(retail_db: Path) -> None:
    """DM 行级视图的求和必须与明细宽表独立求和一致 —— 服务不丢数。

    支付/退款两侧不再分居两张聚合视图：dm_cash 是行级拷贝，
    两侧各自求和都与 cash_events 同类事件分毫不差。
    """
    with sqlite3.connect(retail_db) as db:
        names = _view_names(db)
        assert {"dm_cash", "dm_inventory"} <= names
        for event_type in ("payment", "refund"):
            assert (
                db.execute(
                    "SELECT COALESCE(SUM(amount_cent), 0) FROM dm_cash "
                    "WHERE event_type = ?",
                    (event_type,),
                ).fetchone()[0]
                == db.execute(
                    "SELECT COALESCE(SUM(amount_cent), 0) FROM cash_events "
                    "WHERE event_type = ?",
                    (event_type,),
                ).fetchone()[0]
            ), event_type


def test_cash_views_split_metrics_and_never_invent_m03(retail_db: Path) -> None:
    """行级视图不物化指标；支付/退款以 event_type 区分，M03 程序派生。"""
    with sqlite3.connect(retail_db) as db:
        cols = _columns(db, "dm_cash")
        assert "metric_id" not in cols
        assert "metric_value" not in cols
        types = {r[0] for r in db.execute("SELECT DISTINCT event_type FROM dm_cash")}
    assert types == {"payment", "refund"}
    # M03=支付−退款 由程序派生，DM 不伪造第三份事实。
    from aiyykf.analysis.compiler import DERIVED_METRICS

    assert DERIVED_METRICS["M03"] == ("M01", "M02")


def test_payment_refund_views_emit_unique_row_keys(retail_db: Path) -> None:
    """行级视图的行键（event_id）必须唯一，不得重复放大。"""
    with sqlite3.connect(retail_db) as db:
        for view in ("dm_cash", "dm_inventory"):
            total, distinct = db.execute(
                f"SELECT COUNT(*), COUNT(DISTINCT event_id) FROM {view}"
            ).fetchone()
            assert total > 0, f"{view} 为空"
            assert total == distinct, f"{view} 行键重复"


def test_cash_dm_view_columns(retail_db: Path) -> None:
    with sqlite3.connect(retail_db) as db:
        assert set(CASH_VIEW_COLS) == _columns(db, "dm_cash")


def test_inventory_dm_view_matches_detail_and_columns(retail_db: Path) -> None:
    with sqlite3.connect(retail_db) as db:
        assert "dm_inventory" in _view_names(db)
        assert set(INVENTORY_VIEW_COLS) == _columns(db, "dm_inventory")
        assert db.execute("SELECT COUNT(*) FROM dm_inventory").fetchone()[0] > 0
        assert (
            db.execute(
                "SELECT COALESCE(SUM(qty), 0) FROM dm_inventory "
                "WHERE event_type = 'receipt'"
            ).fetchone()[0]
            == db.execute(
                "SELECT COALESCE(SUM(qty), 0) FROM inventory_events "
                "WHERE event_type = 'receipt'"
            ).fetchone()[0]
        )


# --- 下钻/快照所需列都在行级视图上（安全投影成立）--------------------------


def test_record_and_snapshot_columns_live_on_the_row_level_views(retail_db: Path) -> None:
    """事件 id + 归属列 + 授权维度列（下钻）与快照事件列（余额）都齐。

    库存快照与现金单据按同一口径下钻/取余额 —— 不是被声明为不可下钻：
    dm_cash 行数 == cash_events、dm_inventory 行数 == inventory_events。
    """
    with sqlite3.connect(retail_db) as db:
        cash_cols = _columns(db, "dm_cash")
        assert {
            "event_id",
            "business_date",
            "attributed_date",
            "attributed_period",
            "region_code",
            "channel",
            "branch_code",
            "store_code",
            "sku_code",
        } <= cash_cols
        assert (
            db.execute("SELECT COUNT(*) FROM dm_cash").fetchone()[0]
            == db.execute("SELECT COUNT(*) FROM cash_events").fetchone()[0]
        )

        inv_cols = _columns(db, "dm_inventory")
        assert {
            "event_id",
            "event_type",
            "sku_id",
            "location_id",
            "qty",
            "business_date",
            "occurred_at",
            "region_code",
            "attributed_period",
        } <= inv_cols
        assert (
            db.execute("SELECT COUNT(*) FROM dm_inventory").fetchone()[0]
            == db.execute("SELECT COUNT(*) FROM inventory_events").fetchone()[0]
        )


# --- validate_dm_views：缺失 / 空视图 / 不匹配 / 未加工 ----------------------


def test_validate_reports_clean_on_generated_candidate(retail_db: Path) -> None:
    from aiyykf.data.dm_views import validate_dm_views

    with sqlite3.connect(retail_db) as db:
        assert validate_dm_views(db) == []


def _empty_cash_view_sql() -> str:
    """与发布 DDL 同列、只加 WHERE 1=0 —— 空视图伪造（计划 25 (c)）。"""
    return (
        "SELECT event_id, event_type, amount_cent, source_ref, "
        "substr(occurred_at, 1, 10) AS business_date, occurred_at, region_code, "
        "channel, branch_code, store_code, sku_code, "
        "substr(occurred_at, 1, 7) AS attributed_period, "
        "substr(occurred_at, 1, 10) AS attributed_date "
        "FROM cash_events WHERE 1=0"
    )


def _empty_inventory_view_sql() -> str:
    return (
        "SELECT event_id, event_type, sku_id, location_id, qty, "
        "substr(occurred_at, 1, 10) AS business_date, occurred_at, source_ref, "
        "region_code, substr(occurred_at, 1, 7) AS attributed_period "
        "FROM inventory_events WHERE 1=0"
    )


def test_empty_views_with_source_events_reports_unprocessed(retail_db: Path, tmp_path: Path) -> None:
    """空视图 + 非空明细宽表 = 未产出，绝不认定为 0 业务。"""
    from aiyykf.data.dm_views import validate_dm_views

    isolated = tmp_path / "unprocessed.sqlite"
    shutil.copy(retail_db, isolated)
    with sqlite3.connect(isolated) as db:
        for view, body in (
            ("dm_cash", _empty_cash_view_sql()),
            ("dm_inventory", _empty_inventory_view_sql()),
        ):
            db.execute(f"DROP VIEW {view}")
            # 视图「存在但空」—— 发布残缺/被改坏的等价形态（同列 WHERE 1=0）。
            db.execute(f"CREATE VIEW {view} AS {body}")
        db.commit()
        reasons = validate_dm_views(db)
    joined = " ".join(reasons)
    assert reasons, "空视图不可通过校验"
    assert "空视图" in joined
    assert "不可认定为 0 业务" in joined


def test_tampered_dm_view_reports_mismatch_or_empty(retail_db: Path, tmp_path: Path) -> None:
    from aiyykf.data.dm_views import validate_dm_views

    isolated = tmp_path / "tampered.sqlite"
    shutil.copy(retail_db, isolated)
    with sqlite3.connect(isolated) as db:
        db.execute("DROP VIEW dm_cash")
        db.execute("CREATE VIEW dm_cash AS SELECT * FROM cash_events WHERE 1=0")
        db.commit()
        reasons = validate_dm_views(db)
    assert any(("不匹配" in r) or ("空视图" in r) for r in reasons), reasons


# --- 旧库：隔离候选迁移/验证，活动库不被修改 --------------------------------


def _strip_to_legacy_shape(db_path: Path) -> None:
    """把生成库裁成 T03 旧形态：只留原始事件表，无 DM 视图/维表。

    （caliber_* 三表已是历史 —— schema 里没有它们，无需再删。）
    """
    with sqlite3.connect(db_path) as db:
        for view in ("dm_cash", "dm_inventory"):
            db.execute(f"DROP VIEW IF EXISTS {view}")
        for table in (
            "dim_region",
            "dim_branch",
            "dim_store",
            "dim_sku",
            "dataset_manifest",
        ):
            db.execute(f"DROP TABLE IF EXISTS {table}")
        db.commit()


def test_legacy_db_migrated_only_in_isolated_candidate(tmp_path: Path) -> None:
    from aiyykf.data.dm_views import (
        create_dm_views,
        table_schema_sql,
        validate_dm_views,
    )

    # 活动旧库：T03 形态（仅原始事件表），保持只读参照。
    seed = generate(
        GeneratorConfig(template_version="toy-v1", seed=1, schema_version="v1"),
        tmp_path / "seed",
    )
    legacy = tmp_path / "active-legacy.sqlite"
    shutil.copy(seed.database_path, legacy)
    _strip_to_legacy_shape(legacy)

    with sqlite3.connect(legacy) as db:
        assert not (_view_names(db) & {"dm_cash", "dm_inventory"})
        missing = validate_dm_views(db)
    assert any("缺失视图" in r for r in missing), missing

    # 受控迁移：只复制到隔离候选文件后补建维表、建行级视图并验证。
    # 明细宽表（原始事件）旧库本来就有 —— 迁移后应完整可服务。
    candidate = tmp_path / "candidate.sqlite"
    shutil.copy(legacy, candidate)
    with sqlite3.connect(candidate) as db:
        db.executescript(table_schema_sql())
        create_dm_views(db)
        reasons = validate_dm_views(db)
        assert {"dm_cash", "dm_inventory"} <= _view_names(db)
    assert reasons == [], f"迁移后不应残留限制: {reasons}"

    # 活动库未被修改：仍然没有任何 DM 视图。
    with sqlite3.connect(legacy) as db:
        assert not (_view_names(db) & {"dm_cash", "dm_inventory"})
