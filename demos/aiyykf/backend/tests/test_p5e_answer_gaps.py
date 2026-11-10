"""P5-E 两个真实缺口的钉子：点名制度不可读必须拒答、弱词不作域内证据。

A. 问句点名制度（书名号/标题关键词/ZSK 编号）而该文档对身份不可读 →
   mode=no_access 明确拒绝、citations 空、**不得用相近文档顶答、不得泄漏标题**；
   点名但语料中不存在 → mode=not_found。
B. 语料外问题被弱词（年度/时间/开放/可以…）跨域命中的，D-03 不再放行 ——
   证据只计内容词；口语简称（rag-dev-017「漏卡」）仍是内容词，必须继续过门。
"""

from __future__ import annotations

import pytest

from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.knowledge.answer import answer_policy_question, _gate_bigrams
from aiyykf.knowledge.corpus import resolve_corpus_dir


def _ctx(doc_scopes: set[str]) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="u-p5e",
            capabilities=frozenset({"ask_documents"}),
            data_scopes=frozenset(),
            doc_scopes=frozenset(doc_scopes),
        ),
        release_id=None,
        trace_id="t-p5e",
        budget=Budget(),
    )


@pytest.fixture()
def enterprise(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "enterprise-demo")
    return resolve_corpus_dir()


def test_named_doc_no_access_refuses_without_leak(enterprise) -> None:
    """A：点名受限制度 → 明确拒绝，不顶答、不泄漏标题/编号。"""
    out = answer_policy_question(
        "《印章使用管理细则》对阅读权限和文档范围有什么要求？",
        enterprise,
        _ctx({"employee"}),
    )
    assert out["mode"] == "no_access"
    assert out["refusal_reason"] == "no_access"
    assert out["citations"] == []
    assert "无权阅读" in out["answer"]
    assert "印章" not in out["answer"], "拒绝文案不得泄漏被点名制度的标题"
    assert "ZSK-ADM-037" not in out["answer"], "拒绝文案不得泄漏文档编号"


def test_named_doc_not_found_is_explicit(enterprise) -> None:
    """A：点名但语料中不存在 → 明确 not_found，不猜测相近文档。"""
    out = answer_policy_question(
        "《差旅费报销补充规定》里对发票有什么要求？",
        enterprise,
        _ctx({"employee", "finance"}),
    )
    assert out["mode"] == "not_found"
    assert out["citations"] == []


def test_named_doc_visible_answers_normally(enterprise) -> None:
    """A：点名制度可读 → 正常作答（不得误伤正常问答）。"""
    out = answer_policy_question(
        "《印章使用管理细则》对阅读权限和文档范围有什么要求？",
        enterprise,
        _ctx({"ops", "manager"}),
    )
    assert out["mode"] not in {"no_access", "not_found"}
    assert any(c.get("doc_id") == "ZSK-ADM-037" for c in out["citations"] or [])


@pytest.mark.parametrize(
    "question",
    [
        "公司年度旅游去哪里？",
        "健身房开放时间是几点？",
        "宠物可以带进办公室吗？",
        "年会节目报名截止日期是什么时候？",
    ],
)
def test_weak_words_do_not_count_as_evidence(enterprise, question: str) -> None:
    """B：语料外问题被弱词命中 → D-03 拒答，不顶答不相关文档。"""
    out = answer_policy_question(question, enterprise, _ctx({"employee", "hr", "ops", "manager"}))
    assert out["mode"] == "no_answer"
    assert out["refusal_reason"] == "insufficient_relevance"
    assert out["citations"] == []


def test_parking_question_refused_by_action_coverage(enterprise) -> None:
    """B 已知限制已由 P6-E 解决（原断言按新语义改写，理由留档）：

    kb-noanswer-004「停车位怎么分配」此前顶答 ADM-038（词面命中「停车/车位」）
    —— 钉的是当时的词面缺口。P6-E 增加**动作词覆盖判定**后：问句动作
    「分配」在打包块中无任何覆盖（含近义子串）→ 明确 no_answer，话题命中
    ≠ 动作覆盖。原「顶答也算现状」断言随缺口修复语义失效，改写为拒答断言。
    """
    out = answer_policy_question("停车位怎么分配？", enterprise, _ctx({"employee"}))
    assert out["mode"] == "no_answer"
    assert out["refusal_reason"] == "action_not_covered"
    assert out["citations"] == []
    assert "未检索到覆盖该办理动作的规定" in out["answer"]


def test_action_covered_question_still_answers(enterprise) -> None:
    """P6-E 不误伤：所问动作在打包块中有依据 → 正常作答。"""
    out = answer_policy_question(
        "补卡申请须填写哪些内容？", enterprise, _ctx({"employee", "hr"})
    )
    assert out["mode"] == "answered"
    assert any(c.get("doc_id") == "ZSK-HR-002" for c in out["citations"] or [])


def test_multi_action_question_passes_when_one_covered(enterprise) -> None:
    """P6-E 防误拒：多动作问句只要任一动作有依据即不拦。"""
    out = answer_policy_question(
        "报销申请怎么提交审批？", enterprise, _ctx({"employee", "finance"})
    )
    # 报销/申请/审批 三个动作在费用报销制度里均有覆盖 → 不得拒答
    assert out["mode"] != "no_answer" or out.get("refusal_reason") != "action_not_covered"


def test_question_without_action_word_unaffected(enterprise) -> None:
    """P6-E 不误伤：无动作词问句行为不变（仍走 D-03 语义）。"""
    out = answer_policy_question(
        "印章使用管理细则适用哪些场景？", enterprise, _ctx({"ops", "manager"})
    )
    assert out.get("refusal_reason") != "action_not_covered"


def test_colloquial_content_word_still_in_domain(monkeypatch: pytest.MonkeyPatch) -> None:
    """B 不许误伤：口语简称「漏卡」是内容词（rag-dev-017 必须继续过门）。"""
    monkeypatch.delenv("AIYYKF_CORPUS_PACK", raising=False)
    out = answer_policy_question(
        "2026-02-20 漏卡、2026-03-05 才想起来，还能补吗？",
        resolve_corpus_dir(),
        _ctx({"*"}),
    )
    assert out["mode"] == "answered"
    assert any(c.get("doc_id") == "POL-ATTEND-003" for c in out["citations"] or [])
    grams = _gate_bigrams("2026-02-20 漏卡、2026-03-05 才想起来，还能补吗？")
    assert "漏卡" in grams, "口语简称必须保留为内容词"
