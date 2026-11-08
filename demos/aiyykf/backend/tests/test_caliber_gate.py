"""T34: 口径质量门禁。

**「门禁跑不起来」不等于「门禁通过」。**

这条测试守的就是这件事：门禁必须自己跑，不能靠调用方传一个布尔值。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from aiyykf.improvement.eval_suites import (
    CALIBER_CHECK_IDS,
    run_caliber_gate,
)

CATALOG = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"


@pytest.fixture
def catalog_copy(tmp_path) -> Path:
    target = tmp_path / "metrics-v1.yaml"
    shutil.copyfile(CATALOG, target)
    return target


def test_the_shipped_catalog_passes_the_caliber_gate() -> None:
    """**现役目录必须过得了自己的门禁** —— 否则门禁是给别人的。"""
    result = run_caliber_gate(CATALOG)
    assert result.passed, result.detail
    assert {c["id"] for c in result.checks} == set(CALIBER_CHECK_IDS)


def test_a_missing_catalog_fails_the_gate() -> None:
    """**门禁跑不起来 = 不过**，不是「跳过」。"""
    result = run_caliber_gate("/nonexistent/metrics-v1.yaml")
    assert result.passed is False
    assert "不存在" in result.detail


def test_a_broken_catalog_fails_the_gate() -> None:
    """**目录坏了门禁要过不了**，而不是抛异常让调用方自己猜。"""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        broken = Path(tmp) / "metrics-v1.yaml"
        broken.write_text("this: is: not: valid: yaml", encoding="utf-8")
        result = run_caliber_gate(broken)
    assert result.passed is False
    assert "加载失败" in result.detail


def test_a_change_log_missing_a_required_field_fails_the_gate(catalog_copy) -> None:
    """**缺审批字段 → 门禁不过。**"""
    import yaml

    raw = yaml.safe_load(catalog_copy.read_text(encoding="utf-8"))
    raw["metrics"]["M02"]["versions"][1]["change_log"][0].pop("approved_by")
    catalog_copy.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    result = run_caliber_gate(catalog_copy)
    assert result.passed is False
    failing = [c for c in result.checks if not c["passed"]]
    assert any(c["id"] == "caliber-strict-change-log" for c in failing)


def test_an_overlapping_version_range_fails_the_gate(catalog_copy) -> None:
    """**区间重叠 → 门禁不过。**"""
    import yaml

    raw = yaml.safe_load(catalog_copy.read_text(encoding="utf-8"))
    # 1.0.0 原本到 2026-01-31 —— 把它拖到 2026-06-30 就和 2.0.0 重叠了
    raw["metrics"]["M02"]["versions"][0]["valid_to"] = "2026-06-30"
    catalog_copy.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    result = run_caliber_gate(catalog_copy)
    assert result.passed is False
    failing = [c for c in result.checks if not c["passed"]]
    assert any(c["id"] == "caliber-no-overlap" for c in failing)


def test_a_missing_change_reason_fails_the_gate(catalog_copy) -> None:
    """**变更原因缺失 → 门禁不过**（变更原因展示的前提）。"""
    import yaml

    raw = yaml.safe_load(catalog_copy.read_text(encoding="utf-8"))
    raw["metrics"]["M02"]["versions"][1]["change_log"][0]["reason"] = ""
    catalog_copy.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    result = run_caliber_gate(catalog_copy)
    assert result.passed is False


def test_the_evaluation_cannot_be_forced_to_pass(catalog_copy) -> None:
    """**调用方传 passed=True 也绕不过门禁。**

    激活服务自己会跑门禁 —— 评测结论不再只是一��外部传进来的布尔值。
    """
    import yaml

    from aiyykf.analysis.caliber_governance import (
        CaliberChangeRequest,
        CaliberReleaseService,
    )
    from aiyykf.core.identity import Identity

    # 先把目录搞坏：给 M02 的 2.0.0 加一个缺审批字段的变更
    raw = yaml.safe_load(catalog_copy.read_text(encoding="utf-8"))
    raw["metrics"]["M02"]["versions"][1]["change_log"][0].pop("approved_by")
    catalog_copy.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )

    service = CaliberReleaseService(catalog_path=catalog_copy)
    admin = Identity(
        user_id="permission_admin",
        capabilities=frozenset({"publish_config"}),
        data_scopes=frozenset({"CN-ALL"}),
    )
    candidate = service.propose(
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
        identity=admin,
    )
    # 调用方说「过了」，但门禁自己跑不过
    verdict = service.evaluate(candidate.request.request_id, passed=True, detail="调用方说过了")
    assert verdict.evaluation_passed is False
    assert verdict.state == "rejected"

    with pytest.raises(Exception) as exc:
        service.activate(candidate.request.request_id, identity=admin)
    assert getattr(exc.value, "code", "") == "EVALUATION_NOT_PASSED"
