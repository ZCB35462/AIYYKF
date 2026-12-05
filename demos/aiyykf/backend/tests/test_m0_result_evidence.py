"""M0-C04：结果证据与真实水位语义（假新鲜是最贵的一种错）。

三个互相隔离的库场景（每个测试独立建库）：

(a) 有真实批次/水位：data_cutoff 必须来自数据集 manifest 的批次/水位证据，
    绝不能是 datetime.now —— 查询时刻是「我什么时候问的」，不是「数据到什么时候」；
(b) 只有查询时间：manifest 没有任何水位证据时，data_cutoff 只能是 None/unknown，
    查询时刻只能进 queried_at；
(c) 未加工（ADS 空）：结果必须承认「应用指标层未加工」，
    totals 不伪装成 0 —— unknown 只能是 None，出现的 0 必须被显式否认是业务零。

外加两条不变式：
* 模型摘要（agents/summary.compact_summary）只解释、不改 totals/单位/口径；
* /query 与 /ask 都投影 queried_at/data_cutoff/last_successful_batch_at
  + period + limitations + 口径 + 单位，无证据的字段留 null。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.agents.model_gateway import ModelReply
from aiyykf.agents.summary import compact_summary
from aiyykf.analysis.executor import query_metrics
from aiyykf.analysis.tools import _compact_result
from aiyykf.core.contracts import (
    AnalysisResult,
    RequestContext,
    project_business_result,
)
from aiyykf.core.identity import AccountStore, Identity
from aiyykf.core.settings import Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}

# 批次记录里的真实水位/加工时间 —— 来自数据侧，不是查询时刻
WATERMARK = "2026-02-20T18:00:00+08:00"
BATCH_AT = "2026-02-20T19:30:00+08:00"


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-m0",
        trace_id="t-m0-c04",
    )


def _toy_db(tmp_path: Path) -> Path:
    """一个「加工完成、DM 已发布」的隔离库（manifest 无水位字段）。"""
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    conn = sqlite3.connect(str(db))
    try:
        row = conn.execute(
            "SELECT value FROM dataset_manifest WHERE key='meta'"
        ).fetchone()
        meta = json.loads(row[0]) if row else {}
        meta.pop("data_cutoff", None)
        meta.pop("last_successful_batch_at", None)
        conn.execute(
            "UPDATE dataset_manifest SET value=? WHERE key='meta'",
            (json.dumps(meta, sort_keys=True),),
        )
        conn.commit()
    finally:
        conn.close()
    return db


def _stamp_manifest_evidence(
    db: Path, *, data_cutoff: str, last_successful_batch_at: str
) -> None:
    """给 manifest 补上真实批次/水位证据（模拟有批次记录的数据侧）。

    现实约束：当前生成器只写 seed/counts/layers，没有水位字段 ——
    所以「有真实批次/水位」的库只能由批次记录写进 dataset_manifest；
    没人写过水位的库，水位就必须是 unknown。
    """
    conn = sqlite3.connect(str(db))
    try:
        row = conn.execute(
            "SELECT value FROM dataset_manifest WHERE key='meta'"
        ).fetchone()
        meta = json.loads(row[0])
        meta["data_cutoff"] = data_cutoff
        meta["last_successful_batch_at"] = last_successful_batch_at
        conn.execute(
            "UPDATE dataset_manifest SET value=? WHERE key='meta'",
            (json.dumps(meta, sort_keys=True),),
        )
        conn.commit()
    finally:
        conn.close()


def _drain_ads(db: Path) -> None:
    """让所有指标查询无事实行 + 数据集留一张未产出的 DM 视图。

    计划 25 伪造状态方法（旧的 caliber_excludes 注入已废弃）：
    (a) 指标全口径排除（自定义 catalog）→ 查询时聚合无任何事实行；
    (c) 未产出视图 = DROP VIEW + CREATE 同列 WHERE 1=0（dm_inventory）——
        现金查询不读它，不会被 DM_VIEW_DRIFT 拦住，但结果必须承认
        「DM 视图未发布」。
    """
    conn = sqlite3.connect(str(db))
    try:
        conn.execute("DROP VIEW dm_inventory")
        conn.execute(
            "CREATE VIEW dm_inventory AS "
            "SELECT event_id, event_type, sku_id, location_id, qty, "
            "substr(occurred_at, 1, 10) AS business_date, occurred_at, source_ref, "
            "region_code, substr(occurred_at, 1, 7) AS attributed_period "
            "FROM inventory_events WHERE 1=0"
        )
        conn.commit()
    finally:
        conn.close()


def _catalog_without_fact_rows():
    """自定义 catalog：全部可编译指标全口径排除（全排除 → 查询无事实行）。"""
    from dataclasses import replace

    from aiyykf.analysis.catalog import load_catalog
    from aiyykf.core.assets import catalog_path

    catalog = load_catalog(catalog_path())
    metrics = dict(catalog.metrics)
    for mid in ("M01", "M02", "M04", "M08", "M09", "M12", "M20", "M21"):
        metrics[mid] = replace(
            metrics[mid], excludes_rules={"exclude_source_prefixes": ("",)}
        )
    return replace(catalog, metrics=metrics)


def _query(db: Path, metric_ids: list[str]) -> AnalysisResult:
    """端到端受控查询：validate → 编译 → DM 守卫 → 只读执行。"""
    return query_metrics(
        {"metric_ids": metric_ids, "period": FEB},
        _ctx(),
        database_path=db,
        dataset_id="m0-c04-toy",
    )


def _query_drained(db: Path, metric_ids: list[str]) -> AnalysisResult:
    """未加工场景的受控查询：指标全口径排除（查询无任何事实行）。"""
    return query_metrics(
        {"metric_ids": metric_ids, "period": FEB},
        _ctx(),
        database_path=db,
        dataset_id="m0-c04-toy",
        catalog=_catalog_without_fact_rows(),
    )


# ---------------------------------------------------------------------------
# (a) 有真实批次/水位：data_cutoff 来自 manifest，不是 now
# ---------------------------------------------------------------------------


def test_data_cutoff_comes_from_the_dataset_manifest_not_from_now(
    tmp_path: Path,
) -> None:
    db = _toy_db(tmp_path)
    _stamp_manifest_evidence(db, data_cutoff=WATERMARK, last_successful_batch_at=BATCH_AT)
    result = _query(db, ["M01"])

    # 真实水位 = manifest 里的批次证据，逐字相等
    assert result.data_cutoff == WATERMARK
    # 查询时刻单独记录，绝不冒充水位
    assert result.queried_at is not None
    assert result.queried_at != result.data_cutoff
    # 反假新鲜：data_cutoff 必须明显早于查询时刻 —— 两者不可能是同一个 now
    cutoff = datetime.fromisoformat(result.data_cutoff)
    queried = datetime.fromisoformat(result.queried_at)
    assert queried - cutoff > timedelta(hours=1)


def test_last_successful_batch_at_comes_from_the_dataset_manifest(
    tmp_path: Path,
) -> None:
    db = _toy_db(tmp_path)
    _stamp_manifest_evidence(db, data_cutoff=WATERMARK, last_successful_batch_at=BATCH_AT)
    result = _query(db, ["M01"])

    assert result.last_successful_batch_at == BATCH_AT
    assert result.last_successful_batch_at != result.queried_at


# ---------------------------------------------------------------------------
# (b) 只有查询时间：无水位证据 → null/unknown
# ---------------------------------------------------------------------------


def test_without_real_watermark_evidence_data_cutoff_stays_unknown(
    tmp_path: Path,
) -> None:
    db = _toy_db(tmp_path)  # manifest 只有 seed/counts/layers，没有任何水位
    before = datetime.now(timezone.utc)
    result = _query(db, ["M01"])
    after = datetime.now(timezone.utc)

    # 无证据必须留空 —— 用 now 回填就是假新鲜
    assert result.data_cutoff is None
    assert result.last_successful_batch_at is None
    # 查询时刻如实记录，但它不是水位
    assert result.queried_at is not None
    queried = datetime.fromisoformat(result.queried_at)
    assert before.replace(microsecond=0) <= queried <= after
    assert result.data_cutoff != result.queried_at
    # 结果自己要说清水位未知，而不是让读者把查询时间当水位
    joined = "；".join(result.limitations)
    assert "水位未知" in joined


# ---------------------------------------------------------------------------
# (c) 未发布（视图空）：承认未发布，totals 不伪装成 0
# ---------------------------------------------------------------------------


def test_unprocessed_dataset_admits_it_and_totals_never_fake_zero(
    tmp_path: Path,
) -> None:
    db = _toy_db(tmp_path)
    _drain_ads(db)
    result = _query_drained(db, ["M01", "M02", "M03", "M06"])

    assert result.status != "completed", "未发布不能给出完成态"
    joined = "；".join(result.limitations)
    assert "未发布" in joined, "结果必须承认「口径数据/视图未发布」"
    assert "不等于业务为 0" in joined
    assert "非实际零业务值" in joined

    # totals 不伪装成 0：unknown 只能是 None；出现的每个 0 都必须被
    # 显式否认是业务零 —— 否则空表就被当成了「零业务」
    denied = "0 结果不等于业务为 0" in joined and "非实际零业务值" in joined
    assert result.totals, "请求的指标必须投影"
    for mid, value in result.totals.items():
        if value is None:
            continue
        assert value == 0 and denied, (
            f"未发布时 {mid}={value!r} 把空视图伪装成了业务数字"
        )
    # 算不出来的派生指标（客单价）是 unknown，不是 0
    assert result.totals.get("M06") is None


# ---------------------------------------------------------------------------
# 模型摘要只解释，不改 totals/单位/口径
# ---------------------------------------------------------------------------


def _summary_payload(result: AnalysisResult, rows: list[dict] | None = None) -> dict:
    payload = _compact_result(
        result, cached=False, spec={"metric_ids": ["M01", "M02", "M03"], "period": FEB}
    )
    if rows is not None:
        payload["rows"] = rows
    return payload


def test_model_summary_does_not_change_totals_units_or_caliber(
    tmp_path: Path,
) -> None:
    db = _toy_db(tmp_path)
    result = _query(db, ["M01", "M02", "M03"])
    parsed = json.loads(compact_summary(_summary_payload(result)))

    assert parsed["totals"] == result.totals
    assert parsed["metric_versions"] == result.metric_versions
    original = {c.metric_id: c for c in result.caliber}
    assert parsed["caliber"], "口径引用必须随摘要保留"
    for item in parsed["caliber"]:
        src = original[item["metric_id"]]
        assert item["unit"] == src.unit
        assert item["definition"] == src.definition
        assert item["semver"] == src.semver


def test_model_summary_under_reduction_still_keeps_totals_units_caliber(
    tmp_path: Path,
) -> None:
    """超长摘要走压缩阶梯时：可以丢行数/附录，不能改数字/单位/口径。"""
    db = _toy_db(tmp_path)
    result = _query(db, ["M01", "M02", "M03"])
    big_rows = [{"sku_code": f"SKU-{i:04d}", "M01": i} for i in range(300)]
    parsed = json.loads(compact_summary(_summary_payload(result, rows=big_rows)))

    assert parsed.get("summary_truncated") is True, "压缩阶梯必须真的跑过"
    assert parsed["totals"] == result.totals
    original = {c.metric_id: c for c in result.caliber}
    for item in parsed["caliber"]:
        src = original[item["metric_id"]]
        assert item["unit"] == src.unit
        assert item["definition"] == src.definition
        assert item["semver"] == src.semver


# ---------------------------------------------------------------------------
# API 投影：/query 与 /ask 都给 period/cutoff/limitations/口径/单位
# ---------------------------------------------------------------------------


def _client(tmp_path: Path, db: Path) -> TestClient:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes='CN-ALL' WHERE user_id='ops_east'")
    conn.commit()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "m0-c04-toy"
    return TestClient(app)


def _login(client: TestClient) -> str:
    r = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert r.status_code == 200
    return r.json()["csrf_token"]


def test_query_response_projects_cutoff_period_limitations_caliber_units(
    tmp_path: Path,
) -> None:
    db = _toy_db(tmp_path)
    _stamp_manifest_evidence(db, data_cutoff=WATERMARK, last_successful_batch_at=BATCH_AT)
    client = _client(tmp_path, db)
    csrf = _login(client)
    r = client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": csrf},
        json={"metric_ids": ["M01", "M02", "M03"], "period": FEB},
    )
    assert r.status_code == 200, r.text
    ev = r.json()["result_evidence"]

    assert ev["data_cutoff"] == WATERMARK
    assert ev["last_successful_batch_at"] == BATCH_AT
    assert ev["queried_at"] is not None
    assert ev["period"] == FEB
    assert isinstance(ev["limitations"], list)
    # 口径 + 单位随数字一起投影
    caliber = {c["metric_id"]: c for c in ev["caliber"]}
    assert {"M01", "M02", "M03"} <= set(caliber)
    for mid, citation in caliber.items():
        assert citation["unit"], f"{mid} 的口径卡缺单位"
        assert ev["units"][mid] == citation["unit"]
    assert ev["units"]["M01"] == "cent"


def test_query_response_keeps_cutoff_unknown_without_manifest_evidence(
    tmp_path: Path,
) -> None:
    db = _toy_db(tmp_path)
    client = _client(tmp_path, db)
    csrf = _login(client)
    r = client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": csrf},
        json={"metric_ids": ["M01"], "period": FEB},
    )
    assert r.status_code == 200, r.text
    ev = r.json()["result_evidence"]

    assert ev["data_cutoff"] is None
    assert ev["last_successful_batch_at"] is None
    assert ev["queried_at"] is not None
    assert "水位未知" in "；".join(ev["limitations"])


def test_ask_response_projects_null_evidence_when_no_query_ran(tmp_path: Path) -> None:
    db = _toy_db(tmp_path)
    client = _client(tmp_path, db)
    csrf = _login(client)
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "你好", "use_real_model": False},
    )
    assert r.status_code == 200, r.text
    ev = r.json()["result_evidence"]

    # 没有受控查询就没有证据 —— 全部留 null，不造新鲜度
    assert ev["data_cutoff"] is None
    assert ev["last_successful_batch_at"] is None
    assert ev["queried_at"] is None
    assert ev["period"] is None


def test_ask_response_projects_manifest_cutoff_after_controlled_query(
    tmp_path: Path, monkeypatch
) -> None:
    db = _toy_db(tmp_path)
    _stamp_manifest_evidence(db, data_cutoff=WATERMARK, last_successful_batch_at=BATCH_AT)

    class ScriptedGateway:
        """第一轮发起受控查询，第二轮基于证据作答。"""

        def __init__(self, **_kwargs) -> None:
            self.request_budget = None
            self._replies = [
                ModelReply(
                    content=None,
                    tool_calls=[
                        {
                            "id": "tc-m0",
                            "type": "function",
                            "function": {
                                "name": "query_metrics",
                                "arguments": json.dumps(
                                    {"metric_ids": ["M01"], "period": FEB},
                                    ensure_ascii=False,
                                ),
                            },
                        }
                    ],
                    model="scripted",
                ),
                ModelReply(content="2 月支付金额 300.00 元。", model="scripted"),
            ]

        @property
        def is_stub(self) -> bool:
            return False

        @property
        def execution_kind(self) -> str:
            # P02：测试替身显式标 test-double，绝不冒充 real
            return "test-double"

        # P02 网关接缝迁移（Depends(get_model_gateway) + bind_turn/force_offline）：
        # 替身鸭子类型补齐新入口的两个方法；注入点改到 core.dependencies 的
        # ModelGateway（get_model_gateway 构造网关时查的就是这个全局名）。
        def bind_turn(self, **_kwargs) -> None:
            pass

        def force_offline(self) -> None:
            pass

        def respond(self, messages, tool_schemas=None, *, deadline=None) -> ModelReply:
            if self._replies:
                return self._replies.pop(0)
            return ModelReply(content="（无更多回复）", model="scripted")

    monkeypatch.setattr(
        "aiyykf.core.dependencies.ModelGateway", ScriptedGateway
    )
    client = _client(tmp_path, db)
    csrf = _login(client)
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "completed", body

    ev = body["result_evidence"]
    assert ev["data_cutoff"] == WATERMARK
    assert ev["last_successful_batch_at"] == BATCH_AT
    assert ev["queried_at"] is not None
    assert ev["period"] == FEB
    assert ev["units"]["M01"] == "cent"
    assert isinstance(ev["limitations"], list)

    # 模型摘要不改数字：工具摘要里的 totals 与受控结果一致
    summary = json.loads(body["tool_summaries"][0]["summary"])
    assert summary["totals"]["M01"] == 30000


# ---------------------------------------------------------------------------
# 契约：新增字段可选、默认 None，旧调用兼容（extra=forbid 不变）
# ---------------------------------------------------------------------------


def _identity() -> Identity:
    return Identity(
        user_id="ops_east",
        capabilities=frozenset(),
        data_scopes=frozenset({"CN-EAST"}),
    )


def _minimal_result(**overrides) -> AnalysisResult:
    fields = dict(
        result_id="res-m0",
        run_id="run-m0",
        query_hash="qh",
        dataset_id="ds",
        catalog_version="v1",
        metric_definitions={"M01": "支付成功金额"},
        rows=[],
        totals={"M01": 30000},
        period_or_as_of=dict(FEB),
        scope_summary="CN-ALL",
        status="completed",
    )
    fields.update(overrides)
    return AnalysisResult(**fields)


def test_business_projection_carries_evidence_fields_and_stays_compatible() -> None:
    # 旧调用：显式传 data_cutoff 字符串，仍然合法（extra=forbid 未破坏）
    old_style = _minimal_result(data_cutoff="2026-03-02T00:00:00+08:00")
    projected = project_business_result(old_style, _identity())
    assert projected["data_cutoff"] == "2026-03-02T00:00:00+08:00"
    assert "queried_at" in projected
    assert "last_successful_batch_at" in projected

    # 新语义：没有来源的字段默认 None（unknown），序列化为 null
    fresh = _minimal_result(
        queried_at="2026-11-09T09:00:00+00:00",
        data_cutoff=WATERMARK,
        last_successful_batch_at=BATCH_AT,
    )
    projected = project_business_result(fresh, _identity())
    assert projected["data_cutoff"] == WATERMARK
    assert projected["last_successful_batch_at"] == BATCH_AT
    assert project_business_result(_minimal_result(), _identity())["data_cutoff"] is None
