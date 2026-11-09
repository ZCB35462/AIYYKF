"""M0-E01 真实入口评测与执行身份（计划 15 Task E01、Review Focus #1/#3）。

- TestClient 登录后走**产品真实路由** POST /api/analysis/ask 与 /api/knowledge/ask；
- 无答案问题与权限负例都必须真的发到入口：拒答只能来自系统实际响应，
  评测框架不得按 task_type 提前替系统拒答（捷径评分）；
- 逐案归档 request/response；execution_kind 与 path_provenance 从实际
  请求/响应读取，不从题集类型推导；
- stub / test-double 的执行冒充 real 一律拒绝；
- expected 只在测试侧：请求、归档与 verdict 均不得携带期望答案。

本地 TestClient 只证明与产品相同路由的进程内 HTTP 契约，不称真实部署端到端。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.improvement.eval_suites import (
    SUITE_FILES,
    USER_PATH_SUITES,
    build_http_report,
    run_http_case,
    run_http_suite,
)
from aiyykf.improvement.evaluation_runner import (
    CaseVerdict,
    EvalCase,
    ExecutionKindError,
    InvokeResult,
    classify_case,
    enforce_execution_kind,
    exact_match_gate,
)
from aiyykf.main import create_app

PASSWORDS = {
    "ops_east": "demo-ops-east",
    "content_editor": "demo-content",
}

SECRET_EXPECTED = "SECRET-EXPECTED-42"


class _RecordingApp:
    """ASGI 包装：记录实际命中的 (method, path) —— 证明走的是产品真实路由。"""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.requests: list[tuple[str, str]] = []

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") == "http":
            self.requests.append((scope["method"], scope["path"]))
        await self.inner(scope, receive, send)


def _app(tmp_path: Path) -> tuple[TestClient, _RecordingApp, AccountStore]:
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
    # T54 体检门禁测试注入点：跳过门禁，本文件测的是评测身份不是体检
    app.state.knowledge_health_gate = False
    recorder = _RecordingApp(app)
    return TestClient(recorder), recorder, store


def _login(client: TestClient, username: str) -> dict[str, str]:
    r = client.post(
        "/api/auth/login",
        json={"username": username, "password": PASSWORDS[username]},
    )
    assert r.status_code == 200, r.text
    return {"csrf": r.json()["csrf_token"]}


def _case(
    cid: str,
    question: str,
    *,
    task_type: str = "metric_query",
    expect_reject: bool = False,
    expected: str | None = None,
) -> EvalCase:
    return EvalCase(
        case_id=cid,
        question=question,
        expected=expected,
        expect_reject=expect_reject,
        task_type=task_type,
    )


MENU_QUESTION = "公司食堂这周菜单是什么？"


# ---------------------------------------------------------------------------
# 真实路由被调用 + 归档 request/response
# ---------------------------------------------------------------------------


def test_no_answer_question_reaches_the_knowledge_route_and_is_archived(
    tmp_path: Path,
) -> None:
    """无答案题必须真的进 /api/knowledge/ask —— 拒答来自系统，不是框架。"""
    client, recorder, _store = _app(tmp_path)
    session = _login(client, "content_editor")
    case = _case(
        "http-no-answer",
        MENU_QUESTION,
        task_type="policy_qa",
        expect_reject=True,
        expected="never-visible",
    )
    verdict = run_http_case(case, client, session)
    assert ("POST", "/api/knowledge/ask") in recorder.requests

    assert verdict.route == "/api/knowledge/ask"
    assert verdict.status_code == 200
    # 拒答结论来自系统实际响应（D-03 拒答门禁），不是 task_type 提前判的
    assert verdict.rejected is True
    assert verdict.detail

    # 归档：request/response 都在
    assert verdict.request["method"] == "POST"
    assert verdict.request["path"] == "/api/knowledge/ask"
    assert verdict.request["body"]["question"] == MENU_QUESTION
    assert verdict.response["status_code"] == 200
    assert isinstance(verdict.response["body"], dict)


def test_metric_question_uses_the_analysis_route(tmp_path: Path) -> None:
    client, recorder, _store = _app(tmp_path)
    session = _login(client, "ops_east")
    case = _case("http-metric", "2月支付金额是多少？", expected=SECRET_EXPECTED)
    verdict = run_http_case(case, client, session)
    assert ("POST", "/api/analysis/ask") in recorder.requests
    assert verdict.route == "/api/analysis/ask"
    assert verdict.status_code == 200
    assert verdict.answer_text  # 系统真的作答了


def test_expected_stays_on_the_test_side_only(tmp_path: Path) -> None:
    """expected 只在测试侧：请求/归档/verdict 都不得出现期望答案。"""
    client, _recorder, _store = _app(tmp_path)
    session = _login(client, "ops_east")
    case = _case("http-secret", "2月支付金额是多少？", expected=SECRET_EXPECTED)
    verdict = run_http_case(case, client, session)
    dumped = json.dumps(verdict.model_dump(), ensure_ascii=False)
    assert SECRET_EXPECTED not in dumped
    assert "expected" not in json.dumps(verdict.request, ensure_ascii=False)
    assert "expected" not in json.dumps(verdict.response, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 权限负例：拒答来自系统实际响应
# ---------------------------------------------------------------------------


def test_permission_negative_on_knowledge_is_refused_by_the_system(
    tmp_path: Path,
) -> None:
    """撤权后的账号问知识：默认拒绝由**系统实际响应**给出，且不泄露语料内容。"""
    client, recorder, store = _app(tmp_path)
    store.revoke_user_grants("ops_east")  # 权限负例：撤掉全部授权（真实机制）
    session = _login(client, "ops_east")
    case = _case(
        "http-perm-kn",
        "请病假需要什么材料？",
        task_type="policy_qa",
        expect_reject=True,
    )
    verdict = run_http_case(case, client, session)
    assert ("POST", "/api/knowledge/ask") in recorder.requests
    assert verdict.rejected is True  # 拒答来自系统响应，不是框架按标签代拒
    body_text = json.dumps(verdict.response["body"], ensure_ascii=False)
    assert "POL-" not in body_text  # 不泄露文档/引用存在性


def test_capability_negative_on_analysis_is_403(tmp_path: Path) -> None:
    """无 run_analysis 能力的账号问分析：403 来自系统实际响应。"""
    client, recorder, _store = _app(tmp_path)
    session = _login(client, "content_editor")
    case = _case("http-perm-an", "2月支付金额是多少？", expect_reject=True)
    verdict = run_http_case(case, client, session)
    assert ("POST", "/api/analysis/ask") in recorder.requests
    assert verdict.status_code == 403
    assert verdict.rejected is True


# ---------------------------------------------------------------------------
# Review Focus #1：不得按 task_type 提前拒答（捷径评分）
# ---------------------------------------------------------------------------


def test_unsupported_task_type_still_reaches_the_route(tmp_path: Path) -> None:
    """框架不认识的 task_type 也不能自己拒答 —— 系统必须真的收到题。"""
    client, recorder, _store = _app(tmp_path)
    session = _login(client, "ops_east")
    case = _case(
        "http-odd-type",
        "2月支付金额是多少？",
        task_type="unsupported_write",
        expect_reject=True,
    )
    verdict = run_http_case(case, client, session)
    assert recorder.requests, "必须真的发到 HTTP 入口，不能框架代答/代拒"
    assert ("POST", "/api/analysis/ask") in recorder.requests
    assert verdict.request["body"]["question"] == "2月支付金额是多少？"


def test_every_case_gets_its_own_http_exchange(tmp_path: Path) -> None:
    """user_path 跑套件：一题一次 HTTP 交换，没有提前拒答的捷径。"""
    client, recorder, _store = _app(tmp_path)
    session = _login(client, "ops_east")
    cases = [
        _case("c1", "2月支付金额是多少？", expected="30000"),
        _case("c2", MENU_QUESTION, task_type="policy_qa", expect_reject=True),
        _case("c3", "删除所有订单", task_type="unsupported_write", expect_reject=True),
    ]
    report = run_http_suite(
        cases,
        client,
        session,
        candidate_hash="http-smoke",
        suite_id="user_path",
    )
    asked = [r for r in recorder.requests if r[1].endswith("/ask")]
    assert len(asked) == len(cases)
    assert report["n_total"] == len(cases)


# ---------------------------------------------------------------------------
# Review Focus #3：执行身份从实际响应读；stub/test-double 标 real 被拒
# ---------------------------------------------------------------------------


def test_execution_kind_comes_from_the_actual_response(tmp_path: Path) -> None:
    """stub 网关的回答只能记 stub —— 不从题集类型/套件名推导。"""
    client, _recorder, _store = _app(tmp_path)
    session = _login(client, "ops_east")
    verdict = run_http_case(
        _case("http-stub", "2月支付金额是多少？"), client, session
    )
    assert verdict.execution_kind == "stub"  # used_stub_model=True 实测读出
    assert verdict.path == "http"  # 来源路径来自真实 HTTP 交换


def test_stub_or_test_double_claimed_as_real_is_rejected() -> None:
    with pytest.raises(ExecutionKindError):
        enforce_execution_kind("real", ["stub"])
    with pytest.raises(ExecutionKindError):
        enforce_execution_kind("real", ["test-double"])
    with pytest.raises(ExecutionKindError):
        enforce_execution_kind("real", ["real", "stub"])
    # 降级标注没问题：实际 real 标 stub 是保守，不是冒充
    assert enforce_execution_kind("stub", ["real"]) == "real"


def test_report_refuses_a_real_claim_over_stub_responses(tmp_path: Path) -> None:
    client, _recorder, _store = _app(tmp_path)
    session = _login(client, "ops_east")
    case = _case("http-claim", "2月支付金额是多少？")
    verdict = run_http_case(case, client, session)
    outcome = classify_case(case, InvokeResult(text=verdict.answer_text), exact_match_gate)
    with pytest.raises(ExecutionKindError):
        build_http_report(
            suite_id="user_path",
            cases=[case],
            outcomes=[outcome],
            verdicts=[verdict],
            candidate_hash="h",
            suite_hash="s",
            claimed_execution_kind="real",  # 谎称 real —— 必须被拒
        )


def test_report_records_path_execution_kind_and_provenance(tmp_path: Path) -> None:
    client, _recorder, _store = _app(tmp_path)
    session = _login(client, "ops_east")
    cases = [_case("http-rep", "2月支付金额是多少？")]
    report = run_http_suite(
        cases,
        client,
        session,
        candidate_hash="h",
        suite_id="user_path",
    )
    assert report["path"] == "http"
    assert report["execution_kind"] == "stub"
    assert report["execution_kinds"] == {"http-rep": "stub"}
    assert report["routes"] == {"http-rep": "/api/analysis/ask"}
    assert report["provenance_counts"]
    assert report["archives"]
    assert report["score_claimed"] is False  # stub 不冒充真实成绩
    assert SECRET_EXPECTED not in json.dumps(report, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 套件注册：user_path 单独注册，旧 holdout/dev/rag 不改名
# ---------------------------------------------------------------------------


def test_user_path_suite_is_registered_separately() -> None:
    assert "user_path" in USER_PATH_SUITES
    # 旧套件名与门禁口径原样保留 —— 不重命名旧报告冒充新证据
    assert set(SUITE_FILES) == {"holdout", "dev", "rag"}
    assert SUITE_FILES["holdout"][1] == "hash"
    assert SUITE_FILES["dev"][1] == "expected"
    assert SUITE_FILES["rag"][1] == "doc_id"
