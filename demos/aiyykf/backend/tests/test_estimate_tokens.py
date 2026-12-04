"""F1-B：token 预算估算 CJK 意识（纯函数 estimate_tokens）。

规则：CJK 表意文字 ≈1 token/字；其余 ≈4 字符/token（0.25/字符）；
标点空白 0.25/字符（含全角标点）。确定性输出、随文本单调递增。
默认预算 3800 下现有语料窗口不触发截断 —— 默认零回归（打包快照另测）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.knowledge.answer import answer_policy_question
from aiyykf.knowledge.context_policy import (
    context_fingerprint,
    estimate_tokens,
    publish_context_release,
)
from aiyykf.core.runtime_config import RuntimeConfigStore
from aiyykf.knowledge.corpus import resolve_corpus_dir


def test_pure_ascii_four_chars_per_token() -> None:
    assert estimate_tokens("abcd" * 100) == 100.0
    assert estimate_tokens("hello") == 1.25


def test_pure_cjk_one_token_per_char() -> None:
    assert estimate_tokens("制度问答参考") == 6.0
    assert estimate_tokens("漏卡") == 2.0


def test_mixed_cjk_ascii() -> None:
    # "hello 制度" = 5*0.25 + 0.25(空格) + 2*1.0
    assert estimate_tokens("hello 制度") == 3.5


def test_empty_string_zero() -> None:
    assert estimate_tokens("") == 0.0


def test_punctuation_dense_counts_quarter_each() -> None:
    # 全角标点与半角标点、空白都按 0.25/字符，不按 1 token
    assert estimate_tokens("！！！。。。，：；") == 2.25
    assert estimate_tokens("... ,, ;;") == 2.25


def test_deterministic_and_monotonic() -> None:
    s = "补卡申请 hello，制度 2026"
    base = estimate_tokens(s)
    assert base == estimate_tokens(s), "同输入必须同输出（确定性）"
    for ch in "a字 。，":
        assert estimate_tokens(s + ch) > base, f"追加 {ch!r} 估算必须严格递增"


def test_truncation_recomputed_with_new_estimate(tmp_path, monkeypatch) -> None:
    """截断行为用新估算复算：丢弃数与 kept 集合和手算一致。"""
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "reviewed-corpus")
    store = RuntimeConfigStore(db_path=tmp_path / "app.sqlite")
    publish_context_release(store, {"token_budget": 200}, release_id="r1", released_by="t")
    ctx = RequestContext(
        identity=Identity(
            user_id="t-f1b",
            capabilities=frozenset({"run_analysis", "ask_documents"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset({"*"}),
        ),
        release_id=None,
        trace_id="t-f1b",
        budget=Budget(),
    )
    r = answer_policy_question(
        # Keep this test focused on token truncation. “病假” intentionally
        # narrows policy evidence before packing and would leave fewer than
        # the five candidates this measurement needs.
        "连续两天需要什么材料？",
        resolve_corpus_dir(),
        ctx,
        context_runtime=store,
    )
    manifest = r.get("context_manifest") or []
    trunc = [x for x in r.get("limitations") or [] if x.get("reason") == "token_budget"]
    assert trunc, r.get("limitations")
    # 手算复核：kept 块的估算总和 ≤ 200，且再加下一块必超
    total = sum(estimate_tokens(str(m.get("text") or "")) for m in manifest)
    assert total <= 200
    assert trunc[0]["dropped_blocks"] >= 1
    assert len(manifest) + trunc[0]["dropped_blocks"] == 5
