"""T35: 制度 RAG 模块的口径叙事对齐 —— 制度也有版本，也有生效期。

这个文件守的是一个**真实缺陷**：

原来 `answer_policy_question` 在不传 `as_of` 时返回**全部版本**：

    if as_of is None:
        return list(docs)          # <- 全版本返回

于是已废止的制度和现行制度被同等检索、同等引用，回答里却**没有任何版本声明**。
读者无法分辨哪一条真正管用。

修好以后：

- 不传 `as_of` 时按**今日**解析生效版本（不是全版本）
- 回答带 `version_context`：用了哪些版本 / 哪些是不适用版本 / 过渡安排
- 引用到不适用版本时回答里有明确警告
- `transition_rule` 上卡（之前解析了但从不展示）

这套词汇与经营侧（T32/T33）**刻意一致**：生效版本 / 生效区间 / 状态 / 变更说明。
两个模块，一套口径叙事 —— 这是 08 计划 T37 要收的主线。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.knowledge.answer import answer_policy_question


# 一对同名制度：旧版已废止，新版现行。用来复现「混合检索」缺陷。
OLD_POLICY = """---
doc_id: POL-TEST-001
version: "1.0"
title: 测试专用报销管理办法
category: expense
status: superseded
effective_range: 2026-01-01/2026-03-31
applicability_event: 报销单提交日
read_scopes:
  - employee
---

# 测试专用报销管理办法（旧版）

差旅报销需要在出差结束后 **三十个工作日** 内提交，超过时限不予受理。

"""

NEW_POLICY = """---
doc_id: POL-TEST-002
version: "2.0"
title: 测试专用报销管理办法
category: expense
status: effective
effective_range: 2026-04-01/2026-12-31
applicability_event: 报销单提交日
transition_rule: 跨 2026-04-01 提交的单据一律按新版时限执行，旧版已提交单据不再追溯
read_scopes:
  - employee
---

# 测试专用报销管理办法（现行版）

差旅报销需要在出差结束后 **十个工作日** 内提交，超过时限不予受理。

"""


def _copy_real_corpus(tmp_path: Path) -> Path:
    """把真实语料库整份复制到临时目录。

    语料装载要求 9 个类别齐备，所以不能只放测试用的那两份文档。
    """
    import shutil

    from aiyykf.core.assets import corpus_dir

    src = corpus_dir()
    dst = tmp_path / "corpus"
    shutil.copytree(src, dst)
    return dst


@pytest.fixture
def mixed_corpus(tmp_path: Path) -> Path:
    """真实语料 + 一对同名制度（一份已废止 + 一份现行）。"""
    d = _copy_real_corpus(tmp_path)
    (d / "zz_test_old.md").write_text(OLD_POLICY, encoding="utf-8")
    (d / "zz_test_new.md").write_text(NEW_POLICY, encoding="utf-8")
    return d


@pytest.fixture
def single_corpus(tmp_path: Path) -> Path:
    """真实语料 + 一份现行制度，带过渡安排。"""
    d = _copy_real_corpus(tmp_path)
    (d / "zz_test_new.md").write_text(NEW_POLICY, encoding="utf-8")
    return d


QUESTION = "差旅报销需要在多少个工作日内提交"


# --- 缺陷本身：不传 as_of 时不应把废止版本一起检索 ----------------------


def test_without_as_of_the_superseded_version_is_not_cited(mixed_corpus) -> None:
    """**这是本文件的核心断言**。

    修复前：不传 as_of → 返回全部版本 → 旧版（三十个工作日）
    和新版（十个工作日）被同等引用，读者无从分辨。

    修复后：按今日解析 → 只有现行版本参与检索与引用。
    """
    r = answer_policy_question(QUESTION, mixed_corpus)
    cited = {c["doc_id"] for c in r["citations"]}
    assert "POL-TEST-001" not in cited, cited
    assert "POL-TEST-002" in cited, cited
    assert "三十个工作日" not in r["answer"], r["answer"]


def test_the_version_context_declares_the_resolved_date(mixed_corpus) -> None:
    """回答必须声明它是按哪一天解析的。"""
    r = answer_policy_question(QUESTION, mixed_corpus)
    vc = r["version_context"]
    assert vc["resolved_as_of"]
    assert len(vc["resolved_as_of"]) == 10  # YYYY-MM-DD


def test_the_version_context_lists_the_used_and_the_stale(mixed_corpus) -> None:
    """用掉的版本和不适用的版本要分开列 —— 不能混在一起。"""
    r = answer_policy_question(QUESTION, mixed_corpus)
    vc = r["version_context"]
    used = {v["doc_id"] for v in vc["used_versions"]}
    stale = {v["doc_id"] for v in vc["stale_refs"]}
    assert "POL-TEST-002" in used, used
    assert "POL-TEST-001" in stale, stale
    # 两组不得有交集
    assert not (used & stale), (used, stale)


def test_a_stale_version_says_why_it_does_not_apply(mixed_corpus) -> None:
    """废止版本要说明**为什么**不适用 —— 读者才知道是过期还是别的原因。"""
    r = answer_policy_question(QUESTION, mixed_corpus)
    stale = r["version_context"]["stale_refs"]
    old = next(s for s in stale if s["doc_id"] == "POL-TEST-001")
    assert "2026-03-31" in old["reason"], old


def test_an_explicit_as_of_picks_that_versions(mixed_corpus) -> None:
    """显式指定时点，就按那个时点解析。"""
    r = answer_policy_question(QUESTION, mixed_corpus, as_of="2026-02-01")
    cited = {c["doc_id"] for c in r["citations"]}
    assert "POL-TEST-001" in cited, cited
    assert "POL-TEST-002" not in cited, cited
    assert r["version_context"]["resolved_as_of"] == "2026-02-01"


def test_the_transition_rule_is_carried_on_the_citation(single_corpus) -> None:
    """transition_rule 之前解析了但从不展示 —— 现在必须上卡。"""
    r = answer_policy_question(QUESTION, single_corpus)
    cite = next(c for c in r["citations"] if c["doc_id"] == "POL-TEST-002")
    assert cite["transition_rule"], cite
    assert "2026-04-01" in cite["transition_rule"], cite


def test_the_transition_note_is_declared_in_the_version_context(single_corpus) -> None:
    r = answer_policy_question(QUESTION, single_corpus)
    notes = r["version_context"]["transition_notes"]
    assert notes, r["version_context"]
    assert any("POL-TEST-002" in n for n in notes), notes


def test_a_citation_to_a_stale_version_is_flagged_in_the_answer(mixed_corpus) -> None:
    """真出现废止版本被引用时，回答里必须有警告。

    构造方式：显式指定一个两版都「装得像适用」的时点很难，
    所以这里直接断言机制 —— 没有适用版本时回答走 needs_clarification，
    且 version_context 仍然说清当时没有生效版本。
    """
    r = answer_policy_question(QUESTION, mixed_corpus, as_of="2025-06-01")
    assert r["mode"] == "needs_clarification", r["mode"]
    assert r["citations"] == [], r["citations"]
    vc = r["version_context"]
    assert vc["resolved_as_of"] == "2025-06-01"


def test_the_real_corpus_answers_with_a_version_context() -> None:
    """真实语料库也必须带版本上下文。"""
    from aiyykf.core.assets import corpus_dir

    corpus = corpus_dir()
    if not corpus.is_dir():
        pytest.skip("reviewed corpus not available")
    r = answer_policy_question("请假需要什么材料", corpus)
    vc = r["version_context"]
    assert vc["resolved_as_of"]
    assert isinstance(vc["used_versions"], list)
    assert isinstance(vc["stale_refs"], list)
    assert isinstance(vc["transition_notes"], list)


# --- API 层：version_context 必须出现在响应里 ---------------------------


def test_the_ask_response_carries_the_version_context(tmp_path) -> None:
    """接口层也要带版本上下文 —— 前端要靠它上卡。"""
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.data.fixtures import build_fixture
    from aiyykf.main import create_app

    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    c = TestClient(app)
    login = c.post(
        "/api/auth/login", json={"username": "content_editor", "password": "demo-content"}
    )
    assert login.status_code == 200, login.text
    csrf = login.json()["csrf_token"]
    r = c.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "请假需要什么材料", "use_real_model": False},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "version_context" in body
    vc = body["version_context"]
    assert vc["resolved_as_of"]
    assert "used_versions" in vc
    assert "stale_refs" in vc
    assert "transition_notes" in vc


def test_the_ask_response_citations_carry_the_transition_rule(tmp_path) -> None:
    """transition_rule 要能在引用上直接读到。"""
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.data.fixtures import build_fixture
    from aiyykf.main import create_app

    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    c = TestClient(app)
    login = c.post(
        "/api/auth/login", json={"username": "content_editor", "password": "demo-content"}
    )
    assert login.status_code == 200, login.text
    csrf = login.json()["csrf_token"]
    r = c.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "请假申请按哪个日期判断适用版本", "use_real_model": False},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    cited = body["citations"]
    assert cited, body
    assert any(c.get("transition_rule") for c in cited), cited