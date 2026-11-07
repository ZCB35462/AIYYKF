"""Shared fixtures: real app TestClient + demo identity sessions (T02)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.improvement.evaluation import EvaluationStore
from aiyykf.improvement.evaluation_runner import (
    EvalCase,
    exact_match_gate,
    run_suite,
    suite_hash,
)
from aiyykf.main import create_app


@pytest.fixture
def account_store(tmp_path) -> AccountStore:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    return store


@pytest.fixture
def app(tmp_path, account_store):
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    return create_app(settings, account_store=account_store)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def ops_session(client):
    r = client.post(
        "/api/auth/login",
        json={"username": "ops_east", "password": "demo-ops-east"},
    )
    assert r.status_code == 200, r.text
    return {
        "session": client.cookies.get("session"),
        "csrf": r.json()["csrf_token"],
    }


@pytest.fixture
def seed_validation():
    """Record real suite evidence so validate(candidate_hash, suite_id) can pass.

    Registers a one-case suite and a passing EvalReport — no stubbing of
    validate() itself; the real gates then accept this evidence.
    """

    def _seed(store: EvaluationStore, candidate_hash: str, suite_id: str) -> None:
        cases = [EvalCase(case_id="c1", question="q", expected="ok")]
        store.register_suite(suite_id, suite_hash(cases))
        store.record_report(
            run_suite(
                cases,
                lambda p: "ok",
                exact_match_gate,
                candidate_hash=candidate_hash,
                suite_id=suite_id,
            )
        )

    return _seed
