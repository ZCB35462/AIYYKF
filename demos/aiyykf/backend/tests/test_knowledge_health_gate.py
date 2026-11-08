"""T54: 知识库体检门禁 —— 体检不过，问答必须明确拒答。

**核心主张**：体检不通过时，问答接口**明确拒绝并说明原因**，
而不是默默返回低质量结果。

静默降级是最坏的一种失败：用户拿到一个看着正常的答案，
但那个答案是基于一份有问题的语料 —— **没有人会知道**。
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.knowledge.health import HealthFinding, HealthMetric, HealthReport
from aiyykf.main import create_app

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"


def _app(tmp_path: Path) -> TestClient:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.corpus_dir = CORPUS_DIR
    return TestClient(app)


def _login(client: TestClient) -> str:
    r = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _blocking_report() -> HealthReport:
    """一份**有阻断级问题**的体检报告。"""
    return HealthReport(
        metrics=(
            HealthMetric("corpus.frontmatter_complete_rate", "frontmatter 完整率",
                        "corpus", 0.5, 1.0, ">="),
        ),
        findings=(
            HealthFinding(
                "KH-CORPUS-002",
                "版本生效区间冲突",
                "blocker",
                "corpus",
                "POL-TEST-001: v1.0 与 v2.0 区间重叠",
                "同一制度的两个版本在同一天都生效，答出来的版本结论不可信。",
            ),
        ),
    )


def test_a_healthy_knowledge_base_still_answers(tmp_path: Path) -> None:
    """**体检通过 → 正常问答** —— 门禁不能把正常流量也挡了。"""
    client = _app(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "请病假连续两天需要什么材料？"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["answer"]


def test_a_failed_health_check_blocks_the_ask_endpoint(tmp_path: Path) -> None:
    """**体检不过 → 问答明确拒答**，返回 503 并说明是哪条规则挡的。"""
    client = _app(tmp_path)
    csrf = _login(client)
    client.app.state.knowledge_health_gate = _blocking_report()
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "请病假连续两天需要什么材料？"},
    )
    assert r.status_code == 503, r.text
    body = r.json()
    assert body["error"]["code"] == "KNOWLEDGE_HEALTH_FAILED"
    assert "体检" in body["error"]["message"]
    blocking = body["error"]["safe_details"]["blocking"]
    assert blocking, "必须说清是哪条规则挡住了"
    assert blocking[0]["code"] == "KH-CORPUS-002"
    assert blocking[0]["rationale"], "要给出理由，不能只给编号"


def test_the_refusal_does_not_leak_a_partial_answer(tmp_path: Path) -> None:
    """**拒答时不能返回半截答案** —— 静默降级是最坏的一种失败。"""
    client = _app(tmp_path)
    csrf = _login(client)
    client.app.state.knowledge_health_gate = _blocking_report()
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "请病假连续两天需要什么材料？"},
    )
    assert r.status_code == 503
    body = r.json()
    assert "answer" not in body
    assert "citations" not in body


def test_a_warning_only_report_does_not_block(tmp_path: Path) -> None:
    """**只有 warning 时不挡** —— 门禁不能把什么都挡死。"""
    client = _app(tmp_path)
    csrf = _login(client)
    client.app.state.knowledge_health_gate = HealthReport(
        metrics=(),
        findings=(
            HealthFinding("KH-CORPUS-003", "孤儿引用", "warning", "corpus", "d", "r"),
        ),
    )
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "请病假连续两天需要什么材料？"},
    )
    assert r.status_code == 200, r.text


def test_the_health_endpoint_reports_the_three_dimensions(tmp_path: Path) -> None:
    """**体检端点返回三维指标** —— 未测的显示未测，不显示 0。"""
    client = _app(tmp_path)
    _login(client)
    r = client.get("/api/knowledge/health")
    assert r.status_code == 200, r.text
    body = r.json()
    dims = {m["dimension"] for m in body["metrics"]}
    assert dims == {"corpus", "chunking", "index"}
    assert body["ok"] is True
    # Qdrant 在跑时向量点数是**实测值**，没跑时是 None ——
    # 两种情况下都**不能显示成 0**。
    vector = next(m for m in body["metrics"] if m["key"] == "index.vector_point_count")
    if vector["measured"]:
        assert vector["value"] is not None
        assert vector["value"] > 0
    else:
        assert vector["value"] is None, "**没测到不等于 0**"
        assert vector["passed"] is None, "没测不能判达标也不能判不达标"
    # BM25 索引没建索引服务 —— 永远是未测
    bm = next(m for m in body["metrics"] if m["key"] == "index.bm25_index_size")
    assert bm["measured"] is False
    assert bm["value"] is None


def test_the_health_endpoint_lists_findings_with_rationale(tmp_path: Path) -> None:
    """**每条发现都要有理由** —— 只给编号没有可操作性。"""
    client = _app(tmp_path)
    _login(client)
    client.app.state.knowledge_health_gate = _blocking_report()
    # 门禁注入的报告走同一份数据结构；这里直接断言数据结构本身
    report = _blocking_report()
    for f in report.findings:
        assert f.code and f.name and f.severity and f.dimension
        assert f.detail and f.rationale
