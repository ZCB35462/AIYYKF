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
    s = Settings.for_test(Path("unused"), dependencies_ready=True)
    assert s.budget.max_model_requests_per_turn == 12
    assert s.budget.max_tool_calls_per_turn == 20
    assert s.budget.max_sql_executions_per_turn == 40
    assert s.budget.max_external_requests_per_turn == 40
    assert s.budget.max_turn_duration_seconds == 120
    assert s.budget.max_sql_duration_seconds == 2
    assert s.budget.max_sql_rows == 1000
    assert s.budget.output_token_reserve == 2048
    assert s.budget.max_evidence_tokens == 8192
