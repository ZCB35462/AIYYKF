"""eval-bank: JSON schema, bank sizes, holdout hash consistency, no plaintext."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from aiyykf.improvement.evaluation_runner import EvalCase, load_cases, load_holdout_hashes

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"

HEX64 = re.compile(r"^[0-9a-f]{64}$")

DEV_MIN = 40
HOLDOUT_MIN = 20
RAG_MIN = 36

# plan-05 ChatBI focus: M01–M06 + period / scope / grain rules
DEV_RULE_TAGS = ("period", "scope", "grain")

# reviewed-corpus 9 categories (doc_id suffix families)
RAG_DOC_IDS = {
    "POL-AFTER-008",
    "POL-ATTEND-003",
    "POL-COMPANY-001",
    "POL-DATA-009",
    "POL-EXPENSE-004",
    "POL-LEAVE-002",
    "POL-PROC-005",
    "POL-SALES-007",
    "POL-WH-006",
}

REQUIRED_CASE_KEYS = {"case_id", "question", "expect_reject", "task_type", "tags"}


def _load_raw(name: str) -> dict[str, Any]:
    data = json.loads((EVAL_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{name} must be a JSON object"
    return data


def _assert_suite_shape(name: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    assert data.get("suite_id"), f"{name} missing suite_id"
    assert data.get("description"), f"{name} missing description"
    cases = data.get("cases")
    assert isinstance(cases, list) and cases, f"{name} cases must be a non-empty list"
    for c in cases:
        assert isinstance(c, dict), f"{name} case must be object"
        missing = REQUIRED_CASE_KEYS - set(c)
        assert not missing, f"{name} {c.get('case_id')} missing {missing}"
        assert isinstance(c["case_id"], str) and c["case_id"]
        assert isinstance(c["question"], str) and c["question"].strip()
        assert isinstance(c["expect_reject"], bool)
        assert isinstance(c["task_type"], str) and c["task_type"]
        assert isinstance(c["tags"], list) and all(isinstance(t, str) and t for t in c["tags"])
    ids = [c["case_id"] for c in cases]
    assert len(ids) == len(set(ids)), f"{name} duplicate case_id"
    return cases


# --- schema ---------------------------------------------------------------


def test_dev_cases_json_schema() -> None:
    data = _load_raw("dev_cases.json")
    cases = _assert_suite_shape("dev_cases.json", data)
    for c in cases:
        if c["expect_reject"]:
            assert c.get("expected") is None, f"{c['case_id']} reject must not carry expected"
        else:
            assert isinstance(c.get("expected"), str) and c["expected"].strip(), (
                f"{c['case_id']} non-reject needs expected"
            )


def test_holdout_cases_json_schema() -> None:
    data = _load_raw("holdout_cases.json")
    cases = _assert_suite_shape("holdout_cases.json", data)
    for c in cases:
        # holdout never carries plaintext expected answers
        assert c.get("expected") in (None, ""), f"{c['case_id']} must not carry expected"


def test_rag_dev_cases_json_schema() -> None:
    data = _load_raw("rag_dev_cases.json")
    cases = _assert_suite_shape("rag_dev_cases.json", data)
    for c in cases:
        if c["expect_reject"]:
            assert c.get("expected_doc_id") in (None, ""), (
                f"{c['case_id']} reject must not carry expected_doc_id"
            )
        else:
            doc = c.get("expected_doc_id")
            assert isinstance(doc, str) and doc.startswith("POL-"), (
                f"{c['case_id']} needs expected_doc_id POL-*"
            )


# --- bank size / focus ----------------------------------------------------


def test_dev_cases_minimum_size_and_metric_focus() -> None:
    data = _load_raw("dev_cases.json")
    cases = data["cases"]
    assert len(cases) >= DEV_MIN, f"dev cases {len(cases)} < {DEV_MIN}"

    covered: set[str] = set()
    rejects = 0
    for c in cases:
        if c["expect_reject"]:
            rejects += 1
        blob = " ".join([c["question"], c["task_type"], *c["tags"]])
        for mid in ("M01", "M02", "M03", "M04", "M05", "M06"):
            if mid in blob:
                covered.add(mid)
    missing = {"M01", "M02", "M03", "M04", "M05", "M06"} - covered
    assert not missing, f"dev cases missing metric focus {sorted(missing)}"
    assert rejects >= 3, "dev bank needs reject cases"


def test_dev_cases_cover_period_scope_grain_rules() -> None:
    data = _load_raw("dev_cases.json")
    cases = data["cases"]
    seen: set[str] = set()
    for c in cases:
        blob = " ".join([c["question"], c["task_type"], *c["tags"]])
        for rule in DEV_RULE_TAGS:
            if rule in blob:
                seen.add(rule)
    missing = set(DEV_RULE_TAGS) - seen
    assert not missing, f"dev cases missing period/scope/grain coverage {sorted(missing)}"


def test_holdout_minimum_size() -> None:
    data = _load_raw("holdout_cases.json")
    assert len(data["cases"]) >= HOLDOUT_MIN, (
        f"holdout cases {len(data['cases'])} < {HOLDOUT_MIN}"
    )


def test_rag_dev_minimum_size() -> None:
    data = _load_raw("rag_dev_cases.json")
    cases = data["cases"]
    assert len(cases) >= RAG_MIN, f"rag cases {len(cases)} < {RAG_MIN}"
    docs = {c.get("expected_doc_id") for c in cases if not c["expect_reject"]}
    assert len(docs) >= 5, "rag bank should cite multiple distinct POL-* docs"
    assert any(c["expect_reject"] for c in cases), "rag bank needs reject cases"


def test_rag_dev_covers_nine_corpus_categories() -> None:
    data = _load_raw("rag_dev_cases.json")
    cited = {
        c["expected_doc_id"]
        for c in data["cases"]
        if not c["expect_reject"] and c.get("expected_doc_id")
    }
    missing = RAG_DOC_IDS - cited
    assert not missing, f"rag bank missing corpus doc coverage {sorted(missing)}"


def test_rag_dev_has_version_and_as_of_cases() -> None:
    data = _load_raw("rag_dev_cases.json")
    versionish = 0
    for c in data["cases"]:
        if c["expect_reject"]:
            continue
        blob = " ".join([c["question"], c["task_type"], *c["tags"]])
        if "version" in blob or "as_of" in blob:
            versionish += 1
    assert versionish >= 4, f"rag bank needs version/as_of cases, got {versionish}"


def test_rag_dev_reject_share() -> None:
    data = _load_raw("rag_dev_cases.json")
    cases = data["cases"]
    rejects = [c for c in cases if c["expect_reject"]]
    assert len(rejects) >= 5, f"rag bank needs quality reject cases, got {len(rejects)}"


# --- holdout: no plaintext + hash consistency -----------------------------


def test_holdout_has_no_plaintext_expected() -> None:
    raw = (EVAL_DIR / "holdout_cases.json").read_text(encoding="utf-8")
    data = json.loads(raw)
    for c in data["cases"]:
        assert not c.get("expected"), f"{c['case_id']} plaintext expected leaked"
    # loaded via EvalCase also stays empty
    for case in load_cases(EVAL_DIR / "holdout_cases.json"):
        assert case.expected is None


def test_holdout_hash_consistency() -> None:
    cases = _load_raw("holdout_cases.json")["cases"]
    hashes = load_holdout_hashes(EVAL_DIR / "holdout_hashes.json")
    assert hashes, "holdout_hashes.json empty"

    by_id = {c["case_id"]: c for c in cases}
    answerable = {c["case_id"] for c in cases if not c["expect_reject"]}
    reject_ids = {c["case_id"] for c in cases if c["expect_reject"]}

    assert set(hashes) == answerable, (
        f"hash keys must equal non-reject case_ids; "
        f"extra={sorted(set(hashes) - answerable)} missing={sorted(answerable - set(hashes))}"
    )
    assert not (set(hashes) & reject_ids), "reject cases must not carry answer hashes"

    for cid, digest in hashes.items():
        assert cid in by_id, f"hash for unknown case {cid}"
        assert isinstance(digest, str) and HEX64.match(digest), f"bad hash for {cid}"


def test_holdout_cases_load_as_eval_cases() -> None:
    dev = load_cases(EVAL_DIR / "dev_cases.json")
    holdout = load_cases(EVAL_DIR / "holdout_cases.json")
    assert len(dev) >= DEV_MIN
    assert len(holdout) >= HOLDOUT_MIN
    # judge isolation contract kept after expansion
    assert all(c.expected is not None for c in dev if not c.expect_reject)
    assert all(c.expected is None for c in holdout)


def test_bank_files_are_utf8_json_objects() -> None:
    for name in ("dev_cases.json", "holdout_cases.json", "holdout_hashes.json", "rag_dev_cases.json"):
        path = EVAL_DIR / name
        assert path.is_file(), name
        data = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict), name
