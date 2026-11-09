"""D0 Task 2：DM 消费视图契约与旧库兼容探针。

验收锚点（对应 18-D0 计划 Task 2）：

- dm_payment_daily / dm_refund_daily 从 ads_cash_metric 拆分投影：
  M01/M04 只进支付视图、M02 只进退款视图；同一行键的 metric_value /
  event_count / caliber_version 与 ADS 实存行一致。M03（净收款）由程序
  派生，DM 不伪造第三份事实。
- dm_inventory_metric 从 ads_inventory_metric 投影；dm_inventory_snapshot_events
  与 dm_cash_records 以只读视图从 DWD 投影必要列（含与主查询相同的归属
  日期与授权范围列），ChatBI SQL 不再需要出现 DWD 表名。
- 空 ADS 且源事件非空的隔离库必须报告「未加工」，不可认定 0 业务。
- 旧库只在隔离候选副本上迁移/验证；活动库不被修改。
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from aiyykf.data.generator import GeneratorConfig, generate

CASH_VIEW_COLS = (
    "business_date",
    "region_code",
    "channel",
    "branch_code",
    "store_code",
    "sku_code",
    "metric_id",
    "metric_value",
    "event_count",
    "caliber_version",
)

INVENTORY_VIEW_COLS = (
    "business_date",
    "region_code",
    "sku_id",
    "location_id",
    "metric_id",
    "metric_value",
    "event_count",
    "caliber_version",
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
    from aiyykf.data.dm_views import (
        DM_CASH_VIEWS,
        DM_INVENTORY_VIEWS,
        DM_RECORD_VIEWS,
    )

    assert DM_CASH_VIEWS == ("dm_payment_daily", "dm_refund_daily")
    assert DM_INVENTORY_VIEWS == ("dm_inventory_metric", "dm_inventory_snapshot_events")
    assert DM_RECORD_VIEWS == ("dm_cash_records",)


# --- 视图存在 + 与 ADS 实存行一致 ------------------------------------------


def test_payment_refund_dm_match_ads(retail_db: Path) -> None:
    with sqlite3.connect(retail_db) as db:
        names = _view_names(db)
        assert {"dm_payment_daily", "dm_refund_daily"} <= names
        assert (
            db.execute(
                "SELECT SUM(metric_value) FROM dm_payment_daily WHERE metric_id='M01'"
            ).fetchone()[0]
            == db.execute(
                "SELECT SUM(metric_value) FROM ads_cash_metric WHERE metric_id='M01'"
            ).fetchone()[0]
        )
        assert (
            db.execute(
                "SELECT SUM(metric_value) FROM dm_refund_daily WHERE metric_id='M02'"
            ).fetchone()[0]
            == db.execute(
                "SELECT SUM(metric_value) FROM ads_cash_metric WHERE metric_id='M02'"
            ).fetchone()[0]
        )


def test_cash_views_split_metrics_and_never_invent_m03(retail_db: Path) -> None:
    with sqlite3.connect(retail_db) as db:
        pay = {r[0] for r in db.execute("SELECT DISTINCT metric_id FROM dm_payment_daily")}
        ref = {r[0] for r in db.execute("SELECT DISTINCT metric_id FROM dm_refund_daily")}
    assert pay == {"M01", "M04"}
    assert ref == {"M02"}
    # M03=支付−退款 由程序派生，DM 不伪造第三份事实。
    assert "M03" not in pay | ref


def test_payment_refund_rows_match_ads_row_keys(retail_db: Path) -> None:
    """同行键（指标×业务日期×维度编码）逐行对齐 ADS：
    metric_value / event_count / caliber_version 不得漂移。"""
    cols = ", ".join(CASH_VIEW_COLS)
    with sqlite3.connect(retail_db) as db:
        for view, metric_ids in (
            ("dm_payment_daily", ("M01", "M04")),
            ("dm_refund_daily", ("M02",)),
        ):
            view_rows = db.execute(f"SELECT {cols} FROM {view}").fetchall()
            placeholders = ", ".join("?" for _ in metric_ids)
            ads_rows = db.execute(
                f"SELECT {cols} FROM ads_cash_metric WHERE metric_id IN ({placeholders})",
                metric_ids,
            ).fetchall()
            assert view_rows, f"{view} 为空"
            assert sorted(view_rows) == sorted(ads_rows), view


def test_cash_dm_view_columns(retail_db: Path) -> None:
    with sqlite3.connect(retail_db) as db:
        for view in ("dm_payment_daily", "dm_refund_daily"):
            assert set(CASH_VIEW_COLS) <= _columns(db, view), view


def test_inventory_dm_view_matches_ads_and_columns(retail_db: Path) -> None:
    cols = ", ".join(INVENTORY_VIEW_COLS)
    with sqlite3.connect(retail_db) as db:
        assert "dm_inventory_metric" in _view_names(db)
        assert set(INVENTORY_VIEW_COLS) <= _columns(db, "dm_inventory_metric")
        view_rows = db.execute(f"SELECT {cols} FROM dm_inventory_metric").fetchall()
        ads_rows = db.execute(f"SELECT {cols} FROM ads_inventory_metric").fetchall()
        assert view_rows, "dm_inventory_metric 为空"
        assert sorted(view_rows) == sorted(ads_rows)


# --- 单据/快照只读投影：DWD 列足够则安全投影 ---------------------------------


def test_record_and_snapshot_views_project_dwd_safely(retail_db: Path) -> None:
    """DWD 现有列足够（事件 id + 归属日期 + 授权范围维度列）→ 安全投影成立；
    库存快照与现金单据必须能按同一口径下钻，而不是被声明为不可下钻。"""
    with sqlite3.connect(retail_db) as db:
        assert {"dm_cash_records", "dm_inventory_snapshot_events"} <= _view_names(db)

        cash_cols = _columns(db, "dm_cash_records")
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
            db.execute("SELECT COUNT(*) FROM dm_cash_records").fetchone()[0]
            == db.execute("SELECT COUNT(*) FROM dwd_cash_fact").fetchone()[0]
        )

        inv_cols = _columns(db, "dm_inventory_snapshot_events")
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
            db.execute("SELECT COUNT(*) FROM dm_inventory_snapshot_events").fetchone()[0]
            == db.execute("SELECT COUNT(*) FROM dwd_inventory_fact").fetchone()[0]
        )


# --- validate_dm_views：缺失 / 空视图 / 不匹配 / 未加工 ----------------------


def test_validate_reports_clean_on_generated_candidate(retail_db: Path) -> None:
    from aiyykf.data.dm_views import validate_dm_views

    with sqlite3.connect(retail_db) as db:
        assert validate_dm_views(db) == []


def test_empty_ads_with_source_events_reports_unprocessed(retail_db: Path, tmp_path: Path) -> None:
    """空 ADS + 非空源事件 = 未加工，绝不认定为 0 业务。"""
    from aiyykf.data.dm_views import validate_dm_views

    isolated = tmp_path / "unprocessed.sqlite"
    shutil.copy(retail_db, isolated)
    with sqlite3.connect(isolated) as db:
        db.execute("DELETE FROM ads_cash_metric")
        db.execute("DELETE FROM ads_inventory_metric")
        db.commit()
        reasons = validate_dm_views(db)
    joined = " ".join(reasons)
    assert reasons, "空 ADS 不可通过校验"
    assert "未加工" in joined
    assert "不可认定为 0 业务" in joined


def test_tampered_dm_view_reports_mismatch_or_empty(retail_db: Path, tmp_path: Path) -> None:
    from aiyykf.data.dm_views import validate_dm_views

    isolated = tmp_path / "tampered.sqlite"
    shutil.copy(retail_db, isolated)
    with sqlite3.connect(isolated) as db:
        db.execute("DROP VIEW dm_refund_daily")
        db.execute("CREATE VIEW dm_refund_daily AS SELECT * FROM ads_cash_metric WHERE 1=0")
        db.commit()
        reasons = validate_dm_views(db)
    assert any(("不匹配" in r) or ("空视图" in r) for r in reasons), reasons


# --- 旧库：隔离候选迁移/验证，活动库不被修改 --------------------------------


def _strip_to_legacy_shape(db_path: Path) -> None:
    """把生成库裁成 T03 旧形态：只留原始事件表，无 DM/ADS/DWD/ODS/DIM。"""
    with sqlite3.connect(db_path) as db:
        for view in (
            "dm_payment_daily",
            "dm_refund_daily",
            "dm_inventory_metric",
            "dm_inventory_snapshot_events",
            "dm_cash_records",
        ):
            db.execute(f"DROP VIEW IF EXISTS {view}")
        for table in (
            "ods_cash_events",
            "ods_inventory_events",
            "dwd_cash_fact",
            "dwd_inventory_fact",
            "dws_cash_daily_dim",
            "dws_inventory_daily_dim",
            "ads_cash_metric",
            "ads_inventory_metric",
            "ods_dim_region",
            "ods_dim_branch",
            "ods_dim_store",
            "ods_dim_sku",
            "dim_region",
            "dim_branch",
            "dim_store",
            "dim_sku",
        ):
            db.execute(f"DROP TABLE IF EXISTS {table}")
        db.commit()


def test_legacy_db_migrated_only_in_isolated_candidate(tmp_path: Path) -> None:
    from aiyykf.data.dm_views import create_dm_views, validate_dm_views

    # 活动旧库：T03 形态（仅原始事件），保持只读参照。
    seed = generate(
        GeneratorConfig(template_version="toy-v1", seed=1, schema_version="v1"),
        tmp_path / "seed",
    )
    legacy = tmp_path / "active-legacy.sqlite"
    shutil.copy(seed.database_path, legacy)
    _strip_to_legacy_shape(legacy)

    with sqlite3.connect(legacy) as db:
        assert not (_view_names(db) & {"dm_payment_daily", "dm_refund_daily"})
        missing = validate_dm_views(db)
    assert any("缺失视图" in r for r in missing), missing

    # 受控迁移：只复制到隔离候选文件后创建视图并验证。
    candidate = tmp_path / "candidate.sqlite"
    shutil.copy(legacy, candidate)
    with sqlite3.connect(candidate) as db:
        create_dm_views(db)
        reasons = validate_dm_views(db)
        assert {"dm_payment_daily", "dm_refund_daily"} <= _view_names(db)
    # 旧库缺 ADS/DWD 源表 → 明确限制（不可安全投影），不得静默通过或假装 0 业务。
    assert reasons, "旧库不可静默通过校验"
    assert any("缺失源表" in r for r in reasons), reasons

    # 活动库未被修改：仍然没有任何 DM 视图。
    with sqlite3.connect(legacy) as db:
        assert not (_view_names(db) & {"dm_payment_daily", "dm_refund_daily"})
