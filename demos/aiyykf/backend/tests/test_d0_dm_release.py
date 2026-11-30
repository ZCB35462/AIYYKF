"""D0 Task 5：数据产品发布门禁 —— 「视图存在」不等于「视图还是发布时那一版」。

验收锚点（对应 18-D0 计划 Task 5）：

- 面向 AI 应用的数据产品只能声明已发布 DM 视图（dm_*，且真实存在于 sqlite_master）；
- 只服务 BI/内部消费者时允许沿用 serving_table，向后兼容不被这次收紧误伤；
- 面向 AI 应用却没有 serving_views、或把物理表写进 serving_views，加载即拒；
- 现场视图定义被改写（drop 后重建、去掉 WHERE 过滤）必须失败关闭 DM_VIEW_DRIFT，
  不能拿一份「名字没变、口径变了」的数据出数；
- 视图缺失仍然 DM_UNAVAILABLE，绝不回退物理表；
- 普通业务账号的业务投影里不出现物理表名 / 内部 SQL；
- 没有真实来源的水位就是 unknown，不许假造成「已验」。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.compiler import CompileError
from aiyykf.analysis.executor import ExecutionError, query_metrics
from aiyykf.analysis.query_spec import QuerySpec
from aiyykf.core.contracts import RequestContext, project_business_result
from aiyykf.core.data_products import (
    CHATBI_DM_VIEWS,
    ContractViolation,
    load_data_products,
    serves_ai_application,
)
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.dm_views import verify_published_views
from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.data.quality import load_quality_rules

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}


@pytest.fixture
def catalog():
    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    return load_catalog(path)


@pytest.fixture
def registry(catalog):
    rules = load_quality_rules()
    return load_data_products(
        known_metrics=set(catalog.metrics),
        known_rules=set(rules.rules),
        strict=True,
    )


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-d0-release",
        budget=Budget(),
    )


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    return manifest.database_path


def _write_card(tmp_path: Path, body: str) -> Path:
    target = tmp_path / "cards.yaml"
    target.write_text(
        "version: v1\nupdated_at: \"2026-11-09\"\ndata_products:\n" + body,
        encoding="utf-8",
    )
    return target


def _views_in(db: Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }


# ---------------------------------------------------------------------------
# 1. 真实目录：AI 消费的产品只指向已发布 DM 视图
# ---------------------------------------------------------------------------


def test_chatbi_products_reference_dm_views_only(registry, retail_db: Path) -> None:
    """卡上写的视图必须同时满足三件事：带 dm_ 前缀、在发布清单里、库里真有。"""
    live_views = _views_in(retail_db)
    chatbi_products = [
        p for p in registry.products.values() if serves_ai_application(p.consumers)
    ]
    assert chatbi_products, "目录里应当至少有一张面向 AI 应用的产品卡"

    for product in chatbi_products:
        assert product.serving_views, f"{product.id} 没有声明 DM 服务视图"
        for view in product.serving_views:
            assert view.startswith("dm_"), f"{product.id} 声明了非 DM 视图: {view}"
            assert view in CHATBI_DM_VIEWS, f"{product.id} 声明了未发布视图: {view}"
            assert view in live_views, f"{product.id} 的视图在库里不存在: {view}"


def test_every_chatbi_metric_is_covered_by_a_dm_view(registry) -> None:
    """卡上每个「真有视图服务」的指标，必须落在服务它的那张视图里。

    只断言 serving_views 非空不够 —— 一张 metrics:[M02] 却挂 dm_payment_daily
    的卡也能通过那种检查，而它算出来的数字是错的。这里按指标→视图映射逐条核对。
    """
    from aiyykf.data.dm_views import view_for_metric

    checked = 0
    for product in registry.products.values():
        if not serves_ai_application(product.consumers):
            continue
        assert product.serving_views, product.id
        assert product.serving_table, "BI 侧兼容字段不应被删"
        for metric_id in product.metrics:
            needed = view_for_metric(metric_id)
            if not needed:
                continue
            checked += 1
            assert needed in product.serving_views, (
                f"{product.id} 的 {metric_id} 需要 {needed}，"
                f"但卡上只写了 {product.serving_views}"
            )
    assert checked, "至少应该核到一个指标↔视图绑定"


# ---------------------------------------------------------------------------
# 2. 加载期门禁：AI 卡缺视图 / 指向物理表 → 直接拒绝
# ---------------------------------------------------------------------------


def test_ai_product_without_serving_views_is_rejected(tmp_path: Path) -> None:
    path = _write_card(
        tmp_path,
        "  - id: dp-broken\n"
        "    name: 缺视图的卡\n"
        "    serving_table: ads_cash_metric\n"
        "    metrics: [M01]\n"
        "    consumers: [ai-application:aiyykf-agent]\n",
    )
    with pytest.raises(ContractViolation):
        load_data_products(path=path, strict=True)


def test_ai_product_pointing_at_physical_table_is_rejected(tmp_path: Path) -> None:
    path = _write_card(
        tmp_path,
        "  - id: dp-backdoor\n"
        "    name: 绕过 DM 的卡\n"
        "    serving_table: ads_cash_metric\n"
        "    serving_views: [ads_cash_metric]\n"
        "    metrics: [M01]\n"
        "    consumers: [ai-application:aiyykf-agent]\n",
    )
    with pytest.raises(ContractViolation):
        load_data_products(path=path, strict=True)


def test_bi_only_product_may_keep_legacy_serving_table(tmp_path: Path) -> None:
    """只服务 BI 的卡不受这次收紧影响 —— 否则就是把兼容性一起改坏。"""
    path = _write_card(
        tmp_path,
        "  - id: dp-bi-only\n"
        "    name: 仅 BI 消费\n"
        "    serving_table: ads_cash_metric\n"
        "    metrics: [M01]\n"
        "    consumers: [bi-dashboard:经营大屏]\n",
    )
    registry = load_data_products(path=path, strict=True)
    assert registry.products["dp-bi-only"].serving_views == ()


def test_ai_product_with_dm_views_loads(tmp_path: Path) -> None:
    path = _write_card(
        tmp_path,
        "  - id: dp-good\n"
        "    name: 合规的卡\n"
        "    serving_table: cash_events\n"
        "    serving_views: [dm_cash]\n"
        "    metrics: [M01]\n"
        "    consumers: [ai-application:aiyykf-agent]\n",
    )
    registry = load_data_products(path=path, strict=True)
    assert registry.products["dp-good"].serving_views == ("dm_cash",)


# ---------------------------------------------------------------------------
# 3. 运行期门禁：视图被改写 → DM_VIEW_DRIFT，不是「照常出数」
# ---------------------------------------------------------------------------


def _rewrite_cash_view(db: Path, *, drop: bool) -> None:
    with sqlite3.connect(db) as conn:
        conn.execute("DROP VIEW dm_cash")
        if drop:
            return
        # 名字一样、口径不一样：归属日期被悄悄换掉（行级视图被改写）。
        conn.execute(
            "CREATE VIEW dm_cash AS "
            "SELECT event_id, event_type, amount_cent, source_ref, "
            "substr(occurred_at, 1, 10) AS business_date, occurred_at, region_code, "
            "channel, branch_code, store_code, sku_code, "
            "substr(occurred_at, 1, 7) AS attributed_period, "
            "substr(occurred_at, 1, 7) AS attributed_date "
            "FROM cash_events"
        )


def test_view_definition_drift_is_rejected(retail_db: Path, ctx, catalog) -> None:
    _rewrite_cash_view(retail_db, drop=False)
    with sqlite3.connect(retail_db) as conn:
        problems = verify_published_views(conn)
    assert "dm_cash" in problems

    spec = QuerySpec(metric_ids=["M01"], period=FEB)
    with pytest.raises(ExecutionError) as exc:
        query_metrics(
            spec, ctx, database_path=retail_db, dataset_id="retail", catalog=catalog
        )
    assert exc.value.code == "DM_VIEW_DRIFT"


def test_missing_view_still_fails_closed(retail_db: Path, ctx, catalog) -> None:
    _rewrite_cash_view(retail_db, drop=True)
    spec = QuerySpec(metric_ids=["M01"], period=FEB)
    with pytest.raises(CompileError) as exc:
        query_metrics(
            spec, ctx, database_path=retail_db, dataset_id="retail", catalog=catalog
        )
    assert exc.value.code == "DM_UNAVAILABLE"


# ---------------------------------------------------------------------------
# 4. 业务投影不泄漏物理表名 / 内部 SQL；水位无来源即 unknown
# ---------------------------------------------------------------------------


def test_business_projection_hides_physical_tables(retail_db: Path, ctx, catalog) -> None:
    spec = QuerySpec(metric_ids=["M01"], period=FEB)
    result = query_metrics(
        spec, ctx, database_path=retail_db, dataset_id="retail", catalog=catalog
    )
    projected = json.dumps(
        project_business_result(result, ctx.identity), ensure_ascii=False
    )
    for leaked in ("ads_cash_metric", "dwd_cash_fact", "dm_cash", "dm_inventory"):
        assert leaked not in projected, f"业务投影泄漏了内部数据对象: {leaked}"


def test_ai_card_with_wrong_view_for_its_metric_is_rejected(tmp_path: Path) -> None:
    """M02（退款）挂到支付视图上，必须加载即拒 —— 名字合规不等于口径合规。"""
    path = _write_card(
        tmp_path,
        "  - id: dp-wrong-view\n"
        "    name: 视图挂错的卡\n"
        "    serving_table: ads_cash_metric\n"
        "    serving_views: [dm_payment_daily]\n"
        "    metrics: [M02]\n"
        "    consumers: [ai-application:aiyykf-agent]\n",
    )
    with pytest.raises(ContractViolation):
        load_data_products(path=path, strict=True)


def test_unprocessed_dataset_limitation_leaks_no_table_names(
    retail_db: Path, ctx, catalog
) -> None:
    """「未发布」的降级提示会原样进业务投影 —— 它只能说业务语言，不能报物理表名。

    计划 25 (c)：空视图伪造 = DROP VIEW + CREATE 同列 WHERE 1=0。
    查询路径对**用到的**视图先被 DM_VIEW_DRIFT 失败关闭（见上一组用例）；
    本例把未产出的视图留在数据集里（dm_inventory），现金查询照常出结果，
    但结果必须自己承认「DM 视图未发布」—— 且提示文本不得泄漏表名。
    """
    with sqlite3.connect(retail_db) as conn:
        conn.execute("DROP VIEW dm_inventory")
        conn.execute(
            "CREATE VIEW dm_inventory AS "
            "SELECT event_id, event_type, sku_id, location_id, qty, "
            "substr(occurred_at, 1, 10) AS business_date, occurred_at, source_ref, "
            "region_code, substr(occurred_at, 1, 7) AS attributed_period "
            "FROM inventory_events WHERE 1=0"
        )
        conn.commit()

    spec = QuerySpec(metric_ids=["M01"], period=FEB)
    result = query_metrics(
        spec, ctx, database_path=retail_db, dataset_id="unprocessed", catalog=catalog
    )
    assert any("未发布" in item or "不等于业务为 0" in item for item in result.limitations), (
        result.limitations
    )
    projected = json.dumps(
        project_business_result(result, ctx.identity), ensure_ascii=False
    )
    for leaked in ("ads_", "dwd_", "dws_", "ods_", "dm_"):
        assert leaked not in projected, f"业务投影泄漏了内部数据对象前缀: {leaked}"


def test_source_watermark_is_unknown_without_a_source(registry) -> None:
    """没有真实数据源水位时，契约必须写 unknown —— 不许假造成「已验」。"""
    assert registry.products
    for product in registry.products.values():
        assert product.contract.source_watermark == "unknown"
        assert product.summary()["serving_views"] is not None

# ---------------------------------------------------------------------------
# 5. 产品接口：业务账号看不到物理落点，技术角色才看得到
# ---------------------------------------------------------------------------


def test_business_account_cannot_read_physical_table_names(tmp_path: Path) -> None:
    """同一张产品卡，业务账号只看到 DM 视图，技术角色才看到 serving_table。

    模型不需要知道数字存在 ads_cash_metric 还是 dm_payment_daily 里；
    把物理落点暴露给业务面，等于给「绕过 DM 直接查表」留了说明书。
    """
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.data.fixtures import build_fixture
    from aiyykf.main import create_app

    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    app = create_app(
        Settings.for_test(tmp_path, dependencies_ready=True), account_store=store
    )
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    client = TestClient(app)

    business_login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert business_login.status_code == 200
    business = client.get("/api/analysis/semantic/products")
    assert business.status_code == 200
    cards = business.json()["products"]
    assert cards
    for card in cards:
        assert card["serving_table"] == "", card["id"]
        assert card["serving_views"], card["id"]

    client.cookies.clear()
    admin_login = client.post(
        "/api/auth/login",
        json={"username": "permission_admin", "password": "demo-admin"},
    )
    assert admin_login.status_code == 200
    admin = client.get("/api/analysis/semantic/products")
    assert admin.status_code == 200
    assert any(card["serving_table"] for card in admin.json()["products"])
