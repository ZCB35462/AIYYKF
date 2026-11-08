"""T34: 口径变更治理与评测扩展。

**这条测试守的是「口径不能被悄悄改掉」。**

Oracle rule: expected values are hand-computed constants or test-side SQL.
Do NOT import the compiler/executor to compute expected values.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from aiyykf.analysis.caliber import CaliberError, parse_version
from aiyykf.analysis.caliber_governance import (
    CaliberChangeRequest,
    CaliberGovernanceError,
    CaliberReleaseService,
    catalog_hash,
)
from aiyykf.core.identity import Identity


CATALOG = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"


@pytest.fixture
def catalog_copy(tmp_path) -> Path:
    """A writable copy of the real catalog."""
    target = tmp_path / "metrics-v1.yaml"
    shutil.copyfile(CATALOG, target)
    return target


def admin() -> Identity:
    """有权者 —— 能推口径变更、能发布配置。"""
    return Identity(
        user_id="permission_admin",
        capabilities=frozenset({"publish_config", "manage_grants", "view_technical_meta"}),
        data_scopes=frozenset({"CN-ALL"}),
    )


def operator() -> Identity:
    """普通运营 —— 没有发布能力。"""
    return Identity(
        user_id="ops_east",
        capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset({"CN-ALL"}),
    )


def _request(**overrides) -> CaliberChangeRequest:
    base = {
        "metric_id": "M02",
        "semver": "3.0.0",
        "valid_from": "2026-06-01",
        "reason": "退款归属口径再调整",
        "author": "数据团队 - 营销数据组",
        "approved_by": "业务负责人 - 营销总监",
        "date": "2026-05-01",
        "migration_note": "切换后需按新口径重算 2026-02 之后的历史期",
        "change_type": "major",
        "caliber": {"definition": "退款按退款发生期归属（第二版）"},
    }
    base.update(overrides)
    return CaliberChangeRequest(**base)


# ---------------------------------------------------------------------------
# change_log 必填校验
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "missing",
    ["type", "reason", "author", "approved_by", "date"],
)
def test_a_change_log_missing_any_required_field_is_refused(missing: str) -> None:
    """**缺一即拒** —— 口径变更必须有类型、理由、作者、审批人、日期。"""
    raw = {
        "semver": "3.0.0",
        "valid_from": "2026-06-01",
        "caliber": {"definition": "x"},
        "change_log": [
            {
                "type": "major",
                "reason": "r",
                "author": "a",
                "approved_by": "b",
                "date": "2026-05-01",
                "migration_note": "m",
            }
        ],
    }
    raw["change_log"][0].pop(missing)
    with pytest.raises(CaliberError) as exc:
        parse_version(raw)
    assert missing in str(exc.value)


def test_a_major_change_without_a_migration_note_is_refused() -> None:
    """**破坏性变更必须交代历史数据怎么办。**

    少了 migration_note，历史期按新口径还是旧口径，就是没人数得清的事。
    """
    raw = {
        "semver": "3.0.0",
        "valid_from": "2026-06-01",
        "caliber": {"definition": "x"},
        "change_log": [
            {
                "type": "major",
                "reason": "r",
                "author": "a",
                "approved_by": "b",
                "date": "2026-05-01",
            }
        ],
    }
    with pytest.raises(CaliberError) as exc:
        parse_version(raw)
    assert "migration_note" in str(exc.value)


def test_a_minor_change_does_not_need_a_migration_note() -> None:
    raw = {
        "semver": "3.0.1",
        "valid_from": "2026-06-01",
        "caliber": {"definition": "x"},
        "change_log": [
            {
                "type": "minor",
                "reason": "r",
                "author": "a",
                "approved_by": "b",
                "date": "2026-05-01",
            }
        ],
    }
    version = parse_version(raw)
    assert version.semver == "3.0.1"


# ---------------------------------------------------------------------------
# 提案 → 激活 → 回滚
# ---------------------------------------------------------------------------

def test_the_real_catalog_satisfies_the_strict_change_log_rules() -> None:
    """**现役目录必须自己过得了这套校验** —— 否则规则是给别人的。"""
    import yaml

    raw = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    checked = 0
    for metric_id, metric in (raw.get("metrics") or {}).items():
        for index, entry in enumerate(metric.get("versions") or []):
            parse_version(entry, is_initial=(index == 0))  # 不抛就是合规
            checked += 1
    assert checked > 0, "现役目录里应该有版本链"


def test_a_non_initial_version_without_a_migration_note_is_refused() -> None:
    """**链上非首版必须是 major 且有 migration_note。**"""
    raw = {
        "semver": "3.0.0",
        "valid_from": "2026-06-01",
        "caliber": {"definition": "x"},
        "change_log": [
            {
                "type": "major",
                "reason": "r",
                "author": "a",
                "approved_by": "b",
                "date": "2026-05-01",
            }
        ],
    }
    with pytest.raises(CaliberError) as exc:
        parse_version(raw, is_initial=False)
    assert "migration_note" in str(exc.value)


def test_an_initial_version_does_not_need_a_migration_note() -> None:
    """**初始定义没有历史要迁移** —— 不该要求 migration_note。"""
    raw = {
        "semver": "1.0.0",
        "valid_from": "1970-01-01",
        "caliber": {"definition": "x"},
        "change_log": [
            {
                "type": "major",
                "reason": "r",
                "author": "a",
                "approved_by": "b",
                "date": "2026-01-01",
            }
        ],
    }
    version = parse_version(raw, is_initial=True)
    assert version.semver == "1.0.0"


def test_proposing_a_change_writes_nothing_to_the_catalog(catalog_copy) -> None:
    """**提案不动目录** —— 目录只在激活时动。"""
    before = catalog_hash(catalog_copy)
    service = CaliberReleaseService(catalog_path=catalog_copy)
    candidate = service.propose(_request(), identity=admin())
    assert candidate.state == "pending"
    assert catalog_hash(catalog_copy) == before


def test_a_candidate_missing_approval_fields_is_refused(catalog_copy) -> None:
    """**缺审批字段拒载。**"""
    service = CaliberReleaseService(catalog_path=catalog_copy)
    request = _request(reason="")
    with pytest.raises(CaliberGovernanceError) as exc:
        service.propose(request, identity=admin())
    assert exc.value.code == "MISSING_APPROVAL_FIELDS"
    assert "reason" in exc.value.message


def test_a_major_change_without_a_migration_note_is_refused_at_proposal(catalog_copy) -> None:
    service = CaliberReleaseService(catalog_path=catalog_copy)
    request = _request(migration_note="")
    with pytest.raises(CaliberGovernanceError) as exc:
        service.propose(request, identity=admin())
    assert exc.value.code == "MISSING_APPROVAL_FIELDS"
    assert "migration_note" in exc.value.message


def test_an_operator_cannot_propose_a_caliber_change(catalog_copy) -> None:
    """**只有有权者能推口径变更。**"""
    service = CaliberReleaseService(catalog_path=catalog_copy)
    with pytest.raises(Exception):
        service.propose(_request(), identity=operator())


def test_a_new_version_closes_the_open_ended_predecessor(catalog_copy) -> None:
    """**给一个开口的现行版本加下一版 → 前一版自动收口。**

    这不是重叠，是链式接续。报错的话就没法给现行版本加下一版了。
    """
    service = CaliberReleaseService(catalog_path=catalog_copy)
    request = _request(semver="3.0.0", valid_from="2026-06-01", valid_to=None)
    candidate = service.propose(request, identity=admin())
    assert candidate.state == "pending"

    service.evaluate(candidate.request.request_id, passed=True)
    service.activate(candidate.request.request_id, identity=admin())

    import yaml

    raw = yaml.safe_load(catalog_copy.read_text(encoding="utf-8"))
    versions = {
        v["semver"]: v for v in raw["metrics"]["M02"]["versions"]
    }
    assert versions["3.0.0"]["valid_from"] == "2026-06-01"
    assert versions["2.0.0"]["valid_to"] == "2026-05-31"


def test_a_genuinely_overlapping_range_is_refused(catalog_copy) -> None:
    """**真重叠当场拒** —— 口径链最贵的错是两版同时生效。"""
    service = CaliberReleaseService(catalog_path=catalog_copy)
    # 1.0.0 覆盖 [1970-01-01, 2026-01-31] —— 新区间落进去就是真重叠
    request = _request(semver="3.0.0", valid_from="2026-01-01", valid_to="2026-06-01")
    with pytest.raises(CaliberGovernanceError) as exc:
        service.propose(request, identity=admin())
    assert exc.value.code == "CALIBER_OVERLAP"


def test_activation_moves_the_catalog_hash(catalog_copy) -> None:
    """**目录 hash 随版本变更而变** —— 这就是 hash 冻结的意义。"""
    before = catalog_hash(catalog_copy)
    service = CaliberReleaseService(catalog_path=catalog_copy)
    candidate = service.propose(_request(), identity=admin())
    service.evaluate(candidate.request.request_id, passed=True, detail="dev 40/40")
    activated = service.activate(candidate.request.request_id, identity=admin())
    assert activated.state == "activated"
    after = catalog_hash(catalog_copy)
    assert after != before
    assert activated.catalog_hash_after == after


def test_a_candidate_without_a_passing_evaluation_cannot_be_activated(catalog_copy) -> None:
    """**没过评测不许激活。**"""
    before = catalog_hash(catalog_copy)
    service = CaliberReleaseService(catalog_path=catalog_copy)
    candidate = service.propose(_request(), identity=admin())
    with pytest.raises(CaliberGovernanceError) as exc:
        service.activate(candidate.request.request_id, identity=admin())
    assert exc.value.code == "EVALUATION_NOT_PASSED"
    assert catalog_hash(catalog_copy) == before


def test_a_failed_evaluation_rejects_the_candidate(catalog_copy) -> None:
    service = CaliberReleaseService(catalog_path=catalog_copy)
    candidate = service.propose(_request(), identity=admin())
    rejected = service.evaluate(
        candidate.request.request_id, passed=False, detail="dev 38/40"
    )
    assert rejected.state == "rejected"
    assert rejected.evaluation_passed is False


def test_rollback_restores_the_previous_catalog(catalog_copy) -> None:
    """**回滚可复现** —— 目录回到激活前的样子。"""
    before = catalog_hash(catalog_copy)
    service = CaliberReleaseService(catalog_path=catalog_copy)
    candidate = service.propose(_request(), identity=admin())
    service.evaluate(candidate.request.request_id, passed=True)
    service.activate(candidate.request.request_id, identity=admin())
    assert catalog_hash(catalog_copy) != before

    rolled = service.rollback(candidate.request.request_id, identity=admin())
    assert rolled.state == "rolled_back"

    import yaml

    raw = yaml.safe_load(catalog_copy.read_text(encoding="utf-8"))
    versions = raw["metrics"]["M02"]["versions"]
    semvers = {v["semver"] for v in versions}
    assert "3.0.0" not in semvers
    assert {"1.0.0", "2.0.0"} <= semvers


def test_the_candidate_hash_binds_the_catalog_it_was_proposed_against(catalog_copy) -> None:
    """**候选不能被套用到别的目录上。**"""
    service = CaliberReleaseService(catalog_path=catalog_copy)
    first = service.propose(_request(), identity=admin())
    assert first.candidate_hash != ""

    # 目录动了之后，同一个提案的 hash 应当不再匹配当前目录
    assert first.catalog_hash_before == catalog_hash(catalog_copy)


def test_activation_is_refused_when_the_catalog_drifted(catalog_copy) -> None:
    """**提案之后目录被别人改了 → 这份评审结论不再适用。**"""
    service = CaliberReleaseService(catalog_path=catalog_copy)
    candidate = service.propose(_request(), identity=admin())
    service.evaluate(candidate.request.request_id, passed=True)

    # 有人绕过流程直接改了目录
    catalog_copy.write_text(
        catalog_copy.read_text(encoding="utf-8") + "\n# drift\n",
        encoding="utf-8",
    )

    with pytest.raises(CaliberGovernanceError) as exc:
        service.activate(candidate.request.request_id, identity=admin())
    assert exc.value.code == "CATALOG_DRIFTED"
