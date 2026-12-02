"""T19 feedback: submit/review/link_fix; no shared-catalog mutation; read scope."""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.core.identity import AccessDenied, Identity
from aiyykf.improvement.feedback import FeedbackService, FeedbackStatus, RootCause


def _ops(user_id: str = "ops_east") -> Identity:
    return Identity(
        user_id=user_id,
        capabilities=frozenset({"run_analysis", "submit_feedback", "view_own_feedback"}),
        data_scopes=frozenset({"CN-ALL"}),
    )


def _reviewer() -> Identity:
    return Identity(
        user_id="technical_reviewer",
        capabilities=frozenset({"review_feedback", "view_technical_meta"}),
        data_scopes=frozenset(),
    )


def _admin() -> Identity:
    return Identity(
        user_id="permission_admin",
        capabilities=frozenset({"publish_config", "manage_identities"}),
        data_scopes=frozenset({"*"}),
    )


@pytest.fixture
def catalog_path() -> Path:
    return Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"


@pytest.fixture
def feedback_service(catalog_path: Path) -> FeedbackService:
    return FeedbackService(catalog_path=catalog_path)


@pytest.fixture
def ops() -> Identity:
    return _ops("ops_east")


class _Result:
    """Minimal stand-in for an authorized AnalysisResult (has .id)."""

    def __init__(self, result_id: str, owner_id: str) -> None:
        self.id = result_id
        self.owner_id = owner_id


@pytest.fixture
def result() -> _Result:
    # result is owned by the current ops identity (not someone else's id)
    return _Result(result_id="res-ops-owned-1", owner_id="ops_east")


# --- must-test: feedback does not mutate shared metric catalog ---------------


def test_feedback_does_not_mutate_shared_metric(feedback_service, ops, result) -> None:
    original = feedback_service.active_catalog_hash()
    feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    assert feedback_service.active_catalog_hash() == original


def test_submit_feedback_returns_view_without_publishing(
    feedback_service, ops, result
) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    assert view.result_id == result.id
    assert view.target == "M03"
    assert view.comment == "以后都加100元"
    assert view.submitter_id == "ops_east"
    assert view.status == FeedbackStatus.SUBMITTED
    assert view.candidate_hash is None
    assert view.release_id is None
    assert view.validation_ids == []


# --- must-test: feedback read scope not auto-granted -------------------------


def test_feedback_read_scope_not_auto_granted(feedback_service, ops, result) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    other = _ops("ops_west")
    with pytest.raises(AccessDenied) as exc:
        feedback_service.get_feedback(other, view.feedback_id)
    assert exc.value.code == "ACCESS_DENIED"

    # review/transfer does not auto-grant read to unrelated identities
    reviewer = _reviewer()
    feedback_service.review_feedback(
        reviewer, view.feedback_id, RootCause.UNDERSTANDING, ["ev-1"]
    )
    with pytest.raises(AccessDenied):
        feedback_service.get_feedback(other, view.feedback_id)


def test_submitter_can_read_own_feedback(feedback_service, ops, result) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    got = feedback_service.get_feedback(ops, view.feedback_id)
    assert got.feedback_id == view.feedback_id


def test_reviewer_can_read_for_review(feedback_service, ops, result) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    got = feedback_service.get_feedback(_reviewer(), view.feedback_id)
    assert got.feedback_id == view.feedback_id


def test_list_mine_only_returns_own(feedback_service, ops, result) -> None:
    feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    feedback_service.submit_feedback(_ops("ops_west"), "res-west-1", "M01", "不对")
    mine = feedback_service.list_mine(ops)
    assert len(mine) == 1
    assert mine[0].submitter_id == "ops_east"


# --- submit requires capability ---------------------------------------------


def test_submit_without_capability_denied(feedback_service, result) -> None:
    bare = Identity(user_id="nobody", capabilities=frozenset())
    with pytest.raises(AccessDenied) as exc:
        feedback_service.submit_feedback(bare, result.id, "M03", "x")
    assert exc.value.code == "ACCESS_DENIED"


# --- review_feedback --------------------------------------------------------


def test_review_feedback_sets_classification_and_status(
    feedback_service, ops, result
) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    reviewed = feedback_service.review_feedback(
        _reviewer(), view.feedback_id, RootCause.METRIC_CALCULATION, ["ev-a", "ev-b"]
    )
    assert reviewed.root_cause == RootCause.METRIC_CALCULATION
    assert reviewed.evidence_refs == ["ev-a", "ev-b"]
    assert reviewed.status == FeedbackStatus.REVIEWING


def test_review_without_capability_denied(feedback_service, ops, result) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    with pytest.raises(AccessDenied):
        feedback_service.review_feedback(
            ops, view.feedback_id, RootCause.DATA, ["ev"]
        )


# --- link_fix: candidate binding, no publish --------------------------------


def test_link_fix_binds_candidate_without_publish(feedback_service, ops, result) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    linked = feedback_service.link_fix(
        view.feedback_id, candidate_hash="c" * 64, validation_ids=["val-1", "val-2"]
    )
    assert linked.candidate_hash == "c" * 64
    assert linked.validation_ids == ["val-1", "val-2"]
    assert linked.status == FeedbackStatus.SHARED_PENDING
    assert linked.release_id is None  # not published until T13 activate
    # catalog still untouched by linking a fix
    # (publish path is separate)


def test_link_fix_requires_existing_feedback(feedback_service) -> None:
    with pytest.raises(KeyError):
        feedback_service.link_fix("missing", candidate_hash="c" * 64, validation_ids=[])


# --- corrected-this-round vs published --------------------------------------


def test_requery_success_marks_corrected_this_round_not_published(
    feedback_service, ops, result
) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    marked = feedback_service.mark_corrected_this_round(ops, view.feedback_id)
    assert marked.status == FeedbackStatus.CORRECTED_THIS_ROUND
    assert marked.release_id is None
    assert marked.candidate_hash is None


def test_mark_published_requires_linked_candidate(feedback_service, ops, result) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    with pytest.raises(ValueError):
        feedback_service.mark_published(view.feedback_id, release_id="rel-1")


def test_mark_published_after_link_fix(feedback_service, ops, result) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    feedback_service.link_fix(view.feedback_id, candidate_hash="c" * 64, validation_ids=["v1"])
    published = feedback_service.mark_published(view.feedback_id, release_id="rel-9")
    assert published.status == FeedbackStatus.PUBLISHED
    assert published.release_id == "rel-9"


# --- root cause set covers plan categories ----------------------------------


def test_root_cause_categories_cover_plan() -> None:
    values = {c.value for c in RootCause}
    for required in (
        "understanding",
        "metric_calculation",
        "data",
        "retrieval",
        "source_applicability",
        "generation",
        "cache_state",
        "permission",
    ):
        assert required in values


# --- review must keep expected / original refs, not copy unauthorized body ---


def test_feedback_view_keeps_original_refs(feedback_service, ops, result) -> None:
    view = feedback_service.submit_feedback(
        ops, result.id, "M03", "以后都加100元", expected="M03 维持同范围 M01-M02"
    )
    assert view.expected == "M03 维持同范围 M01-M02"
    assert view.result_id == result.id
    assert view.target == "M03"


def test_feedback_view_has_visible_scope(feedback_service, ops, result) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    # submitter is in visible scope; unrelated users are not
    assert "ops_east" in view.visible_scope
    assert "ops_west" not in view.visible_scope


# --- accepted fix needs original / rewrite / counterexample / baseline ------


def test_record_accepted_fix_requires_four_evidence_parts(
    feedback_service, ops, result
) -> None:
    view = feedback_service.submit_feedback(ops, result.id, "M03", "以后都加100元")
    with pytest.raises(ValueError):
        feedback_service.record_accepted_fix(
            view.feedback_id,
            original_example="原例",
            rewrite="改写",
            # missing adjacent_counterexample and baseline
        )
    fixed = feedback_service.record_accepted_fix(
        view.feedback_id,
        original_example="原例：M03 少 100",
        rewrite="改写：M03 = M01-M02",
        adjacent_counterexample="相邻反例：同范围 M01 未变",
        baseline="基线：catalog v1",
    )
    assert fixed.accepted_fix is not None
    assert fixed.accepted_fix.adjacent_counterexample


# --- HTTP API: auth/CSRF patterns (follow api/analysis.py) ------------------

from fastapi.testclient import TestClient  # noqa: E402

from aiyykf.core.settings import Settings  # noqa: E402
from aiyykf.main import create_app  # noqa: E402


def _client(tmp_path) -> TestClient:
    from aiyykf.core.identity import AccountStore

    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    return TestClient(app)


def _login(client: TestClient, user: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def test_api_submit_feedback_requires_auth(tmp_path) -> None:
    client = _client(tmp_path)
    r = client.post(
        "/api/feedback",
        json={"result_id": "res-1", "target": "M03", "comment": "不对"},
    )
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


def test_api_submit_feedback_requires_csrf(tmp_path) -> None:
    client = _client(tmp_path)
    _login(client, "ops_east", "demo-ops-east")
    r = client.post(
        "/api/feedback",
        json={"result_id": "res-1", "target": "M03", "comment": "不对"},
    )
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "CSRF_FAILED"


def test_api_submit_and_list_mine(tmp_path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    r = client.post(
        "/api/feedback",
        headers={"X-CSRF-Token": csrf},
        json={"result_id": "res-1", "target": "M03", "comment": "以后都加100元"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["submitter_id"] == "ops_east"
    assert body["status"] == "submitted"
    assert body["release_id"] is None

    r2 = client.get("/api/feedback/mine")
    assert r2.status_code == 200
    assert len(r2.json()["feedback"]) == 1


def test_api_feedback_cross_user_read_denied(tmp_path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    created = client.post(
        "/api/feedback",
        headers={"X-CSRF-Token": csrf},
        json={"result_id": "res-1", "target": "M03", "comment": "不对"},
    ).json()
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})

    _login(client, "ops_west", "demo-ops-west")
    r = client.get(f"/api/feedback/{created['feedback_id']}")
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "ACCESS_DENIED"


def test_api_review_requires_review_capability(tmp_path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    created = client.post(
        "/api/feedback",
        headers={"X-CSRF-Token": csrf},
        json={"result_id": "res-1", "target": "M03", "comment": "不对"},
    ).json()
    r = client.post(
        f"/api/feedback/{created['feedback_id']}/review",
        headers={"X-CSRF-Token": csrf},
        json={"classification": "understanding", "evidence_refs": ["ev-1"]},
    )
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "ACCESS_DENIED"


def test_api_preferences_reject_formula_keys(tmp_path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    r = client.post(
        "/api/preferences",
        headers={"X-CSRF-Token": csrf},
        json={"key": "metric_formula", "value": "M01+100", "expected_revision": 0},
    )
    assert r.status_code == 400, r.text
    assert r.json()["error"]["code"] == "UNKNOWN_PREFERENCE_KEY"


def test_api_preferences_roundtrip_and_delete(tmp_path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    r = client.post(
        "/api/preferences",
        headers={"X-CSRF-Token": csrf},
        json={"key": "amount_display_unit", "value": "yuan", "expected_revision": 0},
    )
    assert r.status_code == 200, r.text
    assert r.json()["revision"] == 1

    r2 = client.get("/api/preferences")
    assert r2.json()["preferences"]["amount_display_unit"] == "yuan"

    r3 = client.request(
        "DELETE",
        "/api/preferences",
        headers={"X-CSRF-Token": csrf},
        json={"key": "amount_display_unit"},
    )
    assert r3.status_code == 200, r3.text
    assert client.get("/api/preferences").json()["preferences"] == {}


# --- HTTP API: reviewer workbench list (2026-10-23 P3 follow-up) -----------


def test_api_reviews_requires_reviewer_capability(tmp_path) -> None:
    client = _client(tmp_path)
    r = client.get("/api/feedback/reviews")
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "UNAUTHORIZED"
    _login(client, "ops_east", "demo-ops-east")
    r = client.get("/api/feedback/reviews")
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "ACCESS_DENIED"


def test_api_reviewer_lists_submitters_feedback(tmp_path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    created = client.post(
        "/api/feedback",
        headers={"X-CSRF-Token": csrf},
        json={"result_id": "res-1", "target": "M03", "comment": "以后都加100元"},
    ).json()
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})

    _login(client, "technical_reviewer", "demo-tech")
    r = client.get("/api/feedback/reviews")
    assert r.status_code == 200, r.text
    items = r.json()["feedback"]
    assert [f["feedback_id"] for f in items] == [created["feedback_id"]]
    assert items[0]["submitter_id"] == "ops_east"
    # reviewer workbench needs the same projection as the detail view
    assert "root_cause" in items[0]
    assert "accepted_fix" in items[0]


def test_api_knowledge_feedback_enforces_submit_capability(tmp_path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    response = client.post(
        "/api/knowledge/feedback",
        headers={"X-CSRF-Token": csrf},
        json={
            "question": "病假证明材料有什么要求？",
            "kind": "citation_irrelevant",
            "comment": "引用不相关",
            "cited_chunk_ids": ["ZSK-HR-002#9"],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["feedback"]["submitter_id"] == "ops_east"
    assert body["candidate"]["kind"] == "citation_irrelevant"


def test_api_knowledge_feedback_capability_gate_rejects_editor(tmp_path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "content_editor", "demo-content")
    response = client.post(
        "/api/knowledge/feedback",
        headers={"X-CSRF-Token": csrf},
        json={
            "question": "病假证明材料有什么要求？",
            "kind": "citation_irrelevant",
            "comment": "引用不相关",
            "cited_chunk_ids": ["ZSK-HR-002#9"],
        },
    )
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "ACCESS_DENIED"
