"""P9-A 上下文策略接线打包：默认零变化、策略各开关、回滚、指纹、非法拒绝。

零变化快照的期望值取自**接线前**的实测输出（2026-11-10，E0 确定性路径，
六问跨两个语料包）—— 改打包逻辑前先冻结现场，改后逐字比对。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.knowledge.answer import answer_policy_question
from aiyykf.knowledge.context_policy import (
    ContextPolicy,
    context_fingerprint,
    publish_context_release,
    rollback_context_release,
    validate_context_policy,
)
from aiyykf.knowledge.corpus import resolve_corpus_dir
from aiyykf.core.runtime_config import RuntimeConfigStore

# 接线前快照（E0 确定性；citations/manifest 为 chunk_id 列表；answer_sha 前 16 位）
# 2026-11-29: five answer hashes change only for corrected overlap notices;
# before/after comparison verified all citation/manifest/mode fields and remaining text unchanged.
#
# 快照更新记录（有意重冻结，不是放宽）：
# * 2026-11-11 触发提交 22250b3（K3 补裁决 + 重建知识包）：企业包 100 篇正文
#   重写（市内交通单日上限收敛 ¥3000、引用句改 doc_id 等）后，
#   「补卡申请须填写哪些内容？」的 answer_sha 变化（citations/manifest/mode
#   均未变 —— 仅答案内嵌摘录随正文变化）；reviewed-corpus 4 问零变化。
#   差异归因=文档正文变化，**非 policies 行为漂移**（默认值见
#   test_policy_defaults_frozen_against_snapshot_refresh 的钉子）。
# * 2026-12-05 E2E 修复：knowledge.grounding 升 1.1.0，通用摘录尾注从
#   「人事口径」改为「责任部门解释」；五个 answered 快照仅 answer_sha
#   随尾注变化，no_answer 与所有 citations/manifest/mode 不变。
# * 再次重冻结必须附：日期 + 触发提交 + 逐字段差异归因；policies 默认值
#   断言独立钉死 —— 不许用重冻结掩盖行为漂移。
SNAPSHOT = [
    {
        "pack": "reviewed-corpus",
        "q": "2026-02-20 漏卡、2026-03-05 才想起来，还能补吗？",
        "mode": "answered",
        "citations": [
            ["POL-ATTEND-003", "POL-ATTEND-003#5"],
            ["POL-EXPENSE-004", "POL-EXPENSE-004#5"],
            ["POL-WH-006", "POL-WH-006#5"],
            ["POL-ATTEND-003", "POL-ATTEND-003#3"],
            ["POL-LEAVE-002", "POL-LEAVE-002#5"],
        ],
        "manifest": [
            "POL-ATTEND-003#5",
            "POL-EXPENSE-004#5",
            "POL-WH-006#5",
            "POL-ATTEND-003#3",
            "POL-LEAVE-002#5",
        ],
        "answer_sha": "9821ce23af74159f",
    },
    {
        "pack": "reviewed-corpus",
        "q": "退回的商品放哪里？",
        "mode": "answered",
        "citations": [
            ["POL-AFTER-008", "POL-AFTER-008#1"],
            ["POL-AFTER-008", "POL-AFTER-008#4"],
            ["POL-PROC-005", "POL-PROC-005#3"],
            ["POL-WH-006", "POL-WH-006#1"],
            ["POL-EXPENSE-004", "POL-EXPENSE-004#2"],
        ],
        "manifest": [
            "POL-AFTER-008#1",
            "POL-AFTER-008#4",
            "POL-PROC-005#3",
            "POL-WH-006#1",
            "POL-EXPENSE-004#2",
        ],
        "answer_sha": "7adb858221788d89",
    },
    {
        "pack": "reviewed-corpus",
        "q": "补卡每月最多几次？",
        "mode": "answered",
        "citations": [
            ["POL-ATTEND-003", "POL-ATTEND-003#3"],
            ["POL-ATTEND-003", "POL-ATTEND-003#5"],
            ["POL-WH-006", "POL-WH-006#3"],
            ["POL-SALES-007", "POL-SALES-007#3"],
            ["POL-EXPENSE-004", "POL-EXPENSE-004#4"],
        ],
        "manifest": [
            "POL-ATTEND-003#3",
            "POL-ATTEND-003#5",
            "POL-WH-006#3",
            "POL-SALES-007#3",
            "POL-EXPENSE-004#4",
        ],
        "answer_sha": "7ebe8f795fae9d94",
    },
    {
        "pack": "reviewed-corpus",
        "q": "请病假连续两天需要什么材料？",
        "mode": "answered",
        "citations": [
            ["POL-LEAVE-002", "POL-LEAVE-002#4"],
            ["POL-LEAVE-002", "POL-LEAVE-002#2"],
            ["POL-PROC-005", "POL-PROC-005#4"],
            ["POL-EXPENSE-004", "POL-EXPENSE-004#4"],
            ["POL-EXPENSE-004", "POL-EXPENSE-004#1"],
        ],
        "manifest": [
            "POL-LEAVE-002#4",
            "POL-LEAVE-002#2",
            "POL-PROC-005#4",
            "POL-EXPENSE-004#4",
            "POL-EXPENSE-004#1",
        ],
        "answer_sha": "00da03bcc56ffd97",
    },
    {
        "pack": "enterprise-demo",
        "q": "补卡申请须填写哪些内容？",
        "mode": "answered",
        "citations": [
            ["ZSK-TRN-072", "ZSK-TRN-072#0"],
            ["ZSK-HR-002", "ZSK-HR-002#7"],
            ["ZSK-ADM-040", "ZSK-ADM-040#5"],
            ["ZSK-ADM-037", "ZSK-ADM-037#5"],
            ["ZSK-FIN-017", "ZSK-FIN-017#3"],
        ],
        "manifest": [
            "ZSK-TRN-072#0",
            "ZSK-HR-002#7",
            "ZSK-ADM-040#5",
            "ZSK-ADM-037#5",
            "ZSK-FIN-017#3",
        ],
        # 2026-11-11（22250b3 K3）重冻结：企业包正文重写后答案内嵌摘录变化，
        # citations/manifest/mode 与旧值逐项一致（差异仅 answer_sha）。
        "answer_sha": "aca13704321d600f",
    },
    {
        "pack": "enterprise-demo",
        "q": "停车位怎么分配？",
        "mode": "no_answer",
        "citations": [],
        "manifest": [
            "ZSK-ADM-038#5",
            "ZSK-ONB-097#4",
            "ZSK-SAL-080#0",
            "ZSK-HR-004#7",
            "ZSK-ONB-098#4",
        ],
        "answer_sha": "b26c2b6a28d997a9",
    },
]


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="t-p9a",
            capabilities=frozenset({"run_analysis", "ask_documents"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset({"*"}),
        ),
        release_id=None,
        trace_id="t-p9a",
        budget=Budget(),
    )


def _ask(q: str, monkeypatch: pytest.MonkeyPatch, pack: str, **kw):
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", pack)
    return answer_policy_question(q, resolve_corpus_dir(), _ctx(), **kw)


def test_policy_defaults_frozen_against_snapshot_refresh() -> None:
    """0) policies 默认值冻结钉 —— 重冻结快照不许掩盖行为漂移。

    默认值必须恒等于打包接线日（P9-A）的现状描述；本断言与快照解耦：
    即使快照因语料/正文变化重冻结，这里改一个数字都会亮。
    """
    policy = ContextPolicy()
    assert policy.as_dict() == {
        "layers": ["retrieved", "history", "constraints"],
        "token_budget": 3800,
        "dedupe": False,
        "per_doc_cap": 2,
    }
    assert context_fingerprint(policy) == context_fingerprint(ContextPolicy())


def test_default_policy_zero_change_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """1) 无发布 = 接线前逐字快照（六问跨两包，citations/manifest/答案哈希全等）。"""
    import hashlib

    for case in SNAPSHOT:
        r = _ask(case["q"], monkeypatch, case["pack"])
        got_citations = [[c.get("doc_id"), c.get("chunk_id")] for c in r.get("citations") or []]
        got_manifest = [m.get("chunk_id") for m in r.get("context_manifest") or []]
        got_sha = hashlib.sha256((r.get("answer") or "").encode()).hexdigest()[:16]
        assert r.get("mode") == case["mode"], case["q"]
        assert got_citations == case["citations"], case["q"]
        assert got_manifest == case["manifest"], case["q"]
        assert got_sha == case["answer_sha"], case["q"]
        assert r.get("limitations") == [], case["q"]


def _store(tmp_path: Path) -> RuntimeConfigStore:
    return RuntimeConfigStore(db_path=tmp_path / "app.sqlite")


def test_per_doc_cap_release_limits_window(tmp_path, monkeypatch) -> None:
    """2) per_doc_cap=1 发布后：每文档最多 1 块进窗口。"""
    store = _store(tmp_path)
    publish_context_release(store, {"per_doc_cap": 1}, release_id="r1", released_by="t")
    r = _ask("请病假连续两天需要什么材料？", monkeypatch, "reviewed-corpus", context_runtime=store)
    docs = [m.get("doc_id") for m in r.get("context_manifest") or []]
    assert docs and len(docs) == len(set(docs)), docs
    assert r["context_policy"]["source"] == "release"


def test_token_budget_truncation_writes_limitations(tmp_path, monkeypatch) -> None:
    """3) token_budget 截断：limitations 记原因 + 丢弃块数。"""
    store = _store(tmp_path)
    publish_context_release(store, {"token_budget": 200}, release_id="r1", released_by="t")
    r = _ask("请病假连续两天需要什么材料？", monkeypatch, "reviewed-corpus", context_runtime=store)
    trunc = [x for x in r.get("limitations") or [] if x.get("reason") == "token_budget"]
    assert trunc and trunc[0]["dropped_blocks"] >= 1, r.get("limitations")
    assert len(r.get("context_manifest") or []) < 5


def _write_dup_corpus(root: Path) -> Path:
    """两份文档正文逐字相同（真实重复块场景）。"""
    corpus = root / "dup-corpus"
    corpus.mkdir(parents=True, exist_ok=True)
    body = "补卡申请须填写缺失日期、缺失时段、原因说明与证明材料。" * 3
    for doc_id, title in (("DUP-A", "重复制度甲"), ("DUP-B", "重复制度乙")):
        (corpus / f"{doc_id}.md").write_text(
            "---\n"
            f"doc_id: {doc_id}\nversion: 1.0\ntitle: {title}\ncategory: 测试分类\n"
            "status: active\neffective_range: 2024-01-01/\n"
            "applicability_event: 考勤事项\nread_scopes:\n- employee\n---\n"
            + body
            + "\n",
            encoding="utf-8",
        )
    return corpus


def test_dedupe_drops_duplicate_content_blocks(tmp_path, monkeypatch) -> None:
    """4) dedupe 开启：跨文档逐字相同的块只留排名最高的一块并记 limitations。

    （原钉子误用 rag-dev-017 的 ATTEND#5/#3 —— 其 content_hash 是**文档级**
    哈希，两块正文并不相同；真实重复块用合成语料构造。）
    """
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "reviewed-corpus")
    corpus = _write_dup_corpus(tmp_path)
    store = _store(tmp_path)
    publish_context_release(store, {"dedupe": True}, release_id="r1", released_by="t")
    r = answer_policy_question("补卡申请须填写什么？", corpus, _ctx(), context_runtime=store)
    texts = [m.get("text") for m in r.get("context_manifest") or []]
    assert texts and len(texts) == len(set(texts))
    dup = [x for x in r.get("limitations") or [] if x.get("reason") == "dedupe"]
    assert dup and dup[0]["dropped_blocks"] >= 1


class _CaptureGateway:
    is_stub = False
    execution_kind = "test-double"

    def __init__(self) -> None:
        self.messages: list = []

    def respond(self, messages, tool_schemas=None, *, deadline=None):
        import types

        self.messages.append(list(messages))
        return types.SimpleNamespace(ok=True, content="测试回答", tool_calls=None)


def test_fewshot_layer_toggle_controls_injection(tmp_path, monkeypatch) -> None:
    """5) layers 关闭 fewshot → 不注入示例；开启 → 注入。"""
    example = {"question": "示例问", "answer": "示例答"}
    for layers, want in ((["retrieved", "history", "constraints"], False), (["retrieved", "fewshot"], True)):
        store = _store(tmp_path / layers[1])
        publish_context_release(
            store, {"layers": layers}, release_id="r1", released_by="t"
        )
        gw = _CaptureGateway()
        _ask(
            "补卡每月最多几次？",
            monkeypatch,
            "reviewed-corpus",
            context_runtime=store,
            model_gateway=gw,
            fewshot_examples=[example],
        )
        flat = json.dumps(gw.messages, ensure_ascii=False)
        assert ("示例问" in flat) is want, layers


def test_rollback_restores_previous_policy(tmp_path, monkeypatch) -> None:
    """6) 回滚恢复上一发布策略（per_doc_cap 生效值随之恢复）。"""
    store = _store(tmp_path)
    publish_context_release(store, {"per_doc_cap": 1}, release_id="r1", released_by="t")
    publish_context_release(store, {"per_doc_cap": 3}, release_id="r2", released_by="t")
    r2 = _ask("请病假连续两天需要什么材料？", monkeypatch, "reviewed-corpus", context_runtime=store)
    rollback_context_release(store)
    r1 = _ask("请病假连续两天需要什么材料？", monkeypatch, "reviewed-corpus", context_runtime=store)
    assert r2["context_policy"]["config"]["per_doc_cap"] == 3
    assert r1["context_policy"]["config"]["per_doc_cap"] == 1
    docs = [m.get("doc_id") for m in r1.get("context_manifest") or []]
    assert len(docs) == len(set(docs))


def test_invalid_policy_rejected_and_active_untouched(tmp_path) -> None:
    """7) 非法策略拒绝：校验抛 ValueError，发布失败不动活动版本。"""
    for bad in ({"token_budget": 5}, {"layers": ["bogus"]}, {"per_doc_cap": 999}, {"dedupe": "yes"}):
        with pytest.raises(ValueError):
            validate_context_policy(bad)
    store = _store(tmp_path)
    publish_context_release(store, {"per_doc_cap": 1}, release_id="r1", released_by="t")
    with pytest.raises(ValueError):
        publish_context_release(store, {"per_doc_cap": 999}, release_id="bad", released_by="t")
    r = _ask("请病假连续两天需要什么材料？", _monkey(), "reviewed-corpus", context_runtime=store)
    assert r["context_policy"]["config"]["per_doc_cap"] == 1


def _monkey():
    class M:
        def setenv(self, k, v):
            import os

            os.environ[k] = v

        def delenv(self, k, raising=True):
            import os

            os.environ.pop(k, None)

    return M()


def test_fingerprint_changes_with_config(tmp_path, monkeypatch) -> None:
    """8) 策略指纹随配置变化；默认 vs 发布 source 标记正确。"""
    import os

    monkeypatch.delenv("AIYYKF_CORPUS_PACK", raising=False)
    r0 = answer_policy_question("补卡每月最多几次？", resolve_corpus_dir(), _ctx())
    fp_default = r0["context_policy"]["fingerprint"]
    assert r0["context_policy"]["source"] == "default"
    assert fp_default == context_fingerprint(ContextPolicy())
    store = _store(tmp_path)
    publish_context_release(store, {"per_doc_cap": 3}, release_id="r1", released_by="t")
    r1 = answer_policy_question("补卡每月最多几次？", resolve_corpus_dir(), _ctx(), context_runtime=store)
    assert r1["context_policy"]["source"] == "release"
    assert r1["context_policy"]["fingerprint"] != fp_default
