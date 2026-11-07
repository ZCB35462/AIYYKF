"""T13 release: activate/rollback gates, revision mismatch, feedback preserved."""

from __future__ import annotations

import pytest

from aiyykf.core.identity import AccessDenied, Identity
from aiyykf.core.releases import ReleaseBlocked, ReleaseService
from aiyykf.improvement.candidates import compile_candidate
from aiyykf.improvement.evaluation import EvaluationStore


def _admin() -> Identity:
    return Identity(
        user_id="permission_admin",
        capabilities=frozenset({"publish_config", "manage_identities"}),
        data_scopes=frozenset({"*"}),
        doc_scopes=frozenset(),
    )


def _ops() -> Identity:
    return Identity(
        user_id="ops_east",
        capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset({"CN-EAST"}),
        doc_scopes=frozenset(),
    )


def _make_candidate(base: dict, overrides: dict, identity: Identity):
    return compile_candidate(base, overrides, identity)


# --- must-test: READY marker without successful job → JOB_NOT_SUCCEEDED ------


def test_activate_without_validation_job_blocked() -> None:
    svc = ReleaseService()
    cand = _make_candidate({"a": 1}, {}, _admin())
    with pytest.raises(ReleaseBlocked) as exc:
        svc.activate(cand.candidate_hash, expected_base_revision=0, identity=_admin())
    assert exc.value.code == "JOB_NOT_SUCCEEDED"


def test_activate_after_validation_succeeds(seed_validation) -> None:
    eval_store = EvaluationStore()
    svc = ReleaseService(evaluation_store=eval_store)
    cand = _make_candidate({"a": 1}, {}, _admin())
    seed_validation(eval_store, cand.candidate_hash, "suite-1")
    eval_store.validate(cand.candidate_hash, "suite-1")
    view = svc.activate(cand.candidate_hash, expected_base_revision=0, identity=_admin())
    assert view.state == "active"
    assert view.candidate_hash == cand.candidate_hash
    assert view.revision == 1


# --- must-test: missing publish capability → denied --------------------------


def test_activate_missing_publish_capability_denied() -> None:
    eval_store = EvaluationStore()
    svc = ReleaseService(evaluation_store=eval_store)
    cand = _make_candidate({"a": 1}, {}, _ops())
    eval_store.validate(cand.candidate_hash, "suite-1")
    with pytest.raises(AccessDenied) as exc:
        svc.activate(cand.candidate_hash, expected_base_revision=0, identity=_ops())
    assert exc.value.code == "ACCESS_DENIED"


def test_rollback_missing_publish_capability_denied() -> None:
    svc = ReleaseService()
    with pytest.raises(AccessDenied):
        svc.rollback("any-id", expected_base_revision=0, identity=_ops())


# --- must-test: activate requires expected_base_revision; mismatch -----------


def test_activate_revision_mismatch_blocked() -> None:
    eval_store = EvaluationStore()
    svc = ReleaseService(evaluation_store=eval_store)
    cand = _make_candidate({"a": 1}, {}, _admin())
    eval_store.validate(cand.candidate_hash, "suite-1")
    with pytest.raises(ReleaseBlocked) as exc:
        svc.activate(cand.candidate_hash, expected_base_revision=999, identity=_admin())
    assert exc.value.code == "REVISION_MISMATCH"


def test_rollback_revision_mismatch_blocked() -> None:
    svc = ReleaseService()
    with pytest.raises(ReleaseBlocked) as exc:
        svc.rollback("some-id", expected_base_revision=42, identity=_admin())
    assert exc.value.code == "REVISION_MISMATCH"


# --- must-test: rollback does not delete feedback/preferences ----------------


def test_rollback_preserves_feedback_and_preferences(seed_validation) -> None:
    eval_store = EvaluationStore()
    svc = ReleaseService(evaluation_store=eval_store)
    cand1 = _make_candidate({"a": 1}, {}, _admin())
    seed_validation(eval_store, cand1.candidate_hash, "suite-1")
    eval_store.validate(cand1.candidate_hash, "suite-1")
    r1 = svc.activate(cand1.candidate_hash, expected_base_revision=0, identity=_admin())

    cand2 = _make_candidate({"a": 1}, {"b": 2}, _admin())
    seed_validation(eval_store, cand2.candidate_hash, "suite-1")
    eval_store.validate(cand2.candidate_hash, "suite-1")
    r2 = svc.activate(cand2.candidate_hash, expected_base_revision=1, identity=_admin())

    # simulate feedback and preferences existing before rollback
    svc.feedback["user-1"] = {"rating": 5}
    svc.preferences["user-1"] = {"theme": "dark"}

    rolled = svc.rollback(r2.release_id, expected_base_revision=2, identity=_admin())
    assert rolled.state == "active"
    assert rolled.candidate_hash == cand1.candidate_hash
    assert svc.feedback["user-1"] == {"rating": 5}
    assert svc.preferences["user-1"] == {"theme": "dark"}


# --- rollback requires currently active release_id --------------------------


def test_rollback_requires_active_release(seed_validation) -> None:
    eval_store = EvaluationStore()
    svc = ReleaseService(evaluation_store=eval_store)
    c1 = _make_candidate({"a": 1}, {}, _admin())
    seed_validation(eval_store, c1.candidate_hash, "suite-1")
    eval_store.validate(c1.candidate_hash, "suite-1")
    r1 = svc.activate(c1.candidate_hash, expected_base_revision=0, identity=_admin())

    c2 = _make_candidate({"a": 2}, {}, _admin())
    seed_validation(eval_store, c2.candidate_hash, "suite-1")
    eval_store.validate(c2.candidate_hash, "suite-1")
    r2 = svc.activate(c2.candidate_hash, expected_base_revision=1, identity=_admin())

    # r1 is no longer active — rollback r1 must be rejected
    with pytest.raises(ReleaseBlocked) as exc:
        svc.rollback(r1.release_id, expected_base_revision=2, identity=_admin())
    assert exc.value.code == "NOT_ACTIVE"

    # r2 is active — rollback r2 succeeds
    rolled = svc.rollback(r2.release_id, expected_base_revision=2, identity=_admin())
    assert rolled.state == "active"
    assert rolled.candidate_hash == c1.candidate_hash


# --- basic release flow -----------------------------------------------------


def test_activate_then_list_contains_release(seed_validation) -> None:
    eval_store = EvaluationStore()
    svc = ReleaseService(evaluation_store=eval_store)
    cand = _make_candidate({"x": 1}, {"y": 2}, _admin())
    seed_validation(eval_store, cand.candidate_hash, "suite-1")
    eval_store.validate(cand.candidate_hash, "suite-1")
    svc.activate(cand.candidate_hash, expected_base_revision=0, identity=_admin())
    releases = svc.list_releases()
    assert len(releases) == 1
    assert releases[0].state == "active"


def test_second_activate_supersedes_first(seed_validation) -> None:
    eval_store = EvaluationStore()
    svc = ReleaseService(evaluation_store=eval_store)
    c1 = _make_candidate({"v": 1}, {}, _admin())
    seed_validation(eval_store, c1.candidate_hash, "suite-1")
    eval_store.validate(c1.candidate_hash, "suite-1")
    r1 = svc.activate(c1.candidate_hash, expected_base_revision=0, identity=_admin())

    c2 = _make_candidate({"v": 2}, {}, _admin())
    seed_validation(eval_store, c2.candidate_hash, "suite-1")
    eval_store.validate(c2.candidate_hash, "suite-1")
    r2 = svc.activate(c2.candidate_hash, expected_base_revision=1, identity=_admin())
    assert r2.revision == 2
    assert r2.previous_release_id == r1.release_id

    all_r = svc.list_releases()
    states = [r.state for r in all_r]
    assert states.count("active") == 1
    assert states.count("superseded") == 1
