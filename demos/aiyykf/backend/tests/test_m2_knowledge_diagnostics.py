"""M2 O03 知识诊断台：纯检索 / 打包 / 生成三段独立归因测试。

Review Focus #3（23 计划）：文档同篇两条条款或旧事件版本答不全 ——
必须分段诊断（纯检索/打包/生成），不用单一总分糊。

四个场景各自把瓶颈归到正确的段：
- 同篇两条款 → 打包段丢块（不是检索的错）；
- 旧事件版本 → 检索段过滤（版本不适用）；
- 检索命中但打包缺块 → 打包段（去重/条数/预算）；
- 打包完整但答案缺材料 → 生成段（缺必需事实）。
"""

from __future__ import annotations

from types import SimpleNamespace

from aiyykf.improvement.retrieval_attribution import (
    pack_chunks,
    staged_diagnostics,
)
from aiyykf.knowledge.answer import trial_answer
from aiyykf.improvement.retrieval_metrics import GoldChunk, RetrievalCase
from aiyykf.knowledge.pipeline import PROFILE_E0, diagnose_retrieval


def _chunk(chunk_id: str, doc_id: str, start: int, end: int, text: str):
    return SimpleNamespace(
        chunk_id=chunk_id,
        doc_id=doc_id,
        start=start,
        end=end,
        text=text,
        heading_path=(),
    )


def _case(*golds: GoldChunk) -> RetrievalCase:
    return RetrievalCase(case_id="c1", question="盘点差异要谁签字？", gold_chunks=tuple(golds))


# ---------------------------------------------------------------------------
# 场景 1：同篇两条款 —— 打包段丢块（A17），不冤枉检索段
# ---------------------------------------------------------------------------


def test_same_doc_two_clauses_attributed_to_packing() -> None:
    gold_a = GoldChunk(doc_id="doc-1", must_include=("部门经理签字",), source_start=0, source_end=20)
    gold_b = GoldChunk(doc_id="doc-1", must_include=("总经理加签",), source_start=50, source_end=70)
    case = _case(gold_a, gold_b)
    # 同篇两条款：检索两块都命中
    candidates = [
        _chunk("c1", "doc-1", 0, 20, "盘点差异 500 元以下：部门经理签字。"),
        _chunk("c2", "doc-1", 50, 70, "超过 5000 元：还需总经理加签。"),
    ]
    # 打包按 doc 去重只留 1 块 → 第二条款被丢（A17 的老病）
    packed = pack_chunks(candidates, packed_k=1, dedup_by_doc=True)
    diag = staged_diagnostics(case, candidates=candidates, packed=packed)

    assert diag.retrieval.delivered == 2 and not diag.retrieval.missing
    assert diag.packing.delivered == 1 and len(diag.packing.missing) == 1
    assert any("打包" in r for r in diag.packing.reasons)
    assert diag.bottleneck == "packing"  # 分段归因正确：锅在打包，不在检索


# ---------------------------------------------------------------------------
# 场景 2：旧事件版本 —— 检索段过滤（版本不适用）
# ---------------------------------------------------------------------------


def test_old_event_version_attributed_to_retrieval() -> None:
    gold = GoldChunk(doc_id="doc-old", must_include=("旧版签字流程",), source_start=0, source_end=15)
    case = _case(gold)
    # 旧版本块在原始命中里，但版本过滤后不进授权候选
    raw_hit = _chunk("c-old", "doc-old", 0, 15, "旧版签字流程（已废止）")
    candidates: list = []  # 版本不适用 → 未进入授权候选
    diag = staged_diagnostics(
        case,
        candidates=candidates,
        packed=[],
        stage_notes={
            "retrieval": "命中后被版本过滤（旧事件版本不适用，不进入授权候选）",
        },
    )
    assert raw_hit.doc_id == "doc-old"
    assert diag.retrieval.delivered == 0 and diag.retrieval.missing
    assert any("版本" in r for r in diag.retrieval.reasons)
    assert diag.bottleneck == "retrieval"  # 归检索段

    # 服务层同责：diagnose_retrieval 把旧版本块列入 filtered 并注明版本原因
    report = diagnose_retrieval(
        "旧版签字流程",
        None,
        PROFILE_E0,
        chunks=[raw_hit],
        k=5,
        applicable_versions={"doc-old": "2.0.0", "doc-new": "1.0.0"},
        doc_versions={"doc-old": "1.0.0"},
    )
    assert report["model_called"] is False  # 纯检索，不发模型请求
    assert report["candidates"] == []
    assert any("版本" in f["reason"] for f in report["filtered"])


# ---------------------------------------------------------------------------
# 场景 3：检索命中但打包缺块 —— 打包段（预算/条数）
# ---------------------------------------------------------------------------


def test_hit_but_packing_drops_chunk_attributed_to_packing() -> None:
    gold_a = GoldChunk(doc_id="doc-a", must_include=("额度表",), source_start=0, source_end=10)
    gold_b = GoldChunk(doc_id="doc-b", must_include=("撤销规则",), source_start=0, source_end=10)
    case = _case(gold_a, gold_b)
    candidates = [
        _chunk("c-a", "doc-a", 0, 10, "额度表：单笔上限 1000 元。"),
        _chunk("c-b", "doc-b", 0, 10, "撤销规则：24 小时内可撤销。"),
    ]
    # 字符预算只够第一块 → 命中但打包丢块
    packed = pack_chunks(candidates, packed_k=2, max_chars=25)
    diag = staged_diagnostics(case, candidates=candidates, packed=packed)

    assert diag.retrieval.delivered == 2
    assert diag.packing.delivered == 1 and diag.packing.missing
    assert any("打包" in r for r in diag.packing.reasons)
    assert diag.bottleneck == "packing"


# ---------------------------------------------------------------------------
# 场景 4：打包完整但答案缺材料 —— 生成段
# ---------------------------------------------------------------------------


def test_packed_complete_but_answer_missing_materials() -> None:
    gold_a = GoldChunk(doc_id="doc-1", must_include=("部门经理签字",), source_start=0, source_end=20)
    gold_b = GoldChunk(doc_id="doc-1", must_include=("总经理加签",), source_start=50, source_end=70)
    case = _case(gold_a, gold_b)
    candidates = [
        _chunk("c1", "doc-1", 0, 20, "盘点差异 500 元以下：部门经理签字。"),
        _chunk("c2", "doc-1", 50, 70, "超过 5000 元：还需总经理加签。"),
    ]
    packed = pack_chunks(candidates, packed_k=5)  # 打包完整
    # 答案只写了第一条，漏了「总经理加签」
    diag = staged_diagnostics(
        case,
        candidates=candidates,
        packed=packed,
        answer_text="盘点差异 500 元以下由部门经理签字。",
    )
    assert diag.retrieval.delivered == 2 and diag.packing.delivered == 2
    assert diag.generation.checked is True
    assert diag.generation.missing == ("总经理加签",)
    assert any("答案缺必需材料" in r for r in diag.generation.reasons)
    assert diag.bottleneck == "generation"  # 归生成段


# ---------------------------------------------------------------------------
# 分段边界：未做生成核验不甩锅给生成段；三段独立计数不做单一总分
# ---------------------------------------------------------------------------


def test_no_answer_check_never_blames_generation() -> None:
    gold = GoldChunk(doc_id="doc-1", must_include=("签字",), source_start=0, source_end=5)
    case = _case(gold)
    candidates = [_chunk("c1", "doc-1", 0, 5, "签字")]
    diag = staged_diagnostics(case, candidates=candidates, packed=candidates)
    assert diag.generation.checked is False  # 未核验就是 None，不推断
    assert diag.bottleneck == "none"
    # 三段独立计数与原因（不是单一总分）
    assert set(diag.as_dict()) == {"retrieval", "packing", "generation", "bottleneck"}
    for stage in ("retrieval", "packing", "generation"):
        entry = diag.as_dict()[stage]
        assert set(entry) >= {"stage", "required", "delivered", "missing", "reasons"}


def test_trial_answer_reports_manifest_facts_and_unanswered_materials(tmp_path) -> None:
    """生成试答：打包清单 + 引用/事实支持 + 未回答材料（无网关走确定性回退）。"""
    from pathlib import Path

    from aiyykf.core.assets import corpus_dir
    from aiyykf.core.contracts import RequestContext
    from aiyykf.core.identity import Identity
    from aiyykf.core.settings import Budget

    ctx = RequestContext(
        identity=Identity(
            user_id="hr_manager",
            capabilities=frozenset({"run_knowledge"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset({"employee", "manager", "hr"}),
        ),
        release_id="rel-m2",
        trace_id="t-m2-o03",
        budget=Budget(),
    )
    out = trial_answer(
        "年假怎么休？",
        corpus_dir(),
        ctx,
        model_gateway=None,  # 确定性回退，不调付费模型
        required_facts=("年假",),
    )
    assert set(out) >= {
        "packing_manifest",
        "citations",
        "fact_support",
        "unanswered_materials",
        "stages",
    }
    assert out["fact_support"]["required_facts"] == ["年假"]
    assert isinstance(out["unanswered_materials"], list)
    # 三段独立计数（不做单一总分）
    assert set(out["stages"]) == {"retrieval", "packing", "generation"}


def test_diagnose_retrieval_reports_ranks_and_version_fingerprints() -> None:
    chunks = [
        _chunk("c1", "doc-a", 0, 10, "盘点差异签字规则：部门经理签字。"),
        _chunk("c2", "doc-b", 0, 10, "盘点差异签字规则：补充说明。"),
        _chunk("c3", "doc-secret", 0, 10, "盘点差异签字规则：机密版。"),
    ]
    report = diagnose_retrieval(
        "盘点差异谁签字",
        None,
        PROFILE_E0,
        chunks=chunks,
        k=5,
        allowed_doc_ids=("doc-a", "doc-b"),
        doc_versions={"doc-a": "1.0.0", "doc-b": "1.0.0", "doc-secret": "1.0.0"},
    )
    assert report["model_called"] is False
    assert report["profile"]["id"] == "E0-bm25"
    # 授权候选带排名/评分
    assert report["candidates"] and report["candidates"][0]["rank"] == 1
    assert all("score" in c for c in report["candidates"])
    # 无权块被过滤且注明原因（不泄漏其内容）
    assert any("无权" in f["reason"] for f in report["filtered"])
    assert all(f["doc_id"] != "doc-secret" for f in report["candidates"])
    # 版本指纹随候选带出
    assert report["version_fingerprints"] == {"doc-a": "1.0.0", "doc-b": "1.0.0"}
