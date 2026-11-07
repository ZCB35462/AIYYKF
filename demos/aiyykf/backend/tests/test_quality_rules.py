"""T42: 数据标准与质量规则库 —— 把"一个校验函数"变成可审计的规则体系。

改造前：data/validators.py 是一堆硬编码 if，没有编号、没有归类、没有理由。
改造后：assets/standards/data-standards-v1.yaml 定义规则（编号/级别/理由），
validators.py 按规则驱动执行，报告按编号分组并给出质量分。

本文件的验收锚点：

- 规则库可加载，每条规则有 code/category/severity/rationale/expression
- 构造违反 QR-REF-001 的数据集 -> 激活被拒，且报告指出规则编号
- 质量报告含分级统计与总分
- 既有校验行为不回归（6 条不变量仍全部生效）
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.data.quality import load_quality_rules, severity_weight
from aiyykf.data.validators import validate_dataset, validate_dataset_detailed


@pytest.fixture
def library():
    return load_quality_rules()


@pytest.fixture
def clean_db(tmp_path: Path) -> Path:
    """A freshly generated, valid retail dataset."""
    manifest = generate(
        GeneratorConfig(seed=42, template_version="retail-demo-v1"), tmp_path
    )
    return manifest.database_path


# --- 规则库本身 -----------------------------------------------------------


def test_the_rule_library_loads() -> None:
    lib = load_quality_rules()
    assert lib.version
    assert len(lib.standards) >= 5
    assert len(lib.rules) >= 8


def test_every_rule_has_the_full_governance_metadata(library) -> None:
    """规则没有编号就没法引用，没有理由就没法审计。"""
    for code, rule in library.rules.items():
        assert rule.code == code
        assert rule.name, code
        assert rule.category, code
        assert rule.severity in ("blocker", "warning", "info"), code
        assert rule.expression, code
        assert rule.rationale, code
        assert rule.on_fail in ("block_activation", "report_only"), code


def test_the_rule_codes_follow_the_naming_convention(library) -> None:
    for code in library.rules:
        assert code.startswith("QR-"), code
        assert len(code.split("-")) == 3, code
    for code in library.standards:
        assert code.startswith("STD-"), code


def test_the_rule_codes_are_unique() -> None:
    """编号重复会让报告指向错误的规则 —— 这是规则库最致命的缺陷。"""
    lib = load_quality_rules()
    all_codes = list(lib.rules) + list(lib.standards)
    assert len(all_codes) == len(set(all_codes))


def test_every_standard_has_a_rule_and_a_rationale(library) -> None:
    for code, std in library.standards.items():
        assert std.name, code
        assert std.rule, code
        assert std.applies_to, code
        assert std.rationale, code


def test_blocker_rules_are_the_ones_that_block(library) -> None:
    for rule in library.rules.values():
        if rule.severity == "blocker":
            assert rule.blocks_activation, rule.code


def test_the_severity_weight_ordering_is_correct() -> None:
    assert severity_weight("blocker") > severity_weight("warning")
    assert severity_weight("warning") > severity_weight("info")


# --- 校验行为（不回归） ---------------------------------------------------


def test_a_clean_dataset_passes_all_blocker_rules(clean_db: Path) -> None:
    """干净数据集没有 blocker 级发现 —— 这才是"通过"的定义。

    info 级发现（维度占位率）不算失败：线上订单天然没有门店，
    占位率高是正常的，但仍然要能被看见。
    """
    report = validate_dataset_detailed(clean_db)
    assert report.ok is True
    assert report.blocking_codes() == []
    assert not [f for f in report.findings if f.severity == "blocker"]
    assert report.score() >= 95


def test_a_clean_dataset_still_reports_informational_findings(clean_db: Path) -> None:
    """"通过"不等于"没话说" —— info 级观察项照样要进报告。"""
    report = validate_dataset_detailed(clean_db)
    infos = [f for f in report.findings if f.severity == "info"]
    assert all(f.code.startswith("QR-") for f in infos)


def test_the_score_is_100_when_nothing_is_found(tmp_path: Path) -> None:
    """空库（没有表可查）时评分是满分，不是 0。"""
    empty = tmp_path / "empty.sqlite"
    sqlite3.connect(empty).close()
    report = validate_dataset_detailed(empty)
    assert report.findings == []
    assert report.score() == 100


def test_the_legacy_validate_dataset_entry_point_still_works(clean_db: Path) -> None:
    """旧调用方拿到的还是 QualityReport(ok, issues) —— 不回归。"""
    report = validate_dataset(clean_db)
    assert report.ok is True
    assert isinstance(report.issues, list)


def test_the_orphan_refund_rule_catches_a_violation(clean_db: Path) -> None:
    """QR-REF-001：孤儿退款。"""
    conn = sqlite3.connect(clean_db)
    conn.execute(
        """
        INSERT INTO cash_events
          (event_id, event_type, amount_cent, occurred_at, source_ref,
           region_code, channel, branch_code, store_code, sku_code)
        VALUES
          ('BAD-ORPHAN', 'refund', 100, '2026-02-01T10:00:00',
           'NO-SUCH-PAYMENT', 'CN-EAST', 'online', 'SH', 'SH01', 'S01')
        """
    )
    conn.commit()
    conn.close()

    report = validate_dataset_detailed(clean_db)
    assert report.ok is False
    assert "QR-REF-001" in report.blocking_codes()
    finding = next(f for f in report.findings if f.code == "QR-REF-001")
    assert finding.severity == "blocker"
    assert finding.rationale
    assert "BAD-ORPHAN" in finding.detail


def test_the_over_refund_rule_catches_a_violation(clean_db: Path) -> None:
    """QR-AMT-002：超额退款。"""
    conn = sqlite3.connect(clean_db)
    conn.execute(
        """
        INSERT INTO cash_events
          (event_id, event_type, amount_cent, occurred_at, source_ref,
           region_code, channel, branch_code, store_code, sku_code)
        VALUES
          ('BAD-OVER', 'payment', 100, '2026-02-01T10:00:00',
           'OVER-REF', 'CN-EAST', 'online', 'SH', 'SH01', 'S01')
        """
    )
    conn.execute(
        """
        INSERT INTO cash_events
          (event_id, event_type, amount_cent, occurred_at, source_ref,
           region_code, channel, branch_code, store_code, sku_code)
        VALUES
          ('BAD-OVER-2', 'refund', 500, '2026-02-02T10:00:00',
           'OVER-REF', 'CN-EAST', 'online', 'SH', 'SH01', 'S01')
        """
    )
    conn.commit()
    conn.close()

    report = validate_dataset_detailed(clean_db)
    assert "QR-AMT-002" in report.blocking_codes()


def test_the_duplicate_inventory_rule_catches_a_violation(clean_db: Path) -> None:
    """QR-DUP-003：重复库存事件。"""
    conn = sqlite3.connect(clean_db)
    for eid in ("DUP-1", "DUP-2"):
        conn.execute(
            """
            INSERT INTO inventory_events
              (event_id, event_type, sku_id, location_id, qty, occurred_at,
               source_ref, region_code)
            VALUES (?, 'receipt', 'S01', 'SH01', 5,
                    '2026-02-01T10:00:00', 'DUP-REF', 'CN-EAST')
            """,
            (eid,),
        )
    conn.commit()
    conn.close()

    report = validate_dataset_detailed(clean_db)
    assert "QR-DUP-003" in report.blocking_codes()


def test_the_duplicate_cash_rule_catches_a_violation(clean_db: Path) -> None:
    """QR-DUP-004：重复现金事件。"""
    conn = sqlite3.connect(clean_db)
    for eid in ("DUPC-1", "DUPC-2"):
        conn.execute(
            """
            INSERT INTO cash_events
              (event_id, event_type, amount_cent, occurred_at, source_ref,
               region_code, channel, branch_code, store_code, sku_code)
            VALUES (?, 'payment', 777, '2026-02-01T10:00:00',
                    'DUPC-REF', 'CN-EAST', 'online', 'SH', 'SH01', 'S01')
            """,
            (eid,),
        )
    conn.commit()
    conn.close()

    report = validate_dataset_detailed(clean_db)
    assert "QR-DUP-004" in report.blocking_codes()


def test_the_transfer_balance_rule_still_blocks(clean_db: Path) -> None:
    """QR-TRF-006 保持 blocker —— 旧行为是阻断，不能降级成回归。"""
    conn = sqlite3.connect(clean_db)
    conn.execute(
        """
        INSERT INTO inventory_events
          (event_id, event_type, sku_id, location_id, qty, occurred_at,
           source_ref, region_code)
        VALUES ('BAD-TRF-IN', 'transfer_in', 'S01', 'SH01', 100,
                '2026-02-01T10:00:00', 'TRF-REF', 'CN-EAST')
        """
    )
    conn.commit()
    conn.close()

    report = validate_dataset_detailed(clean_db)
    assert "QR-TRF-006" in report.blocking_codes()


# --- 报告与评分 -----------------------------------------------------------


def test_the_report_carries_severity_counts_and_a_score(clean_db: Path) -> None:
    report = validate_dataset_detailed(clean_db)
    counts = report.severity_counts()
    assert set(counts) == {"blocker", "warning", "info"}
    assert counts["blocker"] == 0
    assert 0 <= report.score() <= 100


def test_a_blocker_lowers_the_score_below_100(clean_db: Path) -> None:
    conn = sqlite3.connect(clean_db)
    conn.execute(
        """
        INSERT INTO cash_events
          (event_id, event_type, amount_cent, occurred_at, source_ref,
           region_code, channel, branch_code, store_code, sku_code)
        VALUES
          ('BAD-SCORE', 'refund', 100, '2026-02-01T10:00:00',
           'NO-SUCH-PAYMENT-2', 'CN-EAST', 'online', 'SH', 'SH01', 'S01')
        """
    )
    conn.commit()
    conn.close()

    report = validate_dataset_detailed(clean_db)
    assert report.score() < 100


def test_the_report_groups_findings_by_rule_code(clean_db: Path) -> None:
    report = validate_dataset_detailed(clean_db)
    grouped = report.by_code()
    for code, finding in grouped.items():
        assert finding.code == code


def test_the_issues_list_carries_the_rule_code(clean_db: Path) -> None:
    """报告里每条问题都要带编号，否则无法定位到规则。"""
    conn = sqlite3.connect(clean_db)
    conn.execute(
        """
        INSERT INTO cash_events
          (event_id, event_type, amount_cent, occurred_at, source_ref,
           region_code, channel, branch_code, store_code, sku_code)
        VALUES
          ('BAD-CODE', 'refund', 100, '2026-02-01T10:00:00',
           'NO-SUCH-PAYMENT-3', 'CN-EAST', 'online', 'SH', 'SH01', 'S01')
        """
    )
    conn.commit()
    conn.close()

    report = validate_dataset_detailed(clean_db)
    assert report.issues
    for issue in report.issues:
        assert issue.startswith("["), issue
        assert "]" in issue


# --- 规则库缺失时优雅降级 -----------------------------------------------


def test_a_missing_rule_file_degrades_to_an_empty_library(tmp_path: Path) -> None:
    """部署里只带了目录没带规则库时，校验不能崩 —— 降级为空库。"""
    lib = load_quality_rules(tmp_path / "does-not-exist.yaml")
    assert lib.rules == {}
    assert lib.standards == {}
# --- 激活门禁 -------------------------------------------------------------


def _admin_client(tmp_path: Path):
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.main import create_app

    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    client = TestClient(app)
    login = client.post(
        "/api/auth/login",
        json={"username": "permission_admin", "password": "demo-admin"},
    )
    assert login.status_code == 200, login.text
    return client, login.json()["csrf_token"]


def test_activation_is_rejected_with_the_rule_code(tmp_path: Path) -> None:
    """构造违反 QR-REF-001 的数据集 -> 激活被拒，且报告指出规则编号。

    这是 T42 最核心的验收点：门禁不是一句"校验失败"，
    而是"QR-REF-001 孤儿退款会让净收款虚高"。
    """
    client, csrf = _admin_client(tmp_path)

    candidate = tmp_path / "var" / "bad-dataset"
    candidate.mkdir(parents=True, exist_ok=True)
    manifest = generate(
        GeneratorConfig(seed=42, template_version="retail-demo-v1"), candidate
    )
    conn = sqlite3.connect(manifest.database_path)
    conn.execute(
        """
        INSERT INTO cash_events
          (event_id, event_type, amount_cent, occurred_at, source_ref,
           region_code, channel, branch_code, store_code, sku_code)
        VALUES
          ('BAD-ORPHAN', 'refund', 100, '2026-02-01T10:00:00',
           'NO-SUCH-PAYMENT', 'CN-EAST', 'online', 'SH', 'SH01', 'S01')
        """
    )
    conn.commit()
    conn.close()

    r = client.post(
        "/api/admin/datasets/activate",
        headers={"X-CSRF-Token": csrf},
        json={"dataset_id": "bad-dataset"},
    )
    assert r.status_code == 400, r.text
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_FAILED"
    details = err["safe_details"]
    assert "QR-REF-001" in details["blocking_codes"]
    assert details["blocking_rules"]
    rule = details["blocking_rules"][0]
    assert rule["code"] == "QR-REF-001"
    assert rule["severity"] == "blocker"
    assert rule["rationale"]
    # 拒绝理由必须带规则编号，不能只是一句"校验失败"
    assert "QR-REF-001" in err["message"] or "QR-REF-001" in str(details["issues"])
    assert details["score"] < 100


def test_the_validation_report_file_is_grouped_by_rule(tmp_path: Path) -> None:
    """生成任务写出的 validation.json 按规则编号分组，带质量分。"""
    import json
    import time

    client, csrf = _admin_client(tmp_path)

    r = client.post(
        "/api/admin/datasets/jobs",
        headers={"X-CSRF-Token": csrf},
        json={"request_id": "q1", "dataset_name": "good-dataset", "seed": 7},
    )
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]

    state = "unknown"
    for _ in range(200):
        j = client.get(f"/api/admin/datasets/jobs/{job_id}")
        assert j.status_code == 200, j.text
        state = j.json()["state"]
        if state in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.2)
    assert state == "succeeded", j.text

    report_path = tmp_path / "var" / "good-dataset" / "validation.json"
    assert report_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert "score" in report
    assert "severity_counts" in report
    assert "blocking_codes" in report
    assert isinstance(report["rules"], list)
