"""T01 boot contract: live proves process; ready lists dependency readiness."""

from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.settings import Settings
from aiyykf.main import create_app


def test_live_not_equal_ready(tmp_path: Path) -> None:
    app = create_app(Settings.for_test(tmp_path, dependencies_ready=False))
    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        ready = client.get("/health/ready")
        assert ready.status_code == 503
        body = ready.json()
        assert body["status"] == "not_ready"
        assert body["missing"], "ready must name missing dependencies"


def test_ready_when_dependencies_ready(tmp_path: Path) -> None:
    app = create_app(Settings.for_test(tmp_path, dependencies_ready=True))
    with TestClient(app) as client:
        ready = client.get("/health/ready")
        assert ready.status_code == 200
        body = ready.json()
        assert body["status"] == "ready"
        assert body["missing"] == []


def test_settings_budget_hard_caps() -> None:
    """The budget is finite — and it comes from the server policy file (A8).

    The exact numbers live in ``assets/catalogs/server-policy.yaml``; what
    matters here is that they are real, finite, and identical to what the
    policy declares. ``test_server_policy_enforced.py`` pins the numbers
    themselves; this test pins that Settings uses the policy at all.
    """
    from aiyykf.core.policy import load_server_policy

    policy = load_server_policy()
    s = Settings.for_test(Path("unused"), dependencies_ready=True)
    assert s.budget.max_model_requests_per_turn == policy.cap(
        "max_model_requests_per_turn"
    )
    assert s.budget.max_tool_calls_per_turn == policy.cap("max_tool_calls_per_turn")
    assert s.budget.max_sql_executions_per_turn == policy.cap(
        "max_sql_executions_per_turn"
    )
    assert s.budget.max_external_requests_per_turn == policy.cap(
        "max_external_requests_per_turn"
    )
    assert s.budget.max_turn_duration_seconds == policy.cap("max_turn_duration_seconds")
    assert s.budget.max_sql_duration_seconds == policy.cap("max_sql_duration_seconds")
    assert s.budget.max_sql_rows == policy.cap("max_sql_rows")
    assert s.budget.output_token_reserve == policy.cap("output_token_reserve")
    assert s.budget.max_evidence_tokens == policy.cap("max_evidence_tokens")

    # 硬上限必须是有限值 —— 「先不限制」不是限制。
    assert 0 < s.budget.max_model_requests_per_turn <= 100
    assert 0 < s.budget.max_tool_calls_per_turn <= 100
    assert 0 < s.budget.max_turn_duration_seconds <= 3600
