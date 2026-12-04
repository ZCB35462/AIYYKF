"""T33: 可解释性答案卡 —— 口径是结构化投影，不是模型写的自由文本。

改造前，答案卡最后一段「统计口径」是**模型自己写的**。
这是真实的可信度缺口：模型不会质疑你递给它的数字，它只会很自信地描述。

这一版的做法很机械：口径的表述来自指标目录的投影，带版本号。
模型可以补充解读，但不能自己描述口径。

本文件的验收锚点：
- 答案卡同时显示「指标名 + 版本号 + 口径原文 + 纳入/排除清单」
- 业务角色账号看不到 compiled_sql（投影纪律不破）
- 旧构造路径不炸（所有新字段带默认值）
- 版本恒为当前版（计划 25 R3 单版化：任意期间查 M02 -> v2.0.0）；
  版本链退为口径卡的变更历史
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.citation import (
    build_caliber_citations,
    caliber_summary_line,
)
from aiyykf.core.assets import catalog_path
from aiyykf.core.contracts import AnalysisResult, CaliberCitation


@pytest.fixture
def catalog():
    return load_catalog(catalog_path())


# --- 口径引用投影 ----------------------------------------------------------


def test_the_citation_carries_the_metric_and_its_version(catalog) -> None:
    """答案卡必须说「哪一版口径」。"""
    citations = build_caliber_citations(
        catalog, ["M02"], period={"start": "2026-02-01", "end": "2026-03-01"}
    )
    assert len(citations) == 1
    c = citations[0]
    assert c.metric_id == "M02"
    assert c.name == "成功退款金额"
    assert c.semver == "2.0.0"
    assert c.valid_from == "2026-02-01"
    assert c.valid_to is None


def test_the_citation_carries_the_caliber_text(catalog) -> None:
    """口径原文 + 纳入/排除清单必须齐 —— 这是答案卡的核心内容。"""
    citations = build_caliber_citations(
        catalog, ["M02"], period={"start": "2026-02-01", "end": "2026-03-01"}
    )
    c = citations[0]
    assert c.definition
    assert c.includes
    assert c.excludes
    assert c.unit
    assert c.grain_note


def test_the_citation_carries_the_change_reason_and_approver(catalog) -> None:
    """口径为什么变、谁拍板 —— 这是治理叙事的落点。"""
    citations = build_caliber_citations(
        catalog, ["M02"], period={"start": "2026-02-01", "end": "2026-03-01"}
    )
    c = citations[0]
    assert c.change_reason
    assert c.approved_by


def test_the_version_is_always_current(catalog) -> None:
    """任意期间查 M02 都标 v2.0.0（当前版）—— 单版出数，全期间可比。"""
    january = build_caliber_citations(
        catalog, ["M02"], period={"start": "2026-01-01", "end": "2026-02-01"}
    )
    february = build_caliber_citations(
        catalog, ["M02"], period={"start": "2026-02-01", "end": "2026-03-01"}
    )
    assert january[0].semver == "2.0.0"
    assert february[0].semver == "2.0.0"


def test_a_metric_without_a_version_still_gets_a_citation(catalog) -> None:
    """旧指标没有版本链也要有口径卡 —— 不能因为没有版本就空手而归。"""
    citations = build_caliber_citations(
        catalog, ["M01"], period={"start": "2026-01-01", "end": "2026-02-01"}
    )
    assert len(citations) == 1
    assert citations[0].metric_id == "M01"
    assert citations[0].definition


def test_an_unknown_metric_is_skipped_not_crashed(catalog) -> None:
    citations = build_caliber_citations(
        catalog, ["M99"], period={"start": "2026-01-01", "end": "2026-02-01"}
    )
    assert citations == []


def test_the_summary_line_lists_metric_and_version(catalog) -> None:
    citations = build_caliber_citations(
        catalog,
        ["M01", "M02"],
        period={"start": "2026-02-01", "end": "2026-03-01"},
    )
    line = caliber_summary_line(citations)
    assert "M01" not in line
    assert "v1.0.0" in line
    assert "v2.0.0" in line


# --- 契约 -----------------------------------------------------------------


def test_the_analysis_result_has_the_new_fields_with_defaults() -> None:
    """旧构造路径不能炸 —— 新字段全部带默认值。"""
    result = AnalysisResult(
        result_id="res-1",
        run_id="run-1",
        query_hash="h",
        dataset_id="d",
        catalog_version="v1",
        metric_definitions={"M01": "支付成功金额"},
        rows=[],
        totals={"M01": 0},
        period_or_as_of={"start": "2026-01-01", "end": "2026-02-01"},
        scope_summary="全国",
        data_cutoff="2026-01-01T00:00:00+00:00",
        status="completed",
    )
    assert result.metric_versions == {}
    assert result.caliber == []


def test_the_caliber_citation_accepts_a_minimal_construction() -> None:
    c = CaliberCitation(metric_id="M01")
    assert c.metric_id == "M01"
    assert c.semver == ""
    assert c.includes == []


def test_the_business_projection_includes_the_caliber() -> None:
    """口径卡是业务字段 —— 业务角色也要能看见「这个数是怎么算的」。"""
    from aiyykf.core.identity import Identity
    from aiyykf.core.contracts import project_business_result

    identity = Identity(
        user_id="ops_east",
        capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset({"CN-ALL"}),
    )
    result = AnalysisResult(
        result_id="res-1",
        run_id="run-1",
        query_hash="h",
        dataset_id="d",
        catalog_version="v1",
        metric_definitions={"M01": "支付成功金额"},
        rows=[],
        totals={"M01": 0},
        period_or_as_of={"start": "2026-01-01", "end": "2026-02-01"},
        scope_summary="全国",
        data_cutoff="2026-01-01T00:00:00+00:00",
        status="completed",
        metric_versions={"M01": "1.0.0"},
        caliber=[CaliberCitation(metric_id="M01", semver="1.0.0", definition="x")],
        compiled_sql="SELECT 1",
    )
    projected = project_business_result(result, identity)
    assert projected["metric_versions"] == {"M01": "1.0.0"}
    assert projected["caliber"][0]["semver"] == "1.0.0"
    # 业务投影纪律不破：SQL 仍然不给业务角色。
    assert "compiled_sql" not in projected


def test_the_technical_role_still_sees_the_sql() -> None:
    from aiyykf.core.contracts import project_business_result
    from aiyykf.core.identity import Identity

    identity = Identity(
        user_id="permission_admin",
        capabilities=frozenset({"run_analysis", "view_technical_meta"}),
        data_scopes=frozenset({"CN-ALL"}),
    )
    result = AnalysisResult(
        result_id="res-1",
        run_id="run-1",
        query_hash="h",
        dataset_id="d",
        catalog_version="v1",
        metric_definitions={"M01": "支付成功金额"},
        rows=[],
        totals={"M01": 0},
        period_or_as_of={"start": "2026-01-01", "end": "2026-02-01"},
        scope_summary="全国",
        data_cutoff="2026-01-01T00:00:00+00:00",
        status="completed",
        compiled_sql="SELECT 1",
    )
    projected = project_business_result(result, identity)
    assert projected["compiled_sql"] == "SELECT 1"


# --- API 集成 --------------------------------------------------------------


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


def test_the_query_response_carries_the_caliber_card(tmp_path: Path) -> None:
    """/query 的答案卡带结构化口径引用。"""
    client, csrf = _client(tmp_path)
    r = client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": csrf},
        json={
            "metric_ids": ["M01", "M02"],
            "period": {"start": "2026-02-01", "end": "2026-03-01"},
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["caliber"], "答案卡必须带口径引用"
    by_id = {c["metric_id"]: c for c in body["caliber"]}
    assert set(by_id) == {"M01", "M02"}
    for c in body["caliber"]:
        assert c["name"]
        assert c["semver"]
        assert c["definition"]
        assert c["includes"]
        assert c["excludes"]
        assert c["source_version"]
    # 2 月查 M02 -> v2.0.0
    assert by_id["M02"]["semver"] == "2.0.0"
    assert by_id["M02"]["change_reason"]
    assert by_id["M02"]["approved_by"]


def test_the_query_response_metric_versions_match_the_caliber(tmp_path: Path) -> None:
    """两个字段必须一致 —— 不能一个说 v2.0.0 另一个说 v1.0.0。"""
    client, csrf = _client(tmp_path)
    r = client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": csrf},
        json={
            "metric_ids": ["M02"],
            "period": {"start": "2026-02-01", "end": "2026-03-01"},
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    caliber_versions = {c["metric_id"]: c["semver"] for c in body["caliber"]}
    assert body["metric_versions"] == caliber_versions


def test_the_answer_card_is_projectable_for_a_business_role(tmp_path: Path) -> None:
    """业务角色拿到的答案卡也有口径 —— 但没有 SQL。

    注意投影纪律的**边界**：`/query` 是技术核对入口，2026-10-24 的产品裁定
    明确它要展示真实执行 SQL（只读、过守卫）。真正对业务角色做投影的是
    `project_business_result` —— 口径是业务字段所以留，SQL 是技术字段所以去。
    """
    from aiyykf.core.contracts import AnalysisResult, CaliberCitation, project_business_result
    from aiyykf.core.identity import Identity

    result = AnalysisResult(
        result_id="res-1",
        run_id="run-1",
        query_hash="h",
        dataset_id="d",
        catalog_version="v1",
        metric_definitions={"M01": "支付成功金额"},
        rows=[],
        totals={"M01": 0},
        period_or_as_of={"start": "2026-01-01", "end": "2026-02-01"},
        scope_summary="全国",
        data_cutoff="2026-01-01T00:00:00+00:00",
        status="completed",
        metric_versions={"M01": "1.0.0"},
        caliber=[CaliberCitation(metric_id="M01", semver="1.0.0", definition="x")],
        compiled_sql="SELECT 1",
    )
    business = Identity(
        user_id="ops_east",
        capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset({"CN-ALL"}),
    )
    projected = project_business_result(result, business)
    # 口径是业务字段，业务角色看得见
    assert projected["caliber"][0]["semver"] == "1.0.0"
    assert projected["metric_versions"] == {"M01": "1.0.0"}
    # SQL 是技术字段，业务角色看不见
    assert "compiled_sql" not in projected

    technical = Identity(
        user_id="permission_admin",
        capabilities=frozenset({"run_analysis", "view_technical_meta"}),
        data_scopes=frozenset({"CN-ALL"}),
    )
    tech_projected = project_business_result(result, technical)
    assert tech_projected["compiled_sql"] == "SELECT 1"
    # 技术角色也能看见口径 —— 口径对谁都是业务字段
    assert tech_projected["caliber"][0]["semver"] == "1.0.0"

def test_the_compact_result_carries_the_caliber_for_the_model(tmp_path: Path) -> None:
    """模型拿到的是结构化口径，不是自己编的口径。"""
    from aiyykf.analysis.tools import _compact_result
    from aiyykf.core.contracts import AnalysisResult, CaliberCitation

    result = AnalysisResult(
        result_id="res-1",
        run_id="run-1",
        query_hash="h",
        dataset_id="d",
        catalog_version="v1",
        metric_definitions={"M01": "支付成功金额"},
        rows=[],
        totals={"M01": 0},
        period_or_as_of={"start": "2026-01-01", "end": "2026-02-01"},
        scope_summary="全国",
        data_cutoff="2026-01-01T00:00:00+00:00",
        status="completed",
        metric_versions={"M01": "1.0.0"},
        caliber=[
            CaliberCitation(
                metric_id="M01",
                name="支付成功金额",
                semver="1.0.0",
                definition="支付事件成功金额合计",
            )
        ],
    )
    compact = _compact_result(result, cached=False)
    assert compact["metric_versions"] == {"M01": "1.0.0"}
    assert compact["caliber"][0]["semver"] == "1.0.0"
    assert compact["caliber"][0]["definition"]
