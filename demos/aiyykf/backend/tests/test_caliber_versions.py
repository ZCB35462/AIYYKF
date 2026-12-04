"""T32: 指标口径版本链 —— 口径是业务决策，不是技术决策。

改造前，口径卡（T41）说的是"现在这个口径是什么"。
口径变了怎么办？没人管，也没人说得清。

本文件的验收锚点：

- as-of 命中正确版本
- 区间重叠报 CALIBER_OVERLAP（全量返回冲突，不静默取舍）
- 旧 YAML 兼容（自动包装为单版本 1.0.0）
- change_log 缺 approved_by 加载即拒
- 跨版本对比返回 DriftWarning 而非两个裸数字
- 越界拒绝（早于 valid_from -> CALIBER_NOT_YET_EFFECTIVE）
- cache_key 绑定 metric_versions（单指标口径变更后缓存必须失效）
- 计划 25 R3：版本链住目录（versions = 变更历史 + current_semver），
  caliber_* 口径表已删、版本不落行；出数版本恒为 current_semver
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from aiyykf.analysis.caliber import (
    CaliberError,
    CaliberNotYetEffective,
    CaliberOverlap,
    MetricVersion,
    parse_version,
    resolve_version,
)
from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.comparison import Comparability, complete_comparison
from aiyykf.analysis.drift import check_drift
from aiyykf.core.assets import catalog_path


@pytest.fixture
def catalog():
    return load_catalog(catalog_path())


def _version(semver="1.0.0", start="2026-01-01", end=None, **kw):
    raw = {"semver": semver, "valid_from": start, "valid_to": end}
    raw.update(kw)
    return parse_version(raw)


# --- 版本解析 -------------------------------------------------------------


def test_a_version_parses_its_caliber_and_change_log() -> None:
    """**T34: 非首版的 major 变更必须带 migration_note。**

    这条断言原来只测「字段能解析出来」，没测「该有的字段有没有」。
    T34 把 change_log 的必填字段补齐后，
    「破坏性变更必须交代历史期怎么办」也进了校验。
    """
    v = _version(
        semver="2.0.0",
        start="2026-04-01",
        end=None,
        caliber={
            "definition": "退款按退款发生期归属",
            "includes": ["a"],
            "excludes": ["b"],
            "grain_note": "transaction",
        },
        change_log=[
            {
                "type": "major",
                "reason": "退款归属口径调整",
                "author": "数据团队",
                "approved_by": "业务负责人",
                "date": "2026-04-01",
                "migration_note": "切换后需按新口径重算历史期",
            }
        ],
    )
    assert v.semver == "2.0.0"
    assert v.valid_from == date(2026, 4, 1)
    assert v.valid_to is None
    assert v.definition == "退款按退款发生期归属"
    assert v.includes == ("a",)
    assert v.excludes == ("b",)
    assert v.change_log[0].approved_by == "业务负责人"
    assert v.change_log[0].migration_note


def test_a_change_log_without_an_approver_is_rejected() -> None:
    """口径变更是业务决策 —— 没有审批人就不算一次口径变更。"""
    with pytest.raises(CaliberError) as exc:
        _version(change_log=[{"type": "major", "reason": "改口径", "author": "数据团队"}])
    assert "approved_by" in str(exc.value)


def test_a_change_log_without_a_reason_is_rejected() -> None:
    with pytest.raises(CaliberError) as exc:
        _version(change_log=[{"type": "major", "approved_by": "业务负责人"}])
    assert "reason" in str(exc.value)


def test_a_version_without_a_semver_is_rejected() -> None:
    with pytest.raises(CaliberError):
        parse_version({"valid_from": "2026-01-01"})


def test_an_invalid_date_is_rejected() -> None:
    with pytest.raises(CaliberError):
        _version(start="not-a-date")


def test_valid_from_after_valid_to_is_rejected() -> None:
    with pytest.raises(CaliberError):
        _version(start="2026-05-01", end="2026-01-01")


# --- 区间解析 -------------------------------------------------------------


def test_resolving_a_date_picks_the_version_in_effect() -> None:
    v1 = _version("1.0.0", "2026-01-01", "2026-03-31")
    v2 = _version("2.0.0", "2026-04-01", None)
    versions = (v1, v2)
    assert resolve_version(versions, date(2026, 2, 1)).semver == "1.0.0"
    assert resolve_version(versions, date(2026, 3, 31)).semver == "1.0.0"
    assert resolve_version(versions, date(2026, 4, 1)).semver == "2.0.0"
    assert resolve_version(versions, date(2026, 12, 31)).semver == "2.0.0"


def test_overlapping_ranges_raise_and_report_every_conflict() -> None:
    """区间重叠 -> CALIBER_OVERLAP，且冲突全量返回（不静默取舍）。"""
    v1 = _version("1.0.0", "2026-01-01", "2026-06-30")
    v2 = _version("2.0.0", "2026-04-01", None)
    with pytest.raises(CaliberOverlap) as exc:
        resolve_version((v1, v2), date(2026, 5, 1), "M03")
    assert exc.value.code == "CALIBER_OVERLAP"
    assert len(exc.value.conflicts) == 2
    assert any("1.0.0" in c for c in exc.value.conflicts)
    assert any("2.0.0" in c for c in exc.value.conflicts)


def test_a_date_before_every_version_is_rejected() -> None:
    """越界拒绝 —— 不能静默用最新版。"""
    v1 = _version("1.0.0", "2026-01-01", None)
    with pytest.raises(CaliberNotYetEffective) as exc:
        resolve_version((v1,), date(2025, 6, 1), "M03")
    assert exc.value.code == "CALIBER_NOT_YET_EFFECTIVE"


# --- 目录加载 -------------------------------------------------------------


def test_the_shipped_catalog_has_a_version_chain(catalog) -> None:
    """M03 有一条真实的口径变更 —— 这是漂移演示的数据基础。"""
    m03 = catalog.get("M03")
    assert len(m03.versions) == 2
    assert m03.versions[0].semver == "1.0.0"
    assert m03.versions[1].semver == "2.0.0"
    assert m03.versions[0].status == "superseded"
    assert m03.versions[1].status == "active"


def test_the_version_change_carries_a_reason_and_an_approver(catalog) -> None:
    change = catalog.get("M03").versions[1].change_log[-1]
    assert change.reason
    assert change.approved_by
    assert change.type == "major"
    assert change.migration_note


def test_the_catalog_resolves_the_right_version_by_date(catalog) -> None:
    assert catalog.version_at("M03", date(2026, 1, 15)).semver == "1.0.0"
    assert catalog.version_at("M03", date(2026, 2, 15)).semver == "2.0.0"


def test_legacy_metrics_are_wrapped_into_a_single_version(catalog) -> None:
    """旧 YAML（无 versions 段）自动包装为单版本 1.0.0。"""
    m01 = catalog.get("M01")
    assert len(m01.versions) == 1
    assert m01.versions[0].semver == "1.0.0"
    assert m01.versions[0].valid_to is None


def test_a_legacy_catalog_without_versions_still_loads(tmp_path: Path) -> None:
    """向后兼容：完全没有 versions 段的 YAML 也能加载。"""
    import yaml

    legacy = {
        "version": "v0",
        "metrics": {
            "M01": {
                "name": "支付成功金额",
                "grain": "transaction",
                "time_axis": "payment",
                "unit": "cent",
                "formula": "x",
                "dimensions": [],
                "aliases": [],
            },
        },
    }
    p = tmp_path / "legacy.yaml"
    p.write_text(yaml.safe_dump(legacy, allow_unicode=True), encoding="utf-8")
    cat = load_catalog(p)
    assert len(cat.get("M01").versions) == 1
    assert cat.get("M01").versions[0].semver == "1.0.0"


def test_a_catalog_with_overlapping_versions_is_rejected(tmp_path: Path) -> None:
    """装载期就拒 —— 静默取一个赢家正是这套机制要防的事。"""
    import yaml

    bad = {
        "version": "v1",
        "metrics": {
            "M01": {
                "name": "x",
                "grain": "transaction",
                "time_axis": "payment",
                "unit": "cent",
                "formula": "x",
                "dimensions": [],
                "versions": [
                    {"semver": "1.0.0", "valid_from": "2026-01-01", "valid_to": "2026-06-30"},
                    {"semver": "2.0.0", "valid_from": "2026-04-01", "valid_to": None},
                ],
            },
        },
    }
    p = tmp_path / "overlap.yaml"
    p.write_text(yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")
    with pytest.raises(CaliberError) as exc:
        load_catalog(p)
    assert "重叠" in str(exc.value)
# --- 漂移检测 -------------------------------------------------------------


def test_two_periods_on_the_same_version_have_no_drift(catalog) -> None:
    """同一版口径的两期对比 -> 无漂移。"""
    v = catalog.version_at("M03", date(2026, 2, 10))
    p = (date(2026, 2, 1), date(2026, 3, 1))
    warning = check_drift("M03", [p, p], [(v, *p)], metric_name="期间净收款")
    assert warning is None


def test_crossing_the_change_point_produces_a_drift_warning(catalog) -> None:
    """跨版本对比必须给警告，不能给两个裸数字。"""
    v1 = catalog.version_at("M03", date(2026, 1, 10))
    v2 = catalog.version_at("M03", date(2026, 2, 10))
    p1 = (date(2026, 1, 1), date(2026, 2, 1))
    p2 = (date(2026, 2, 1), date(2026, 3, 1))
    warning = check_drift("M03", [p1, p2], [(v1, *p1), (v2, *p2)], metric_name="期间净收款")
    assert warning is not None
    assert warning.blocks_comparison is True
    assert warning.metric_id == "M03"
    assert warning.change_reason
    assert warning.approved_by
    assert warning.migration_note


def test_the_drift_warning_lists_both_versions(catalog) -> None:
    v1 = catalog.version_at("M03", date(2026, 1, 10))
    v2 = catalog.version_at("M03", date(2026, 2, 10))
    p1 = (date(2026, 1, 1), date(2026, 2, 1))
    p2 = (date(2026, 2, 1), date(2026, 3, 1))
    warning = check_drift("M03", [p1, p2], [(v1, *p1), (v2, *p2)])
    assert warning is not None
    semvers = {v["semver"] for v in warning.versions}
    assert semvers == {"1.0.0", "2.0.0"}
    for entry in warning.versions:
        assert entry["period_start"]
        assert entry["period_end"]


def test_the_drift_warning_offers_three_ways_out(catalog) -> None:
    """三选一：按新口径重算 / 按旧口径重算 / 分别标注。"""
    v1 = catalog.version_at("M03", date(2026, 1, 10))
    v2 = catalog.version_at("M03", date(2026, 2, 10))
    p1 = (date(2026, 1, 1), date(2026, 2, 1))
    p2 = (date(2026, 2, 1), date(2026, 3, 1))
    warning = check_drift("M03", [p1, p2], [(v1, *p1), (v2, *p2)])
    assert warning is not None
    keys = {o.key for o in warning.options}
    assert keys == {"recompute_new", "recompute_old", "annotate"}
    recommended = [o for o in warning.options if o.recommended]
    assert len(recommended) == 1
    assert recommended[0].key == "recompute_new"


def test_the_drift_warning_serializes_for_the_answer_card(catalog) -> None:
    v1 = catalog.version_at("M03", date(2026, 1, 10))
    v2 = catalog.version_at("M03", date(2026, 2, 10))
    p1 = (date(2026, 1, 1), date(2026, 2, 1))
    p2 = (date(2026, 2, 1), date(2026, 3, 1))
    warning = check_drift("M03", [p1, p2], [(v1, *p1), (v2, *p2)], metric_name="期间净收款")
    assert warning is not None
    body = warning.summary()
    assert body["blocks_comparison"] is True
    assert body["change_reason"]
    assert len(body["options"]) == 3


# --- Comparability 第 6 门 ------------------------------------------------


def test_the_comparability_has_six_gates() -> None:
    assert len(complete_comparison().gates) == 6
    assert "same_metric_version" in complete_comparison().gates


def test_a_cross_version_comparison_is_not_ready() -> None:
    """跨版本对比默认 not_applicable。"""
    c = Comparability(
        same_scope=True,
        same_metric=True,
        same_snapshot=True,
        complete_periods=True,
        quality_ok=True,
        same_metric_version=False,
    )
    assert c.ready is False


def test_a_same_version_comparison_is_still_ready() -> None:
    assert complete_comparison().ready is True


# --- 缓存键绑定 -----------------------------------------------------------


def test_the_cache_key_changes_when_the_metric_version_changes() -> None:
    """单指标口径变更不改全局 catalog_version —— 缓存键必须绑 metric_versions。

    这是一个真实的脏数据缺口，不是理论问题。
    """
    from aiyykf.analysis.state import cache_key

    base = {
        "spec": {"metric_ids": ["M03"], "period": {"start": "2026-01-01", "end": "2026-02-01"}},
        "scope": ["CN-ALL"],
        "catalog_version": "v1",
        "dataset_id": "retail-demo-v1",
    }
    k1 = cache_key(**base, metric_versions=["M03@1.0.0"])
    k2 = cache_key(**base, metric_versions=["M03@2.0.0"])
    assert k1 != k2


def test_the_cache_key_is_stable_for_the_same_versions() -> None:
    from aiyykf.analysis.state import cache_key

    base = {
        "spec": {"metric_ids": ["M03"]},
        "scope": ["CN-ALL"],
        "catalog_version": "v1",
        "dataset_id": "retail-demo-v1",
    }
    assert cache_key(**base, metric_versions=["M03@2.0.0"]) == cache_key(
        **base, metric_versions=["M03@2.0.0"]
    )


def test_the_cache_key_ignores_the_order_of_versions() -> None:
    from aiyykf.analysis.state import cache_key

    base = {
        "spec": {"metric_ids": ["M01", "M03"]},
        "scope": ["CN-ALL"],
        "catalog_version": "v1",
        "dataset_id": "retail-demo-v1",
    }
    assert cache_key(**base, metric_versions=["M01@1.0.0", "M03@2.0.0"]) == cache_key(
        **base, metric_versions=["M03@2.0.0", "M01@1.0.0"]
    )


def test_the_cache_key_still_works_without_versions() -> None:
    """向后兼容：不传 metric_versions 也能算键。"""
    from aiyykf.analysis.state import cache_key

    k = cache_key(
        spec={"metric_ids": ["M01"]},
        scope=["CN-ALL"],
        catalog_version="v1",
        dataset_id="retail-demo-v1",
    )
    assert isinstance(k, str) and k

# --- API -----------------------------------------------------------------


def _client(tmp_path: Path):
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.data.fixtures import build_fixture
    from aiyykf.main import create_app

    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes='CN-ALL' WHERE user_id='ops_east'")
    conn.commit()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    client = TestClient(app)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert login.status_code == 200, login.text
    return client, login.json()["csrf_token"]


def test_the_versions_endpoint_lists_every_metric_version(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    r = client.get("/api/analysis/semantic/versions")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["metric_count"] == 21
    assert body["versioned_metrics"] >= 1
    by_id = {m["metric_id"]: m for m in body["metrics"]}
    assert by_id["M03"]["version_count"] == 2
    versions = by_id["M03"]["versions"]
    assert versions[0]["semver"] == "1.0.0"
    assert versions[0]["status"] == "superseded"
    assert versions[1]["semver"] == "2.0.0"
    assert versions[1]["status"] == "active"
    for v in versions:
        assert v["valid_from"]
        assert v["definition"]
        for change in v["change_log"]:
            assert change["reason"]
            assert change["approved_by"]


def test_the_drift_check_reports_no_drift_within_one_version(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = client.post(
        "/api/analysis/caliber/drift-check",
        headers={"X-CSRF-Token": csrf},
        json={
            "metric_id": "M03",
            "periods": [
                {"start": "2026-02-01", "end": "2026-03-01"},
                {"start": "2026-02-01", "end": "2026-03-01"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["drift"] is False
    assert body["comparable"] is True


def test_the_drift_check_blocks_a_cross_version_comparison(tmp_path: Path) -> None:
    """跨版本对比必须返回警告，而不是两个裸数字。"""
    client, csrf = _client(tmp_path)
    r = client.post(
        "/api/analysis/caliber/drift-check",
        headers={"X-CSRF-Token": csrf},
        json={
            "metric_id": "M03",
            "periods": [
                {"start": "2026-01-01", "end": "2026-02-01"},
                {"start": "2026-02-01", "end": "2026-03-01"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["drift"] is True
    assert body["comparable"] is False
    warning = body["warning"]
    assert warning["metric_id"] == "M03"
    assert warning["blocks_comparison"] is True
    assert warning["change_reason"]
    assert warning["approved_by"]
    assert warning["migration_note"]
    assert len(warning["options"]) == 3
    assert {o["key"] for o in warning["options"]} == {
        "recompute_new",
        "recompute_old",
        "annotate",
    }


def test_the_drift_check_rejects_an_unknown_metric(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = client.post(
        "/api/analysis/caliber/drift-check",
        headers={"X-CSRF-Token": csrf},
        json={"metric_id": "M99", "periods": [{"start": "2026-01-01", "end": "2026-02-01"}]},
    )
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "UNSUPPORTED_METRIC"


def test_the_drift_check_requires_periods(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = client.post(
        "/api/analysis/caliber/drift-check",
        headers={"X-CSRF-Token": csrf},
        json={"metric_id": "M03"},
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_REQUEST"


def test_the_drift_check_requires_auth(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.main import create_app

    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    client = TestClient(app)
    r = client.post(
        "/api/analysis/caliber/drift-check",
        json={"metric_id": "M03", "periods": [{"start": "2026-01-01", "end": "2026-02-01"}]},
    )
    assert r.status_code in (401, 403)


# --- 计划 25 R3：版本链住目录（versions = 变更历史 + current_semver）-----
#
# caliber_change_points / caliber_settings 表已删（data/caliber.py 模块已删）：
# 口径版本不再落行、不再随查询按归属日期解析历史版本。变更历史就是
# 目录里的 versions 链，出数版本恒为 current_semver（valid_from 最大的 semver）。


def test_the_catalog_versions_are_the_change_history(catalog) -> None:
    """目录 versions 即变更历史 —— 变更点、理由、审批人都在链上。"""
    m02 = catalog.get("M02")
    chain = {v.semver: v for v in m02.versions}
    # 变更点落在 valid_from/valid_to 边界上（不再是库里的一行）
    assert chain["1.0.0"].valid_from == date(1970, 1, 1)
    assert chain["1.0.0"].valid_to == date(2026, 1, 31)
    assert chain["2.0.0"].valid_from == date(2026, 2, 1)
    assert chain["2.0.0"].valid_to is None
    # 历史版本是 superseded、当前版 active —— 链本身就是变更记录
    assert chain["1.0.0"].status == "superseded"
    assert chain["2.0.0"].status == "active"
    assert m02.current_semver == "2.0.0"


def test_the_version_chain_does_not_land_in_the_database(catalog) -> None:
    """版本链不落行：caliber_* 三张口径表已从 schema 删除。"""
    from aiyykf.data.dm_views import table_schema_sql

    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(table_schema_sql())
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    finally:
        conn.close()
    assert "caliber_change_points" not in tables
    assert "caliber_excludes" not in tables
    assert "caliber_settings" not in tables
    # 出数版本恒为 current_semver（不再按归属日期查行）
    assert catalog.get("M02").current_semver == "2.0.0"


def test_a_metric_without_a_version_chain_falls_back_to_1_0_0() -> None:
    """没有版本链的指标：current_semver 兜底 1.0.0，不猜、不空。"""
    from aiyykf.analysis.catalog import MetricDef

    bare = MetricDef(
        metric_id="MX", name="x", grain="transaction", time_axis="payment",
        unit="cent", formula="x", dimensions=(),
    )
    assert bare.versions == ()
    assert bare.current_semver == "1.0.0"


def test_version_strings_stay_bound_parameters_not_sql() -> None:
    """口径版本串只随参数绑定（:cv）传递 —— 引号/分号只是普通数据，不可能注入。"""
    from aiyykf.analysis.query_plan import ControlledPlan, ViewQuery, compile_plan

    weird = "1.0.0'; DROP TABLE dm_cash; --"
    plan = ControlledPlan(
        model_hash="h",
        view_queries=(
            ViewQuery(
                view="dm_cash",
                metric_id="M01",
                source_column="amount_cent",
                dimensions=(("date", "business_date"),),
                filters=(),
                period=("2026-02-01", "2026-03-01"),
                agg_sql="COALESCE(SUM(amount_cent), 0)",
                caliber_version=weird,
                excludes_where="",
            ),
        ),
        align_dimensions=("date",),
        derived_steps=(),
        permissions=("CN-ALL",),
        period={"start": "2026-02-01", "end": "2026-03-01"},
        version_fingerprint="f",
    )
    (compiled,) = compile_plan(plan)
    assert ":cv AS caliber_version" in compiled.sql
    assert compiled.params["cv"] == weird
    assert weird not in compiled.sql


def test_the_two_era_history_lives_in_the_catalog_versions(catalog) -> None:
    """两时代版本并存的证据在目录 versions 链上，不在数据行上。

    行级 DM 视图不再携带 caliber_version 列 —— 版本只随结果标注。
    """
    from aiyykf.data.dm_views import _VIEW_COLUMNS

    m02 = catalog.get("M02")
    assert [v.semver for v in m02.versions] == ["1.0.0", "2.0.0"]
    assert m02.current_semver == "2.0.0"
    for view, columns in _VIEW_COLUMNS.items():
        assert "caliber_version" not in columns, view


def test_the_version_boundary_in_the_catalog_has_no_overlap(catalog) -> None:
    """旧版覆盖变更点之前、新版覆盖变更点之后 —— 边界相接，无交叉、无空洞。"""
    m02 = catalog.get("M02")
    v1, v2 = m02.versions
    assert v1.valid_to == date(2026, 1, 31)
    assert v2.valid_from == date(2026, 2, 1)
    assert v1.valid_to < v2.valid_from
    assert v1.contains(date(2026, 1, 31)) and not v1.contains(date(2026, 2, 1))
    assert v2.contains(date(2026, 2, 1))


def test_the_mcp_exposes_the_caliber_version_chain(tmp_path: Path) -> None:
    """MCP 能回答"这个数是哪一版口径算的、变了为什么、谁拍板"。"""
    import json as _json

    from test_analysis_api import _client

    client, _db = _client(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}

    r = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "list_caliber_versions", "arguments": {"metric_id": "M02"}},
        },
    )
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert not result.get("isError")
    payload = _json.loads(result["content"][0]["text"])
    assert payload["metric_id"] == "M02"
    assert len(payload["versions"]) == 2
    semvers = {v["semver"] for v in payload["versions"]}
    assert semvers == {"1.0.0", "2.0.0"}
    for version in payload["versions"]:
        assert version["valid_from"]
        assert version["definition"]
        for change in version["change_log"]:
            assert change["reason"]
            assert change["approved_by"]
