"""QR-LAYER-012：分层表「有表但没数」必须被挡住 —— 不能静默返回空。

这个文件记录的是一次真实故障的收口。

事故经过（实测复现，非推测）：

1. API 服务从 2026-11-07 18:03 一直在跑，而 T40（四层数仓）的提交
   eb4d8fc 是 2026-11-08 06:28 —— 服务跑的是 **T40 之前的代码**。
2. 但 `_schema_sql()` 是**运行时读磁盘**的，所以新服务虽然不跑加工链，
   建的表却是新的四层 schema —— 于是 ods_/dwd_/dws_/ads_ 八张表全在、全空。
3. 编译器判断「要不要查 ADS」的依据是**有没有列**，不是**有没有行**
   （compiler.py 的 `_has_table`）。列在，于是查 ADS；ADS 空，于是每次查询
   返回空结果。
4. 空结果在报表上长得像「这个期间没有业务」—— 没有任何报错。
   Playwright 的运营旅程就卡在这里：等不到「来自提问」标记。

两道防线：

- **门禁**（data/validators.py::QR-LAYER-012）：贴源有数据而分层表为空 ->
  blocker -> 数据集不能激活。
- **运行时留痕**（analysis/executor.py::_probe_layer_population）：万一绕过了
  门禁，查询结果必须自己承认「我是空表，不是没业务」。

注意：**「表存在」不等于「表里有数」** —— 这是和 T53 那条教训同源的：
一个看起来是「有这个东西」的字段，被当成了「这个东西能用」。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.executor import query_metrics
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.data.validators import validate_dataset, validate_dataset_detailed

LAYER_TABLES = (
    "ods_cash_events",
    "ods_inventory_events",
    "dwd_cash_fact",
    "dwd_inventory_fact",
    "dws_cash_daily_dim",
    "dws_inventory_daily_dim",
    "ads_cash_metric",
    "ads_inventory_metric",
)


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    """一个正常的、分层齐全的零售数据集。"""
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    return manifest.database_path


def _wipe_layers(db_path: Path) -> None:
    """把八张分层表全部清空 —— 模拟「schema 已升级但加工链没跑」。"""
    conn = sqlite3.connect(db_path)
    try:
        for table in LAYER_TABLES:
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
    finally:
        conn.close()


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-layer",
        budget=Budget(),
    )


def _spec() -> dict:
    return {
        "metric_ids": ["M01"],
        "period": {"start": "2026-01-01", "end": "2026-03-01"},
        "group_by": [],
        "filters": [],
        "order_by": [],
        "limit": 20,
    }


# --- 门禁：空分层表必须挡住激活 ------------------------------------------


def test_a_fully_layered_dataset_passes_the_gate(retail_db: Path) -> None:
    """正常数据集不该被这条规则误伤 —— 规则太严会让人绕过规则。"""
    report = validate_dataset(retail_db)
    assert report.ok is True, report.issues
    assert "QR-LAYER-012" not in report.blocking_codes()


def test_the_gate_blocks_a_dataset_whose_layers_are_empty(retail_db: Path) -> None:
    """核心验收点：八张分层表全空 -> QR-LAYER-012 阻断。

    这正是事故现场的形态：贴源 233 行现金事件还在，分层八张表全空。
    """
    _wipe_layers(retail_db)

    report = validate_dataset(retail_db)

    assert report.ok is False
    assert "QR-LAYER-012" in report.blocking_codes()
    # 理由必须能指向「为什么空表是致命的」，不能只是一句「没数据」
    finding = next(f for f in report.findings if f.code == "QR-LAYER-012")
    assert finding.severity == "blocker"
    assert finding.rationale
    assert "233" in finding.detail


def test_the_finding_names_the_empty_table_and_the_source(retail_db: Path) -> None:
    """报告要说清「哪张表空了」和「贴源有多少行」—— 可定位才有可操作性。"""
    _wipe_layers(retail_db)

    report = validate_dataset_detailed(retail_db)
    details = [f.detail for f in report.findings if f.code == "QR-LAYER-012"]

    assert details
    joined = " | ".join(details)
    assert "ads_cash_metric" in joined
    assert "cash_events" in joined


def test_the_rule_is_registered_with_a_rationale() -> None:
    """规则要有编号、级别、理由 —— 否则没法审计，也没法追责。"""
    from aiyykf.data.quality import load_quality_rules

    lib = load_quality_rules()
    rule = lib.rule("QR-LAYER-012")
    assert rule is not None
    assert rule.severity == "blocker"
    assert rule.blocks_activation
    assert rule.expression
    assert rule.rationale


def test_a_dataset_with_no_events_at_all_is_not_flagged(tmp_path: Path) -> None:
    """「本来就没业务」不是「没加工」—— 全空的库不该被这条规则挡住。

    判据必须分清这两件事，否则规则会把「没数据」也当成故障。
    """
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    conn = sqlite3.connect(manifest.database_path)
    try:
        conn.execute("DELETE FROM cash_events")
        conn.execute("DELETE FROM inventory_events")
        for table in LAYER_TABLES:
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
    finally:
        conn.close()

    report = validate_dataset(manifest.database_path)
    assert "QR-LAYER-012" not in report.blocking_codes()


# --- 运行时留痕：绕开门禁也要说清楚 ---------------------------------------


def test_the_query_result_admits_it_read_an_empty_layer_table(retail_db: Path) -> None:
    """绕开门禁直接查询时，结果必须自曝「我读的是空表」。

    这条比门禁更重要：门禁只挡「激活」，查询路径还有别的入口。
    没有这条，用户看到的就只是一个干干净净的 0。
    """
    _wipe_layers(retail_db)

    result = query_metrics(
        _spec(),
        _ctx(),
        database_path=retail_db,
        dataset_id="retail-demo-v1",
    )

    assert result.totals.get("M01") == 0
    assert result.status == "no_data"

    joined = " | ".join(result.limitations)
    assert "未加工" in joined
    assert "0 结果不等于业务为 0" in joined
    # D0 Task 5：业务面限制文本不报物理表名
    assert "ads_cash_metric" not in joined


def test_a_healthy_query_has_no_empty_layer_limitation(retail_db: Path) -> None:
    """正常查询不该背这条限制 —— 限制只在真出问题时出现。"""
    result = query_metrics(
        _spec(),
        _ctx(),
        database_path=retail_db,
        dataset_id="retail-demo-v1",
    )

    assert result.status == "completed"
    assert result.totals.get("M01") not in (0, None)
    joined = " | ".join(result.limitations)
    assert "没有数据" not in joined
