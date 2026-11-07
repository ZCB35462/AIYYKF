"""T19 correction→release: original error → fix → publish → new session → counterexample."""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.core.identity import AccessDenied, Identity
from aiyykf.improvement.evaluation import EvaluationStore
from aiyykf.improvement.feedback import FeedbackService, FeedbackStatus, RootCause
from aiyykf.core.releases import ReleaseService


def _ops() -> Identity:
    return Identity(
        user_id="ops_east",
        capabilities=frozenset({"run_analysis", "submit_feedback", "view_own_feedback"}),
        data_scopes=frozenset({"CN-ALL"}),
    )


def _reviewer() -> Identity:
    return Identity(
        user_id="technical_reviewer",
        capabilities=frozenset({"review_feedback", "run_evaluations"}),
        data_scopes=frozenset(),
    )


def _admin() -> Identity:
    return Identity(
        user_id="permission_admin",
        capabilities=frozenset({"publish_config"}),
        data_scopes=frozenset({"*"}),
    )


@pytest.fixture
def catalog_path() -> Path:
    return Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"


@pytest.fixture
def eval_store() -> EvaluationStore:
    return EvaluationStore()


@pytest.fixture
def release_service(eval_store: EvaluationStore) -> ReleaseService:
    return ReleaseService(evaluation_store=eval_store)


@pytest.fixture
def feedback_service(catalog_path: Path) -> FeedbackService:
    return FeedbackService(catalog_path=catalog_path)


def _submit_wrong_result(feedback_service: FeedbackService):
    return feedback_service.submit_feedback(
        _ops(),
        "res-original-error",
        "M03",
        "以后都加100元",
        expected="M03 = 同范围 M01 - M02",
    )


# --- must: re-query success alone is only "corrected this round" ------------


def test_requery_success_is_not_shared_publish(feedback_service) -> None:
    original_hash = feedback_service.active_catalog_hash()
    view = _submit_wrong_result(feedback_service)

    # 当轮理解错误改条件并重查 → 本次已纠正，但不改共享目录、不自动发布
    marked = feedback_service.mark_corrected_this_round(_ops(), view.feedback_id)
    assert marked.status == FeedbackStatus.CORRECTED_THIS_ROUND
    assert marked.release_id is None
    assert feedback_service.active_catalog_hash() == original_hash


# --- must: published only after candidate hash + validation + T13 activate --


def test_shared_fix_publishes_only_after_t13_activate(
    feedback_service, eval_store, release_service, seed_validation
) -> None:
    original_hash = feedback_service.active_catalog_hash()
    view = _submit_wrong_result(feedback_service)

    # 共享事实走核验资产候选
    feedback_service.review_feedback(
        _reviewer(), view.feedback_id, RootCause.METRIC_CALCULATION, ["ev-1"]
    )
    candidate_hash = "a" * 64
    seed_validation(eval_store, candidate_hash, "correction-suite")
    eval_store.validate(candidate_hash, "correction-suite")
    linked = feedback_service.link_fix(
        view.feedback_id,
        candidate_hash=candidate_hash,
        validation_ids=["correction-suite"],
    )
    assert linked.status == FeedbackStatus.SHARED_PENDING
    assert linked.release_id is None
    # still not published; shared catalog hash unchanged by feedback/link
    assert feedback_service.active_catalog_hash() == original_hash

    # T13 activate is the gate that turns a candidate into a shared release
    release = release_service.activate(
        candidate_hash, expected_base_revision=0, identity=_admin()
    )
    published = feedback_service.mark_published(
        view.feedback_id, release_id=release.release_id
    )
    assert published.status == FeedbackStatus.PUBLISHED
    assert published.release_id == release.release_id
    assert published.candidate_hash == candidate_hash
    assert published.validation_ids == ["correction-suite"]


def test_link_fix_without_validation_still_pending_not_published(
    feedback_service, release_service, eval_store
) -> None:
    view = _submit_wrong_result(feedback_service)
    candidate_hash = "b" * 64
    linked = feedback_service.link_fix(
        view.feedback_id, candidate_hash=candidate_hash, validation_ids=[]
    )
    assert linked.status == FeedbackStatus.SHARED_PENDING
    # activate would be blocked without a passing validation job
    with pytest.raises(Exception):
        release_service.activate(
            candidate_hash, expected_base_revision=0, identity=_admin()
        )
    # therefore feedback must NOT be marked published
    assert linked.release_id is None
    assert linked.status != FeedbackStatus.PUBLISHED


# --- full path: 原错→修复→发布→新会话同义问→相邻反例 ----------------------


def test_original_error_fix_publish_then_new_session_and_counterexample(
    feedback_service, eval_store, release_service, seed_validation
) -> None:
    original_hash = feedback_service.active_catalog_hash()
    view = _submit_wrong_result(feedback_service)

    # 1) review / root cause
    reviewed = feedback_service.review_feedback(
        _reviewer(), view.feedback_id, RootCause.METRIC_CALCULATION, ["ev-orig"]
    )
    assert reviewed.root_cause == RootCause.METRIC_CALCULATION

    # 2) accepted fix requires original / rewrite / counterexample / baseline
    fixed = feedback_service.record_accepted_fix(
        view.feedback_id,
        original_example="原例：ops 报「以后都加100元」，M03 显示 20100",
        rewrite="改写：M03 维持同范围 M01-M02，不加固定偏移",
        adjacent_counterexample="相邻反例：M01 未变时 M03 不应 +100",
        baseline="基线：metrics-v1.yaml M03 formula 同范围 M01-M02",
    )
    assert fixed.accepted_fix is not None

    # 3) candidate + validation + T13 activate
    candidate_hash = "c" * 64
    seed_validation(eval_store, candidate_hash, "correction-suite")
    eval_store.validate(candidate_hash, "correction-suite")
    feedback_service.link_fix(
        view.feedback_id,
        candidate_hash=candidate_hash,
        validation_ids=["correction-suite"],
    )
    release = release_service.activate(
        candidate_hash, expected_base_revision=0, identity=_admin()
    )
    published = feedback_service.mark_published(
        view.feedback_id, release_id=release.release_id
    )

    # 4) 新会话同义问：published fix is visible to the submitter in a fresh lookup
    same_view = feedback_service.get_feedback(_ops(), published.feedback_id)
    assert same_view.status == FeedbackStatus.PUBLISHED
    assert same_view.candidate_hash == candidate_hash

    # 5) 相邻反例 remains recorded on the fix (regression hook)
    assert "M01 未变" in same_view.accepted_fix.adjacent_counterexample

    # shared catalog hash is still the pre-feedback hash object identity of
    # "feedback never mutates the shared metric catalog"; publish is a release
    # concern (T13), not a feedback-side mutation.
    assert feedback_service.active_catalog_hash() == original_hash


# --- code defect path: link version only, never execute model code ----------


def test_code_defect_links_version_without_execution(feedback_service) -> None:
    view = feedback_service.submit_feedback(
        _ops(), "res-code-1", "answer", "导出按钮报错"
    )
    linked = feedback_service.link_code_fix(
        view.feedback_id,
        fix_version="backend@1.2.3",
        validation_ids=["regression-1"],
    )
    assert linked.fix_version == "backend@1.2.3"
    assert linked.status == FeedbackStatus.SHARED_PENDING
    # no code body is stored for online execution
    assert linked.generated_code is None


# --- four-path routing hint -------------------------------------------------


def test_route_kind_covers_four_paths(feedback_service) -> None:
    view = feedback_service.submit_feedback(_ops(), "res-1", "M03", "不对")
    for kind in (
        "turn_requery",
        "personal_pref",
        "shared_asset",
        "code_fix",
    ):
        routed = feedback_service.set_route(view.feedback_id, kind)
        assert routed.route == kind
