"""T13 candidate dependency: old hash validation after edit → cannot activate."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore, Identity
from aiyykf.core.releases import ReleaseBlocked, ReleaseService
from aiyykf.core.settings import Settings
from aiyykf.improvement.candidates import compile_candidate
from aiyykf.improvement.evaluation import EvaluationStore, validate_candidate


def _admin() -> Identity:
    return Identity(
        user_id="permission_admin",
        capabilities=frozenset({"publish_config"}),
        data_scopes=frozenset({"*"}),
        doc_scopes=frozenset(),
    )


def test_old_hash_validation_after_edit_cannot_activate(seed_validation) -> None:
    """Validate hash1, then edit (recompile) → hash2; hash2 has no validation."""
    eval_store = EvaluationStore()
    svc = ReleaseService(evaluation_store=eval_store)
    base = {"model": "gpt-4", "temperature": 0.7}

    c1 = compile_candidate(base, {"temperature": 0.5}, _admin())
    seed_validation(eval_store, c1.candidate_hash, "suite-1")
    eval_store.validate(c1.candidate_hash, "suite-1")

    # edit: recompile with different overrides → new hash
    c2 = compile_candidate(base, {"temperature": 0.9}, _admin())
    assert c2.candidate_hash != c1.candidate_hash

    # old validation does not apply to new hash
    with pytest.raises(ReleaseBlocked) as exc:
        svc.activate(c2.candidate_hash, expected_base_revision=0, identity=_admin())
    assert exc.value.code == "JOB_NOT_SUCCEEDED"

    # and the old hash itself can still be activated (its validation is intact)
    view = svc.activate(c1.candidate_hash, expected_base_revision=0, identity=_admin())
    assert view.candidate_hash == c1.candidate_hash


def test_compile_candidate_deterministic_hash() -> None:
    base = {"a": 1, "b": [1, 2, 3]}
    overrides = {"c": "hello"}
    c1 = compile_candidate(base, overrides, _admin())
    c2 = compile_candidate(base, overrides, _admin())
    assert c1.candidate_hash == c2.candidate_hash


def test_compile_candidate_different_overrides_different_hash() -> None:
    base = {"a": 1}
    c1 = compile_candidate(base, {"x": 1}, _admin())
    c2 = compile_candidate(base, {"x": 2}, _admin())
    assert c1.candidate_hash != c2.candidate_hash


def test_compile_candidate_canonical_json_order_independent() -> None:
    base = {"b": 2, "a": 1}
    base_reordered = {"a": 1, "b": 2}
    c1 = compile_candidate(base, {}, _admin())
    c2 = compile_candidate(base_reordered, {}, _admin())
    assert c1.candidate_hash == c2.candidate_hash


def test_validation_result_stored_per_hash(seed_validation) -> None:
    store = EvaluationStore()
    c1 = compile_candidate({"k": 1}, {}, _admin())
    c2 = compile_candidate({"k": 2}, {}, _admin())
    seed_validation(store, c1.candidate_hash, "suite-a")
    v1 = store.validate(c1.candidate_hash, "suite-a")
    assert store.has_passing(c1.candidate_hash) is True
    assert store.has_passing(c2.candidate_hash) is False
    assert v1.candidate_hash == c1.candidate_hash
    assert v1.gate_result == "pass"
    assert v1.job_state == "succeeded"


def test_validate_candidate_requires_explicit_store(seed_validation) -> None:
    """validate_candidate must use a caller-supplied store — no module default."""
    store = EvaluationStore()
    c = compile_candidate({"z": 1}, {}, _admin())
    seed_validation(store, c.candidate_hash, "suite-x")
    v = validate_candidate(c.candidate_hash, "suite-x", store=store)
    assert v.gate_result == "pass"
    # the store is the same object — result is visible via has_passing
    assert store.has_passing(c.candidate_hash) is True


def test_validate_candidate_shares_store_with_api_path(tmp_path, seed_validation) -> None:
    """Validation via validate_candidate() and API activate must share one store."""
    from aiyykf.main import create_app

    acct = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    acct.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=acct)
    client = TestClient(app)

    # login as permission_admin (has publish_config)
    r = client.post(
        "/api/auth/login",
        json={"username": "permission_admin", "password": "demo-admin"},
    )
    assert r.status_code == 200, r.text
    csrf = r.json()["csrf_token"]

    # use the EvaluationStore wired in app.state
    eval_store: EvaluationStore = app.state.evaluation_store
    release_service: ReleaseService = app.state.release_service

    cand = compile_candidate({"shared": True}, {}, _admin())
    seed_validation(eval_store, cand.candidate_hash, "suite-api")
    validate_candidate(cand.candidate_hash, "suite-api", store=eval_store)

    # API activate should see the validation (same store)
    r = client.post(
        "/api/admin/config/activate",
        headers={"X-CSRF-Token": csrf},
        json={"candidate_hash": cand.candidate_hash, "expected_base_revision": 0},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["candidate_hash"] == cand.candidate_hash
    assert body["state"] == "active"
