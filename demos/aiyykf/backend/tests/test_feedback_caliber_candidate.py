"""T34: 反馈产出候选口径变更。

**这是对 T19「反馈永不改目录」死限制的修正。**

旧规则被实现成了「构造时算一次 hash 就冻住」，结果口径变更只能靠
人手改 YAML，绕过了评审、评测和发布链。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from aiyykf.improvement.feedback import (
    FeedbackError,
    FeedbackService,
    FeedbackStatus,
    RootCause,
)
from aiyykf.core.identity import Identity

CATALOG = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"


@pytest.fixture
def catalog_copy(tmp_path) -> Path:
    target = tmp_path / "metrics-v1.yaml"
    shutil.copyfile(CATALOG, target)
    return target


def reviewer() -> Identity:
    return Identity(
        user_id="technical_reviewer",
        capabilities=frozenset({"review_feedback", "view_technical_meta"}),
        data_scopes=frozenset({"CN-ALL"}),
    )


def admin() -> Identity:
    return Identity(
        user_id="permission_admin",
        capabilities=frozenset({"publish_config", "review_feedback"}),
        data_scopes=frozenset({"CN-ALL"}),
    )


def operator() -> Identity:
    return Identity(
        user_id="ops_east",
        capabilities=frozenset({"submit_feedback"}),
        data_scopes=frozenset({"CN-ALL"}),
    )


def _reviewed_feedback(service: FeedbackService) -> str:
    """Submit + review one feedback, return its id."""
    view = service.submit_feedback(
        operator(), "res-1", "M02", "退款口径和财务对不上",
    )
    service.review_feedback(
        reviewer(), view.feedback_id, RootCause.METRIC_CALCULATION, ["ev-1"]
    )
    return view.feedback_id


def test_a_feedback_can_produce_a_caliber_candidate(catalog_copy) -> None:
    """**反馈能产出候选口径变更** —— 这是 T34 解除死限制的核心。"""
    service = FeedbackService(catalog_path=catalog_copy)
    feedback_id = _reviewed_feedback(service)
    view = service.propose_caliber_change(
        admin(),
        feedback_id,
        metric_id="M02",
        semver="3.0.0",
        valid_from="2026-06-01",
        reason="退款归属口径再调整",
        author="数据团队 - 营销数据组",
        approved_by="业务负责人 - 营销总监",
        date="2026-05-01",
        migration_note="切换后需按新口径重算历史期",
    )
    assert view.caliber_candidate_id
    assert view.caliber_candidate_hash
    assert view.caliber_metric_id == "M02"
    assert view.caliber_state == "pending"
    assert view.status == FeedbackStatus.SHARED_PENDING


def test_proposing_a_candidate_does_not_change_the_catalog(catalog_copy) -> None:
    """**反馈本身仍然不改目录** —— 它只提候选。"""
    service = FeedbackService(catalog_path=catalog_copy)
    before = service.active_catalog_hash()
    feedback_id = _reviewed_feedback(service)
    service.propose_caliber_change(
        admin(),
        feedback_id,
        metric_id="M02",
        semver="3.0.0",
        valid_from="2026-06-01",
        reason="退款归属口径再调整",
        author="数据团队 - 营销数据组",
        approved_by="业务负责人 - 营销总监",
        date="2026-05-01",
        migration_note="切换后需按新口径重算历史期",
    )
    assert service.active_catalog_hash() == before


def test_an_unreviewed_feedback_cannot_produce_a_candidate(catalog_copy) -> None:
    """**没评审的反馈不许提候选** —— 否则反馈就能直接推动口径。"""
    service = FeedbackService(catalog_path=catalog_copy)
    view = service.submit_feedback(
        operator(), "res-1", "M02", "口径不对"
    )
    with pytest.raises(FeedbackError) as exc:
        service.propose_caliber_change(
            admin(),
            view.feedback_id,
            metric_id="M02",
            semver="3.0.0",
            valid_from="2026-06-01",
            reason="r",
            author="a",
            approved_by="b",
            date="2026-05-01",
            migration_note="m",
        )
    assert exc.value.code == "NOT_REVIEWED"


def test_a_candidate_missing_approval_fields_is_refused(catalog_copy) -> None:
    """**缺审批字段拒载** —— 反馈这条路也一样。"""
    service = FeedbackService(catalog_path=catalog_copy)
    feedback_id = _reviewed_feedback(service)
    with pytest.raises(FeedbackError) as exc:
        service.propose_caliber_change(
            admin(),
            feedback_id,
            metric_id="M02",
            semver="3.0.0",
            valid_from="2026-06-01",
            reason="",
            author="a",
            approved_by="b",
            date="2026-05-01",
            migration_note="m",
        )
    assert exc.value.code == "MISSING_APPROVAL_FIELDS"


def test_an_operator_cannot_produce_a_caliber_candidate(catalog_copy) -> None:
    """**普通运营提不了候选** —— 需要 review_feedback 能力。"""
    service = FeedbackService(catalog_path=catalog_copy)
    feedback_id = _reviewed_feedback(service)
    with pytest.raises(Exception):
        service.propose_caliber_change(
            operator(),
            feedback_id,
            metric_id="M02",
            semver="3.0.0",
            valid_from="2026-06-01",
            reason="r",
            author="a",
            approved_by="b",
            date="2026-05-01",
            migration_note="m",
        )


def test_the_catalog_hash_follows_the_version_chain(catalog_copy) -> None:
    """**目录 hash 跟着版本链走** —— 口径一变，下游必须看得见。"""
    service = FeedbackService(catalog_path=catalog_copy)
    before = service.active_catalog_hash()

    from aiyykf.analysis.caliber_governance import (
        CaliberChangeRequest,
        CaliberReleaseService,
    )

    governance = CaliberReleaseService(catalog_path=catalog_copy)
    admin_identity = admin()
    candidate = governance.propose(
        CaliberChangeRequest(
            metric_id="M02",
            semver="3.0.0",
            valid_from="2026-06-01",
            reason="新一版口径",
            author="数据团队 - 营销数据组",
            approved_by="业务负责人 - 营销总监",
            date="2026-05-01",
            migration_note="历史期按新口径重算",
            change_type="major",
            caliber={"definition": "第三版口径"},
        ),
        identity=admin_identity,
    )
    governance.evaluate(candidate.request.request_id, passed=True)
    governance.activate(candidate.request.request_id, identity=admin_identity)

    assert service.active_catalog_hash() != before
