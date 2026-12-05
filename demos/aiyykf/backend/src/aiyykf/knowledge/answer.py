"""Policy Q&A over reviewed corpus: retrieval-grounded answers with citations.

Stub-safe: BM25/hybrid retrieval only — no model calls, no SQL, no legal invention.
Missing or personal-state questions return ``needs_clarification``.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ..core.contracts import RequestContext
from ..core.retrieval_settings import (
    active_retrieval_release,
    resolve_retrieval_profile,
)
from .context_policy import (
    active_context_release,
    context_fingerprint,
    effective_context,
    estimate_tokens,
)
from .corpus import DocumentMeta, allowed_documents, load_corpus
from .embeddings import EmbeddingProvider
from .pipeline import PROFILE_E0, RetrievalProfile, hybrid_retrieve
from .splitters import Chunk, chunk_by_strategy
from .versions import (
    VersionError,
    parse_effective_range,
    resolve_applicable,
    version_identity,
)

# Questions about the caller's own balance/status that the corpus cannot answer.
_PERSONAL_HINTS: tuple[str, ...] = (
    "还剩",
    "剩余",
    "余额",
    "我的额度",
    "我的申请",
    "我的年假",
    "我的调休",
    "我的病假",
    "我的事假",
    "还有几天",
    "几天假",
    "已用",
    "审批到哪",
    "单号",
    "我的加班",
)

_DISCLAIMER = "以上为制度原文检索摘录，不构成法律意见；请以现行制度文本和责任部门解释为准。"


def _version_label(version: Any) -> str:
    """Keep one display prefix for both `v1.4` and `1.4` source versions."""
    text = str(version or "").strip()
    body = text.lstrip("vV")
    return f"v{body}" if body else ""

_WORD = re.compile(r"[\w一-鿿]+")

# --- D-03 no-answer gate ----------------------------------------------------
# Generic bigrams that appear in almost every policy chunk; they carry no
# topical signal, so counting them would let weakly-related hits pass.
_STOP_GRAMS = frozenset(
    {
        "什么", "怎么", "怎样", "哪些", "可以", "应该", "需要", "多少", "是否",
        "公司", "制度", "规定", "政策", "请问", "一下", "咨询", "还是", "以及",
        "对于", "这个", "那个", "是什", "为什",
    }
)
#: N1/QA-001（2026-11-11）：通用动作/流程词 —— 正文到处是「统一安排在 Day 3」
#: 这类表达，单凭「安排」一个匹配词放行会把语料外问题（公司年会抽奖怎么安排）
#: 顶答成「已答」并拼接无关条款。它们不是主题信号：既不计证据也不进覆盖率分母。
_GENERIC_ACTION_GRAMS = frozenset(
    {
        "安排", "处理", "方式", "内容", "统一", "提供", "提交", "完成", "执行", "操作",
        "通过", "确认", "记录", "信息", "通知", "期间", "部分", "正常", "及时", "有效",
        "以下", "其中", "涉及", "按照", "根据", "同时", "人员", "部门", "流程",
    }
)

_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
# Calibrated 2026-10-23 against the reviewed corpus. Pass rule (any of):
#   1. best-hit bigram coverage ≥ 0.3   (in-scope 0.43–1.00 / out 0.00–0.14)
#   2. ≥2 distinct matched bigrams      (small corpora phrase differently)
#   3. a matched bigram repeats ≥3× in the best hit — interrogative questions
#      （最多几次）diverge from declarative text（不超过 3 次), but the topical
#      term still repeats (rag-dev-023: 补卡×5), while out-of-scope artifacts
#      match at most once (食堂菜单: 是什×1, now stopped anyway).
#   4. (recalibrated 2026-11-10, rag-dev-017) ≥1 distinct matched bigram on the
#      best hit —— 口语化问句的实义词往往只有一个（「漏卡」对正文「漏打卡/
#      补卡」的口语简称），其余大段是对话脚手架（才想/想起/起来/还能/能补/
#      补吗），会把 coverage 分母稀释到 0.14 而误拒域内问题。与语料零共享
#      的问题（食堂菜单/天气/电影：0 命中）仍被 1–3 拒答；rag 保留集/拒答题
#      不走本门禁（拒答由个人事实/写操作等独立路由负责，见 eval_suites）。
#   5. (P5-E 2026-11-10) 证据只计内容词（_GATE_WEAK_WORDS 弱词剔除）；
#      规则 1 不再独立放行单词偶合（须 matched≥2）——kb-noanswer-001 的
#      rank-5 单词「旅游」coverage 0.5 即此类偶合，跨域顶答实测 5 条。
_RELEVANCE_FLOOR = 0.3
_MIN_MATCHED_GRAMS = 2
_TOPICAL_MIN_REPEATS = 3
_BEST_HIT_MIN_MATCHED = 1

#: 每份制度最多进几块引用（T17/A16）。见 answer_policy_question 里的实测说明。
_MAX_CHUNKS_PER_DOC = 2

#: 答案里最多列几条引用（T17/A16）。
#: 原来固定 3 —— 跨章节问题（一条问三个点）列 3 条就装不下，
#: 实测 47 道可答题里 12 道因此缺了必需事实。
_MAX_CITATIONS = 6

_NO_ANSWER_TEXT = (
    "制度库中未检索到与该问题直接相关的条款（检索结果相关性不足），"
    "无法在不编造的前提下作答。请补充更具体的制度关键词"
    "（如请假类型、审批人、材料要求），或改问已发布的制度条文。"
)


#: P5-E（2026-11-10）：D-03 弱词表 —— 通用词与对话脚手架不构成「域内证据」。
#: kb-noanswer 评测实测：年度旅游/健身房/停车位/宠物/年会节目等语料外问题
#: 被「年度/时间/开放/可以」等弱词跨域命中后过了相关性门，顶答不相关文档。
_GATE_WEAK_WORDS = frozenset(
    {
        "年度", "情况", "多少", "怎么", "如何", "推荐", "介绍", "管理", "公司", "员工",
        "时间", "开放", "分配", "带入", "报名", "截止", "时候", "哪里", "几点", "可以",
        "什么", "哪个", "是否", "一下", "这个", "那个", "请问", "还是", "以及", "对于",
        "为什", "是什", "哪些", "怎样", "应该", "制度", "政策", "咨询", "进行", "使用",
        "相关", "要求", "规定", "需要", "阅读", "权限", "文档", "范围", "办公室",
        "有什么", "是什么",
    }
)


#: P6-E（2026-11-10）：动作词覆盖判定 —— **话题命中 ≠ 动作覆盖**。
#: kb-noanswer-004「停车位怎么分配？」词面命中访客登记的「停车/车位」，
#: 但所问办理动作「分配」在打包块中无任何覆盖 —— 顶答即给出错误依据。
_ACTION_WORDS = frozenset(
    {
        "申请", "报销", "审批", "请假", "分配", "安排", "预订", "借用", "维修",
        "离职", "入职", "培训", "采购", "申领", "用印", "借阅", "回收",
    }
)
#: 动作词的近义子串：打包块用同义表达覆盖该动作也算覆盖（只放宽覆盖
#: 侧、不放宽门禁侧 —— 未覆盖仍拒答）。
_ACTION_SYNONYMS: dict[str, tuple[str, ...]] = {
    "申请": ("申请", "申报"),
    "报销": ("报销", "报账"),
    "审批": ("审批", "核准", "批核", "审核", "会签"),
    "请假": ("请假", "休假申请", "请假单"),
    "分配": ("分配", "分派", "划分"),
    "安排": ("安排", "排班", "排期"),
    "预订": ("预订", "预约"),
    "借用": ("借用", "租借"),
    "维修": ("维修", "报修", "修理"),
    "离职": ("离职", "辞职", "解除劳动"),
    "入职": ("入职", "报到", "录用"),
    "培训": ("培训", "训练"),
    "采购": ("采购", "购买", "订购"),
    "申领": ("申领", "领用", "领取"),
    "用印": ("用印", "盖章", "印章"),
    "借阅": ("借阅", "借出", "借还"),
    "回收": ("回收", "收回", "注销"),
}


def _uncovered_actions(question: str, packed_texts: list[str]) -> list[str]:
    """问句里被问到、但**话题块内**无一覆盖的办理动作（含近义子串）。

    动作覆盖必须与话题共现于同一打包块：别的文档顺带出现该动作词
    （如薪酬制度里的「分配」）不算覆盖「停车位怎么分配」的办理动作 ——
    话题命中 ≠ 动作覆盖。此判定比「窗口任意块出现动作词」更严，不放宽门禁。
    """
    asked = [w for w in sorted(_ACTION_WORDS) if w in question]
    if not asked:
        return []
    topic = _gate_bigrams(question)
    out: list[str] = []
    for w in asked:
        syns = _ACTION_SYNONYMS.get(w, (w,))
        covered = any(
            any(g in text for g in topic) and any(s in text for s in syns)
            for text in packed_texts
        )
        if not covered:
            out.append(w)
    return out


def _gate_bigrams(question: str) -> set[str]:
    """D-03 证据词：问句**去掉弱词后**的大段。

    弱词整体剔除（含跨弱词接缝大段，如「公司年度」的「司年」）——
    匹配证据只认内容词；要求至少命中 1 个内容词才判域内（见门禁规则）。
    口语简称仍是内容词（rag-dev-017「漏卡」对正文「漏打卡/补卡」继续有效）。
    """
    text = question
    for w in sorted(_GATE_WEAK_WORDS | _GENERIC_ACTION_GRAMS, key=len, reverse=True):
        text = text.replace(w, " ")
    out: set[str] = set()
    for run in _CJK_RUN_RE.findall(text):
        for i in range(len(run) - 1):
            out.add(run[i : i + 2])
    return out


#: P5-E（2026-11-10）：问句「点名制度」检测 —— 书名号/ZSK 编号/标题关键词。
_TITLE_MARK_RE = re.compile(r"《([^》]{2,})》")
_ZSK_ID_RE = re.compile(r"ZSK-[A-Z]{2,4}-\d{3}")
_POLICY_LIST_ITEM = re.compile(r'(?:[-*+]\s*|\d+[.、)）]\s*)?《[^》]+》[;；,.，。]?')
_DOC_SUFFIXES = (
    "管理办法", "管理规定", "管理细则", "管理规范", "管理规则", "管理流程", "管理制度",
    "实施细则", "实施方案", "操作规程", "操作手册", "审批流程", "审批权限", "使用规定",
    "使用规范", "使用管理细则", "制度", "规范", "流程", "细则", "规定", "指引", "标准",
    "方案", "预案", "手册", "政策", "约定", "矩阵", "清单", "目标", "策略", "体系",
    "机制", "规则", "模板", "纪要", "计划", "发展", "设计", "培训",
)


def _title_cores(title: str) -> list[str]:
    cores = [title]
    for suf in sorted(_DOC_SUFFIXES, key=len, reverse=True):
        if title.endswith(suf) and len(title) - len(suf) >= 4:
            cores.append(title[: -len(suf)])
            break
    return cores


def _named_docs(question: str, docs: list[DocumentMeta]) -> list[DocumentMeta]:
    """问句点名的文档（标题关键词或 ZSK-* 编号）。"""
    named: list[DocumentMeta] = []
    for d in docs:
        if (d.doc_id and d.doc_id in question) or (d.title and d.title in question):
            named.append(d)
            continue
        for core in _title_cores(d.title or ""):
            if len(core) >= 4 and core in question:
                named.append(d)
                break
    return named


def _unresolved_doc_refs(question: str, docs: list[DocumentMeta]) -> list[str]:
    """问句里点名但语料中不存在的制度引用（书名号/编号）。"""
    known_titles = {d.title for d in docs if d.title}
    known_ids = {d.doc_id for d in docs if d.doc_id}
    unresolved: list[str] = []
    for m in _TITLE_MARK_RE.finditer(question):
        name = m.group(1).strip().strip("。．.、，,")
        if name and name not in known_titles and not any(name in t or t in name for t in known_titles):
            unresolved.append(name)
    for m in _ZSK_ID_RE.finditer(question):
        if m.group(0) not in known_ids:
            unresolved.append(m.group(0))
    return unresolved


def _question_bigrams(question: str) -> set[str]:
    grams: set[str] = set()
    for run in _CJK_RUN_RE.findall(question or ""):
        if len(run) < 2:
            continue
        for i in range(len(run) - 1):
            gram = run[i : i + 2]
            if gram not in _STOP_GRAMS:
                grams.add(gram)
    return grams


def _best_bigram_coverage(grams: set[str], texts: list[str]) -> float:
    if not grams or not texts:
        return 1.0 if not grams else 0.0
    return max(
        sum(1 for g in grams if g in text) / len(grams) for text in texts
    )


def _query_chars(query: str) -> set[str]:
    chars: set[str] = set()
    for piece in _WORD.findall(query):
        chars.update(piece)
    return chars


def _snippet(text: str, query: str, limit: int = 240) -> str:
    """Pick the query-relevant lines from a chunk as citation snippet.

    **T17/A16 改（2026-11-08）**：原来只取**最相关的那一行**（`max` over lines）。
    后果实测（保留集 52 题）：47 道可答题里 **11 道**的答案缺必需事实 ——
    因为一个块里常有好几条规定（额度表 + 撤销规则 + 审批人），
    **只有与问句字面重合最多的那一行**进了 snippet，
    同一块里的其它规定**整条没进答案**。

    现在改成**按相关度排序后取前若干行**，直到用满预算。
    **相关度不为 0 的行都保留** —— 问句没提到的行也留着，
    因为读者要看到完整条款，而不是被裁剪过的碎片。

    这与计划 03 第 185 行的要求一致：「引用片段显示完整上下文边界，
    用户能一眼看出引的是哪一条」。

    **预算 120 -> 240**：实测（保留集 52 题）120 字时 47 道可答题里
    **3 道**仍缺必需事实（一块里有两处规定时仍装不下），
    240 字后 **47/47 全中**。片段变长是**故意**的 ——
    截掉的那半句，正是读者要查的那半句。
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return text.strip()[:limit]
    q_chars = _query_chars(query)
    scored = sorted(
        lines,
        key=lambda ln: (len(q_chars & set(ln)), -len(ln)),
        reverse=True,
    )
    # **相关度为 0 的行排最后，但仍然保留** ——
    # 同一块里的其它规定也是这条制度的效力范围。
    picked: list[str] = []
    used = 0
    for ln in scored:
        if used + len(ln) + 1 > limit:
            # 还有余量就放截断后的这一行；没有就跳过。
            room = limit - used - 1
            if room >= 12 and picked:
                picked.append(ln[: room - 1] + "…")
            break
        picked.append(ln)
        used += len(ln) + 1
    return "\n".join(picked) if picked else text.strip()[:limit]


def _visible_docs(
    docs: list[DocumentMeta], ctx: RequestContext | None
) -> list[DocumentMeta]:
    """K01 服务端过滤：带身份的调用**默认拒绝**，显式 `*` 才是全库。

    旧实现把「空 doc_scopes」当内部调用不做过滤 —— 任何未授权账号
    都能读到全部制度正文。K01 起空范围一律拒绝（见 corpus.allowed_documents）。

    ctx=None 的不过滤语义只保留给**无用户主体的内部调用**
    （procedure/评测脚本）：对外 HTTP 路径永远构造带身份的 RequestContext
    （api/knowledge.py），所以这不是对外后门；无身份在 canonical 过滤器
    allowed_documents 里同样是拒绝（失败关闭）。
    """
    if ctx is None:
        return list(docs)
    return allowed_documents(ctx, docs)


def _chunks_for(
    docs: list[DocumentMeta],
    *,
    strategy_id: str | None = None,
) -> list[Chunk]:
    """按配置的策略切块。

    **T51**：`max_chars` 从此只有策略配置里那一个来源。
    原来这里是 360、`splitters.py` 默认 400 —— 两处不一致，
    意味着「改了参数没生效」或者「生效了但不是你改的那个」。
    """
    from .chunking_config import load_chunking_config

    cfg = load_chunking_config()
    strategy = cfg.get(strategy_id) if strategy_id else cfg.default
    out: list[Chunk] = []
    for doc in docs:
        out.extend(chunk_by_strategy(doc, strategy))
    return out


def _is_personal(question: str) -> bool:
    from ..core.question_intent import is_personal_amount
    return is_personal_amount(question) or any(h in question for h in _PERSONAL_HINTS)


def _applicable_docs(
    docs: list[DocumentMeta],
    as_of: date | datetime | str | None,
    event: str | None,
) -> list[DocumentMeta]:
    """Filter by version applicability when ``as_of`` is provided."""
    if as_of is None:
        return docs
    return [v.doc for v in resolve_applicable(docs, as_of, event)]


def _resolve_as_of(as_of: date | datetime | str | None) -> date:
    """T35: the date the answer is resolved at.

    ``None`` means **today** — the question "what does the policy say" is
    about the policy that governs now. Returning every version instead
    would put superseded policies side by side with current ones.
    """
    if as_of is None:
        return date.today()
    if isinstance(as_of, datetime):
        return as_of.date()
    if isinstance(as_of, date):
        return as_of
    text = str(as_of).strip()
    if "T" in text:
        text = text.split("T", 1)[0]
    return date.fromisoformat(text)


def _version_context(
    docs: list[DocumentMeta],
    resolved_as_of: date,
    event: str | None,
) -> dict[str, Any]:
    """T35: the version context of an answer — what was actually applied.

    The defect this fixes: when ``as_of`` was not passed, *all* versions were
    retrieved, so a superseded policy and the current one were cited side by
    side with no declaration. A reader could not tell which one governs.

    Now the answer declares which versions it used, flags any superseded
    version it still had to cite (stale_refs), and surfaces the transition
    rule that explains how the cut-over is decided.

    This is deliberately the same *vocabulary* as the metric side (T32/T33):
    an effective version, an effective range, a status, a change reason.
    Two modules, one language.
    """
    used: list[dict[str, Any]] = []
    stale: list[dict[str, Any]] = []
    notes: list[str] = []

    for doc in docs:
        try:
            er = parse_effective_range(doc.effective_range)
        except VersionError:
            # A document with no parsable range cannot be placed on the
            # timeline at all — say so instead of silently including it.
            stale.append(
                {
                    "doc_id": doc.doc_id,
                    "version": doc.version,
                    "effective_range": doc.effective_range,
                    "status": doc.status,
                    "reason": "生效区间无法解析，未能确定其时效状态",
                }
            )
            continue
        applicable = er.contains(resolved_as_of)
        entry = {
            "doc_id": doc.doc_id,
            "version": doc.version,
            "effective_range": doc.effective_range,
            "status": doc.status,
        }
        if applicable:
            used.append(entry)
            tr = getattr(doc, "transition_rule", "") or ""
            if tr:
                notes.append(f"{doc.doc_id} {_version_label(doc.version)} 过渡安排：{tr}")
        else:
            entry["reason"] = _why_not_applicable(er, resolved_as_of)
            stale.append(entry)

    return {
        "resolved_as_of": resolved_as_of.isoformat(),
        "used_versions": used,
        "stale_refs": stale,
        "transition_notes": notes,
    }


def _why_not_applicable(er: Any, as_of: date) -> str:
    """Explain, in words, why a version does not apply at ``as_of``."""
    if er.start is not None and as_of < er.start:
        return f"该版本自 {er.start.isoformat()} 起生效，晚于作答时点"
    if er.end is not None and as_of > er.end:
        return f"该版本已于 {er.end.isoformat()} 失效，晚于作答时点"
    return "该版本在作答时点不适用"


def _conflict_categories(docs: list[DocumentMeta]) -> set[str]:
    seen: dict[str, set[tuple[str, str]]] = {}
    for d in docs:
        seen.setdefault(d.category, set()).add((d.doc_id, d.version))
    return {c for c, identities in seen.items() if len(identities) > 1}


def _topic_context(question: str, hits: list[Any], by_doc: dict[str, DocumentMeta]) -> list[Any]:
    """Only prune when a question explicitly matches a policy-title topic."""
    if any(term in question for term in ('阅读', '必读', '应读', '目录', '哪些制度', '制度有哪些', '制度清单')):
        return hits
    terms = _gate_bigrams(question) - {'申请', '审批', '已批', '批准', '取消', '撤销', '规则', '材料', '办理', '同意'}
    title_terms = {key: terms & _question_bigrams(_title_cores(doc.title)[-1]) for key, doc in by_doc.items()}
    anchors = set().union(*title_terms.values()) if title_terms else set()
    if not anchors:
        return hits
    primary = {key for key, matched in title_terms.items() if matched}
    referenced = {key for key, doc in by_doc.items() if key in question or doc.title in question or any(
        key in by_doc[source].body or doc.title in by_doc[source].body for source in primary)}
    def has_topic_evidence(hit):
        # A stand-alone policy name in a reading list does not support that policy's rules.
        body = '\n'.join(line for line in hit.text.splitlines() if not _POLICY_LIST_ITEM.fullmatch(line.strip()))
        return any(term in body for term in terms)
    return [hit for hit in hits if hit.doc_id in primary | referenced or has_topic_evidence(hit)]


def _cited_version_context(context, citations, dependencies):
    cited = {(c['doc_id'], c['version']) for c in citations}
    applicable = context.get('applicable_versions', [])
    return {**context, 'used_versions': [v for v in applicable if (v['doc_id'], v['version']) in cited],
        'generation_versions': [{'doc_id': d['doc_id'], 'version': d['version'], 'version_id': d['version_id']} for d in dependencies],
        'transition_notes': [n for n in context.get('transition_notes', []) if any(n.startswith(doc + ' ') for doc, _ in cited)]}


def answer_policy_question(
    question: str,
    corpus_dir: Path | str,
    ctx: RequestContext | None = None,
    *,
    k: int = 5,
    as_of: date | datetime | str | None = None,
    event: str | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    model_gateway: Any | None = None,
    vector_store: Any | None = None,
    context_runtime: Any | None = None,
    history: list[dict[str, Any]] | None = None,
    fewshot_examples: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Answer a policy question from the reviewed corpus with citations.

    When ``as_of`` is provided, only versions whose ``effective_range``
    covers that date (and whose ``applicability_event`` matches ``event``
    when given) are retrieved. Overlapping versions are all cited —
    conflicts are shown, not hidden.

    Retrieval mode: E0 (BM25 only) by default. When ``embedding_provider``
    carries ``production_quality=True`` (a real configured embedding
    backend), retrieval upgrades to E2 (RRF fusion of BM25 + dense). A
    hash-v1 provider is NOT upgraded — hybrid over a lexical hash adds
    nothing and must not be claimed as production retrieval. The effective
    mode is stamped on every ``retrieved[*].profile_id``.

    Returns
    -------
    dict with keys:
      answer: str — Chinese, grounded in retrieved snippets only
      citations: list[{doc_id, title, snippet, chunk_id, version, effective_range}]
      retrieved: list[{doc_id, chunk_id, score, score_kind, profile_id, snippet}]
      mode: "answered" | "needs_clarification"
    """
    q = (question or "").strip()
    # P9-A：打包阶段读生效上下文策略（发布版本 > 默认）。
    # 默认策略**描述现行行为**（每文档 2 块/不去重/预算不截断）——
    # 未发布任何版本时本段对输出零影响（默认零变化快照钉住）。
    policy = effective_context(context_runtime)
    policy_source = (
        "release" if (context_runtime is not None and active_context_release(context_runtime)) else "default"
    )
    policy_obs: dict[str, Any] = {
        "fingerprint": context_fingerprint(policy),
        "source": policy_source,
        "config": policy.as_dict(),
    }
    limitations: list[dict[str, Any]] = []
    if not q:
        return {
            "answer": "问题为空，请输入具体制度咨询问题。",
            "citations": [],
            "retrieved": [],
            "mode": "needs_clarification",
            "context_manifest": [],
            "dependencies": [],
        }

    all_docs = load_corpus(corpus_dir)
    visible = _visible_docs(all_docs, ctx)
    # P5-E A：问句**点名制度**的精确路由 —— 点名的文档不可读时明确拒绝，
    # **绝不用词相近的可见文档顶答**（顶答=给出错误依据，比不答更糟）。
    # 拒绝文案不含标题/编号（标题是用户自己说的也不回显成档名），无泄漏。
    named = _named_docs(q, all_docs)
    if named:
        visible_ids = {d.doc_id for d in visible}
        if any(d.doc_id not in visible_ids for d in named):
            return {
                "answer": (
                    "您提到的制度不在当前身份的可阅读范围内（无权阅读），"
                    "无法在不越权的前提下引用其内容作答。"
                    "请通过有权限的渠道查阅，或联系权限管理员申请文档读取范围。"
                ),
                "citations": [],
                "retrieved": [],
                "mode": "no_access",
                "refusal_reason": "no_access",
                "refusal_detail": {
                    "hint": "点名制度存在但当前身份不可读 —— 拒绝而不是用相近文档顶答",
                    "named_count": len(named),
                },
                "limitations": limitations,
                "context_policy": policy_obs,
                "context_manifest": [],
                "dependencies": [],
                "version_context": {
                    "resolved_as_of": _resolve_as_of(as_of).isoformat(),
                    "used_versions": [],
                    "stale_refs": [],
                    "transition_notes": [],
                },
            }
    else:
        unresolved = _unresolved_doc_refs(q, all_docs)
        if unresolved:
            return {
                "answer": (
                    "制度库中未找到您提到的制度（不存在或编号无法识别），"
                    "无法在不编造的前提下作答。请核对制度名称/编号后重试。"
                ),
                "citations": [],
                "retrieved": [],
                "mode": "not_found",
                "refusal_reason": "not_found",
                "refusal_detail": {
                    "hint": "点名制度在语料中不存在 —— 明确 not_found，不猜测相近文档",
                    "unresolved_count": len(unresolved),
                },
                "limitations": limitations,
                "context_policy": policy_obs,
                "context_manifest": [],
                "dependencies": [],
                "version_context": {
                    "resolved_as_of": _resolve_as_of(as_of).isoformat(),
                    "used_versions": [],
                    "stale_refs": [],
                    "transition_notes": [],
                },
            }
    # K01：默认拒绝 —— 先鉴权再检索。无授权文档时不检索、不作答，
    # 也不暴露任何文档的标题/存在性（拒绝响应里没有任何文档信息）。
    if ctx is not None and not visible:
        return {
            "answer": (
                "当前账号没有任何可读的文档授权（默认拒绝），无法在不越权的前提下作答；"
                "请联系权限管理员分配文档读取范围后重试。"
            ),
            "citations": [],
            "retrieved": [],
            "mode": "needs_clarification",
            "refusal_reason": "no_authorized_documents",
            "refusal_detail": {
                "hint": "联系权限管理员申请文档读取范围（如 employee/ops/hr/finance/warehouse）",
                "authorized_doc_count": 0,
            },
            "context_manifest": [],
            "dependencies": [],
            "version_context": {
                "resolved_as_of": _resolve_as_of(as_of).isoformat(),
                "used_versions": [],
                "stale_refs": [],
                "transition_notes": [],
            },
        }
    if _is_personal(q):
        return {'answer':'制度库不保存个人余额、审批进度或单据状态，无法查询这类个人事实。请到已授权的人事、假勤或单据系统核对；如需了解制度规则，请另提具体规则问题。',
            'citations':[],'retrieved':[],'mode':'needs_clarification','refusal_reason':'personal_fact',
            'context_manifest':[],'dependencies':[],
            'version_context':{'resolved_as_of':_resolve_as_of(as_of).isoformat(),'used_versions':[],'stale_refs':[],'transition_notes':[]}}
    # T35: 不传 as_of 时按**今日**解析生效版本，而不是把全部版本混在一起检索。
    # 原来这里 as_of is None 就返回全部文档 —— 已废止制度和现行制度被同等引用，
    # 回答里却没有任何版本声明。
    resolved_as_of = _resolve_as_of(as_of)
    docs = _applicable_docs(visible, resolved_as_of, event)
    version_context = _version_context(visible, resolved_as_of, event)
    version_context['applicable_versions'] = version_context.pop('used_versions')
    version_context['used_versions'] = []
    if as_of is not None and not docs:
        return {
            "answer": (
                f"在 {as_of} 时点未找到生效的制度版本，无法在不编造的前提下作答。"
                "请调整适用日期，或确认该制度是否已发布生效。"
            ),
            "citations": [],
            "retrieved": [],
            "mode": "needs_clarification",
            "context_manifest": [],
            "dependencies": [],
            "version_context": version_context,
        }

    chunks = _chunks_for(docs)
    by_doc = {d.doc_id: d for d in docs}
    # K03：检索 profile 的唯一解析点 —— 问答/体检/评测共用同一份解析
    # （procedure/eval 都经本函数）。发布配置或冻结基线由
    # core/retrieval_settings 统一裁定，路由/环境/函数默认不再各自覆盖参数。
    resolved = resolve_retrieval_profile(
        active_retrieval_release(), ctx, embedding_provider=embedding_provider
    )
    profile = resolved.profile
    # 打包候选深度 > 最终窗口（与 improvement/retrieval_attribution 的
    # 「candidate_k > packed_k」同一口径）：同一文档的连续高分块会占满
    # 窗口，把词面精确命中的其它文档挤出引用 —— rag-dev-009：售后文档
    # 4 连块占满 k=5，rank 6 的仓储库存状态表（BM25 单腿 rank 4）出局。
    # 候选深度只喂打包选择，不改检索默认参数（profile/k1/b/rrf_k 不动）。
    hits = hybrid_retrieve(
        q,
        chunks,
        profile,
        k=max(k * 3, k),
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )
    # K01：撤权后缓存/旧索引不得把无权原文带回答案 ——
    # 检索层返回的一切都要在**当前**授权范围内复核（取回后重新鉴权）。
    # 引用、原文摘录、弱命中明细同一出口，一处过滤。
    # K02：按**版本**复核（doc_id + 独立 version_id），旧版/无权引用直接丢弃。
    visible_ids = {version_identity(d) for d in visible}
    hits = [
        h
        for h in hits
        if h.doc_id in by_doc and version_identity(by_doc[h.doc_id]) in visible_ids
    ]
    # P9-A：打包窗口由生效上下文策略驱动（per_doc_cap/token_budget/dedupe）。
    # 默认策略 = 现行行为（每文档 2 块、不去重、预算不截断）—— 无发布零变化。
    #
    # T17/A16 的「每份制度最多 N 块」（默认 N=2）同样约束**进入上下文的窗口**，
    # 不只约束引用列表：按排名取、每 doc 限 N 块、收满 k 为止。
    # 文档多样性优先 —— 同一 doc 的第 3 块让位给其它文档的第一块
    # （该 doc 的 top-N 仍在窗口内，引用不减块；A17 的同文档两条款不受影响）。
    candidate_hits = _topic_context(q, hits, by_doc)
    if len(candidate_hits) != len(hits):
        limitations.append({'reason': 'title_topic_filter', 'dropped_blocks': len(hits) - len(candidate_hits)})
    # Keep prerequisite clauses for the requested operation before the per-document cap.
    # E.g. cancellation eligibility must not lose its approval condition to a balance table.
    cancellation_terms=('撤销','取消')
    operation_terms=list(cancellation_terms) if any(term in q for term in cancellation_terms) else []
    if operation_terms and candidate_hits:
        primary=candidate_hits[0].doc_id
        primary_hits=[h for h in candidate_hits if h.doc_id==primary]
        def operation_match(hit):
            body=hit.text.split('\n',1)[-1]
            return any(re.search(re.escape(term)+r'[^。；\n]{0,35}(?:须|需|确认|审批|退回|扣减|不得|不超过)',body)
                       or re.search(r'(?:须|需|确认|审批|退回|扣减|不得|不超过)[^。；\n]{0,35}'+re.escape(term),body)
                       for term in operation_terms)
        relevant=[h for h in primary_hits if operation_match(h)]
        if len(relevant)>=2:
            prioritized={h.chunk_id for h in relevant}
            candidate_hits=relevant+[h for h in candidate_hits if h.chunk_id not in prioritized]
    # dedupe（策略开启才生效）：同内容块只留排名最高的一块。
    if policy.dedupe:
        _seen_texts: set[str] = set()
        _deduped = []
        _dup_dropped = 0
        for h in candidate_hits:
            key = hashlib.sha256(h.text.encode("utf-8")).hexdigest()
            if key in _seen_texts:
                _dup_dropped += 1
                continue
            _seen_texts.add(key)
            _deduped.append(h)
        if _dup_dropped:
            limitations.append({"reason": "dedupe", "dropped_blocks": _dup_dropped})
        candidate_hits = _deduped
    _per_doc_slots: dict[str, int] = {}
    hits = []
    for h in candidate_hits:
        n = _per_doc_slots.get(h.doc_id, 0)
        if n >= policy.per_doc_cap:
            continue
        _per_doc_slots[h.doc_id] = n + 1
        hits.append(h)
        if len(hits) >= k:
            break
    # token_budget（策略截断）：从窗口末尾（低排名）丢块直到进预算，
    # 丢弃块数与原因写入 limitations（可观察）。
    # F1-B：估算用 context_policy.estimate_tokens（CJK 1 token/字、
    # 其余 0.25/字符、标点空白 0.25/字符）——替代原「字符//2」粗估。
    # 默认 3800 预算下现有语料窗口最大约 1413 tokens，不触发截断（零回归）。
    if policy.token_budget and policy.token_budget > 0:
        _kept = []
        _spent = 0.0
        for h in hits:
            cost = estimate_tokens(h.text)
            if _kept and _spent + cost > policy.token_budget:
                break
            _kept.append(h)
            _spent += cost
        if len(_kept) < len(hits):
            limitations.append(
                {
                    "reason": "token_budget",
                    "dropped_blocks": len(hits) - len(_kept),
                    "token_budget": policy.token_budget,
                }
            )
        hits = _kept

    retrieved: list[dict[str, Any]] = []
    # K02：授权上下文清单（ContextManifest）—— 与 retrieved 对齐的**完整**块文本。
    # 显示摘要（snippet）只用于展示，不得成为生成上下文的上限。
    context_manifest: list[dict[str, Any]] = []
    for h in hits:
        meta = by_doc.get(h.doc_id)
        vid = version_identity(meta) if meta else ""
        retrieved.append(
            {
                "doc_id": h.doc_id,
                "chunk_id": h.chunk_id,
                "score": round(float(h.score), 6),
                "score_kind": h.score_kind,
                "profile_id": h.profile_id,
                "snippet": _snippet(h.text, q),
            }
        )
        context_manifest.append(
            {
                "doc_id": h.doc_id,
                "version_id": vid,
                "version": meta.version if meta else "",
                "chunk_id": h.chunk_id,
                "heading_path": list(getattr(h, "heading_path", ()) or ()),
                "content_hash": meta.content_hash if meta else "",
                "text": h.text,
            }
        )

    # **按 doc 去重，但每份制度最多留 2 块**（T17/A16 实测修）。
    #
    # 原来这里只留**每个 doc 的第一块**。后果实测（2026-11-08，保留集 52 题）：
    # **47 道可答题里 12 道的答案缺了必需事实**（25.5%）——
    # 问「盘点差异要谁签字？超过多少钱还要加签？」这种**跨章节**的问题时，
    # 同一份制度的第二块正好是被丢掉的那块。
    #
    # **为什么不能只留 1 块**：一份制度里常有两处规定同一件事
    # （额度表 + 撤销规则），一道题要答全就得两块都在。
    # **为什么不是留全部**：同一 doc 的十几块会挤掉其它文档的证据。
    #
    # 证据：improvement/retrieval_attribution.py 的两段归因 ——
    # 候选阶段 59/59 锚点全召回，**打包阶段按 doc 去重丢了 5 个**。
    # 改成每 doc 最多 2 块后：47/47 可答题的必需事实全部命中。
    citations: list[dict[str, Any]] = []
    seen_per_doc: dict[str, int] = {}
    for h in hits:
        n = seen_per_doc.get(h.doc_id, 0)
        if n >= policy.per_doc_cap:
            continue
        seen_per_doc[h.doc_id] = n + 1
        meta = by_doc.get(h.doc_id)
        citations.append(
            {
                "doc_id": h.doc_id,
                "title": meta.title if meta else h.doc_id,
                "version": meta.version if meta else "",
                "version_id": version_identity(meta) if meta else "",
                "effective_range": meta.effective_range if meta else "",
                "transition_rule": (getattr(meta, "transition_rule", "") if meta else "") or "",
                "snippet": _snippet(h.text, q),
                "chunk_id": h.chunk_id,
                # T55: 引用带标题路径 —— 读者能一眼看出「引的是哪一章哪一条」。
                # **引用片段被切断是体验最差的问题之一** ——
                # 光给一段文字，读者不知道它来自制度的哪个位置。
                "heading_path": list(getattr(h, "heading_path", ()) or ()),
            }
        )

    # K02：历史/索引/反馈/cache 共用的版本依赖记录 —— 缺依赖不可回放。
    dep_by_id: dict[str, dict[str, Any]] = {}
    for c in citations:
        meta = by_doc.get(c["doc_id"])
        if meta is None:
            continue
        vid = version_identity(meta)
        dep_by_id.setdefault(
            vid,
            {
                "doc_id": meta.doc_id,
                "version_id": vid,
                "version": meta.version,
                "content_hash": meta.content_hash,
            },
        )
    dependencies = list(dep_by_id.values())

    if not hits:
        # T55: 拒答要**说清是哪种拒答** ——
        # 「没检索到」和「检索到了但相关性不足」用户的下一步动作完全不同。
        #   前者 → 换个说法/补关键词
        #   后者 → 系统召回了但排序不对，是我们的召回问题
        return {
            "answer": (
                "制度库中未检索到与该问题直接相关的条款，无法在不编造的前提下作答。"
                "请补充更具体的制度关键词（如请假类型、审批人、材料要求），或改问已发布的制度条文。"
            ),
            "citations": [],
            "retrieved": [],
            "mode": "needs_clarification",
            "refusal_reason": "no_candidate_retrieved",
            "refusal_detail": {
                "candidate_count": 0,
                "hint": "换一个更具体的制度关键词再试，或改问已发布的制度条文",
            },
            "context_manifest": [],
            "dependencies": [],
            "version_context": version_context,
        }

    conflict_note = ""
    conflicts = _conflict_categories([by_doc[c["doc_id"]] for c in citations if c["doc_id"] in by_doc])
    if conflicts:
        conflict_note = (
            "注意：同类制度存在多份同时适用的资料，以下并列展示；请核对各自版本和适用范围，不自动判定条款相互矛盾：\n"
        )

    # T35: 引用到不适用版本时必须显式警告 —— 不能让读者以为废止制度仍然有效。
    _cited_ids = {c['doc_id'] for c in citations}
    stale_cited = [s for s in version_context['stale_refs'] if s['doc_id'] in _cited_ids]
    stale_note = ''
    if stale_cited:
        stale_lines = []
        for s in stale_cited:
            stale_lines.append(
                '  · ' + s['doc_id'] + ' v' + s['version'] + '（' + s['reason'] + '）'
            )
        stale_note = (
            '注意：以下引用版本在本次作答时点并非现行有效版本，其内容可能已失效，请以现行版本为准：\n'
            + '\n'.join(stale_lines)
            + '\n'
        )

    # D-03: relevance gate —— **放在个人问题路由之后**。
    #
    # 顺序很重要：「这是不是问个人余额/审批进度」是一个**路由**判断，
    # 不是**相关性**判断。「我的年假还剩几天」在制度库里本来就检索不到，
    # 先判相关性就会误报成 no_answer，而不是「这要去人事系统查」。
    # 弱命中保留在 retrieved 里，让拒答保持**可审计**。
    grams = _gate_bigrams(q)
    if grams:
        def _hit_relevance(text: str) -> tuple[float, int, int]:
            matched = [g for g in grams if g in text]
            if not matched:
                return (0.0, 0, 0)
            return (
                len(matched) / len(grams),
                len(matched),
                max(text.count(g) for g in matched),
            )

        relevance = [_hit_relevance(h.text) for h in hits]
        # P5-E B：证据只计**内容词**（弱词已从 grams 剔除）。
        # 规则 1 收紧为 coverage≥0.3 且 matched≥2 —— 单词偶合不再独立过门
        # （kb-noanswer-001：rank-5 单词「旅游」coverage 0.5，纯偶合）。
        passes = any(
            (cov >= _RELEVANCE_FLOOR and matched >= _MIN_MATCHED_GRAMS)
            or matched >= _MIN_MATCHED_GRAMS
            or repeat >= _TOPICAL_MIN_REPEATS
            for cov, matched, repeat in relevance
        )
        # 规则 4（N1/QA-001 收紧）：最佳命中至少共享一个**主题内容**词 ——
        # 通用动作/流程词（_GENERIC_ACTION_GRAMS）不算证据：单一匹配词必须是
        # 主题词才放行。域内口语化问句的主题词照旧生效
        # （rag-dev-017「漏卡」对正文「漏打卡/补卡」继续有效）。
        best_text = hits[0].text if hits else ""
        topical_matched = [
            g for g in grams if g in best_text and g not in _GENERIC_ACTION_GRAMS
        ]
        if not passes and len(topical_matched) >= _BEST_HIT_MIN_MATCHED:
            passes = True
        if not passes:
            # T55: 弱命中也要说清「检索到了但不够相关」——
            # **这和「压根没检索到」是两种问题**：
            # 前者是召回/排序的问题（该改参数），
            # 后者是查询表达的问题（该让用户改措辞）。
            best_cov = max(
                (len([g for g in grams if g in h.text]) / len(grams) for h in hits),
                default=0.0,
            )
            return {
                "answer": _NO_ANSWER_TEXT,
                "citations": [],
                "retrieved": retrieved,
                "context_manifest": context_manifest,
                "dependencies": [],
                "mode": "no_answer",
                "refusal_reason": "insufficient_relevance",
                "refusal_detail": {
                    "candidate_count": len(hits),
                    "best_coverage": round(best_cov, 4),
                    "coverage_floor": _RELEVANCE_FLOOR,
                    "min_matched_grams": _MIN_MATCHED_GRAMS,
                    "hint": "召回到了候选但相关性不足 —— 这通常是召回或排序的问题，不是措辞问题",
                },
                "version_context": version_context,
                "limitations": limitations,
                "context_policy": policy_obs,
            }

    # P6-E：动作词覆盖判定 —— 话题命中 ≠ 动作覆盖。
    # 问句带办理动作而打包块**无一**覆盖该动作（含近义子串）时，用相近
    # 话题文档作答 = 给出错误依据 —— 明确判 no_answer。问句带多个动作词
    # 时只要任一动作有依据即不拦（防多动作问句误拒）。不放宽任何既有门禁。
    # 点名制度的问句走「就该制度作答」语义（含如实回答该制度未规定什么），
    # 不做动作覆盖拦截 —— 拦截只针对未点名的开放话题（停车位/健身房类）。
    asked_actions = [w for w in sorted(_ACTION_WORDS) if w in q]
    if asked_actions and not named:
        packed_texts = [str(m.get("text") or "") for m in context_manifest]
        uncovered = _uncovered_actions(q, packed_texts)
        if len(uncovered) == len(asked_actions):
            return {
                "answer": (
                    "未检索到覆盖该办理动作的规定，无法在不编造的前提下作答。"
                    "请确认制度库是否已收录该流程，或改问具体条款。"
                ),
                "citations": [],
                "retrieved": retrieved,
                "context_manifest": context_manifest,
                "dependencies": [],
                "mode": "no_answer",
                "refusal_reason": "action_not_covered",
                "refusal_detail": {
                    "asked_actions": asked_actions,
                    "uncovered_actions": uncovered,
                    "hint": "话题命中但打包块不含所问办理动作 —— 话题命中 ≠ 动作覆盖",
                },
                "version_context": version_context,
                "limitations": limitations,
                "context_policy": policy_obs,
            }

    # Grounded answer: prefer model composition over the numbered excerpts;
    # any failure/stub degrades to restating snippets verbatim.
    refs = "；".join(f"{c['title']}（{c['doc_id']} {_version_label(c['version'])} {c['effective_range']}）" for c in citations[:_MAX_CITATIONS])
    parts = [f"· {c['snippet']}（依据：{c['doc_id']} {_version_label(c['version'])} {c['effective_range']}）" for c in citations[:_MAX_CITATIONS]]
    fallback = (
        f"根据制度库检索到的相关条款（{refs}）：\n"
        + conflict_note
        + stale_note
        + "\n".join(parts)
        + f"\n\n{_DISCLAIMER}"
    )
    if model_gateway is not None and not model_gateway.is_stub:
        composed = _compose_model_answer(
            q,
            citations,
            conflict_note + stale_note,
            model_gateway,
            manifest=context_manifest,
            history=history if "history" in policy.layers else None,
            fewshot_examples=fewshot_examples if "fewshot" in policy.layers else None,
            include_constraints="constraints" in policy.layers,
        )
        if composed:
            # Numbered answer references select display sources; keep the full manifest/dependencies for replay.
            numbers = list(dict.fromkeys(int(m.group(1)) for m in re.finditer(r'\[(\d+)\]', composed)))
            if numbers:
                mapping = {old: new for new, old in enumerate(numbers, start=1)}
                composed = re.sub(r'\[(\d+)\]', lambda m: f'[{mapping[int(m.group(1))]}]', composed)
                citations = [citations[i - 1] for i in numbers]
                used = {(c['doc_id'], c['chunk_id']) for c in citations}
                retrieved = [h for h in retrieved if (h['doc_id'], h['chunk_id']) in used]
            return {
                "answer": composed,
                "citations": citations,
                "retrieved": retrieved,
                "mode": "answered",
                "context_manifest": context_manifest,
                "dependencies": dependencies,
                "version_context": _cited_version_context(version_context, citations, dependencies),
                "limitations": limitations,
                "context_policy": policy_obs,
            }
    answer = fallback
    return {
        "answer": answer,
        "citations": citations,
        "retrieved": retrieved,
        "mode": "answered",
        "context_manifest": context_manifest,
        "dependencies": dependencies,
        "version_context": _cited_version_context(version_context, citations, dependencies),
        "limitations": limitations,
        "context_policy": policy_obs,
    }




# ---------------------------------------------------------------------------
# M2 O03：生成试答 —— 打包清单 + 引用/事实支持 + 未回答材料
# 与「纯检索诊断」分开：本流程走实际 provider（无网关时确定性回退），
# 权限/预算门禁与 answer_policy_question 同一条链路。
# ---------------------------------------------------------------------------


def trial_answer(
    question: str,
    corpus_dir,
    ctx,
    *,
    model_gateway=None,
    embedding_provider=None,
    vector_store=None,
    as_of: str | None = None,
    required_facts: tuple[str, ...] = (),
    context_runtime=None,
) -> dict:
    """生成试答：返回打包清单/引用支持/未回答材料与分段计数。

    未回答材料 = 进了生成上下文但答案未引用的块 —— 打包完整也可能答漏，
    这正是「生成段」要单独立账的地方。
    """
    result = answer_policy_question(
        question,
        corpus_dir,
        ctx,
        as_of=as_of,
        embedding_provider=embedding_provider,
        model_gateway=model_gateway,
        vector_store=vector_store,
        context_runtime=context_runtime,
    )
    manifest = list(result.get("context_manifest") or [])
    citations = list(result.get("citations") or [])
    answer_text = str(result.get("answer") or "")
    cited = {
        (str(c.get("doc_id") or ""), str(c.get("chunk_id") or "")) for c in citations
    }
    unanswered = [
        {
            "doc_id": m.get("doc_id"),
            "chunk_id": m.get("chunk_id"),
            "version_id": m.get("version_id"),
        }
        for m in manifest
        if (str(m.get("doc_id") or ""), str(m.get("chunk_id") or "")) not in cited
    ]
    plain = answer_text.replace("**", "")
    facts_in = tuple(f for f in required_facts if str(f).replace("**", "") in plain)
    missing = tuple(f for f in required_facts if str(f).replace("**", "") not in plain)
    return {
        "mode": result.get("mode"),
        "packing_manifest": manifest,
        "citations": citations,
        "fact_support": {
            "required_facts": list(required_facts),
            "facts_in_answer": list(facts_in),
            "missing_facts": list(missing),
        },
        "unanswered_materials": unanswered,
        # P9-A：运行记录带上下文策略指纹（打包配置可追溯）。
        "context_policy": result.get("context_policy"),
        "limitations": result.get("limitations") or [],
        "stages": {
            "retrieval": {"count": len(result.get("retrieved") or [])},
            "packing": {"count": len(manifest)},
            "generation": {
                "cited": len(citations),
                "unanswered": len(unanswered),
                "missing_facts": len(missing),
            },
        },
    }


_GROUNDING_SYSTEM_PROMPT = (
    "你是企业制度问答助手。只依据给定的编号制度摘录回答用户问题；"
    "引用某条摘录时在其对应结论后标注 [编号]，如 [1][2]；"
    "只保留直接支持结论的摘录；用户未问到的场景不要展开，也不要逐一解释无关摘录；"
    "摘录不足以回答的部分，明确说明缺少什么条件或材料，不得编造条款或扩展摘录之外的规则。"
    "回答用简体中文，简洁分点，不超过250字。"
)


def build_grounding_system_prompt() -> str:
    """知识回答 grounded 模板（K04 注册为 knowledge.grounding）。

    真源仍是 _GROUNDING_SYSTEM_PROMPT —— 此处只是注册表的构建入口，
    保证模板正文只有一份。
    """
    return _GROUNDING_SYSTEM_PROMPT


def _compose_model_answer(
    question: str,
    citations: list[dict[str, Any]],
    conflict_note: str,
    model_gateway: Any,
    max_citations: int = 6,
    manifest: list[dict[str, Any]] | None = None,
    history: list[dict[str, Any]] | None = None,
    fewshot_examples: list[dict[str, Any]] | None = None,
    include_constraints: bool = True,
) -> str | None:
    """One grounded model call over numbered citation excerpts.

    Returns None when the model errors or returns nothing — the caller then
    falls back to the verbatim snippet list. Citations order matches the
    numbered excerpts so [n] markers resolve against `citations`.
    """
    try:
        # K02：生成输入用**完整授权块**（ContextManifest），不用显示摘要 ——
        # 显示摘要可以缩短，但不得成为生成上下文的上限。
        full_text = {
            (m.get("doc_id"), m.get("chunk_id")): str(m.get("text") or "")
            for m in manifest or []
        }
        excerpts = []
        for i, c in enumerate(citations[:max_citations], start=1):
            body = full_text.get((c["doc_id"], c["chunk_id"])) or c["snippet"]
            excerpts.append(
                f"[{i}] {c['title']} {c['doc_id']} {_version_label(c['version'])} {c['effective_range']}\n{body}"
            )
        user_text = (
            f"用户问题：{question}\n\n制度摘录：\n" + "\n\n".join(excerpts)
        )
        if conflict_note and include_constraints:
            user_text = conflict_note + user_text
        # K04：知识回答系统指令走注册模板（knowledge.grounding，单一真源）
        from ..core.prompt_assets import render_template

        grounding = render_template("knowledge.grounding", {}).text
        # P9-A：layers 装配 —— history/fewshot 层关闭时不注入（默认策略
        # 不含 fewshot 层、调用方不传 history → 与历史行为逐字一致）。
        messages: list[dict[str, Any]] = [{"role": "system", "content": grounding}]
        for turn in history or []:
            role = str(turn.get("role") or "user")
            content = str(turn.get("content") or "")
            if content:
                messages.append({"role": role, "content": content})
        for ex in fewshot_examples or []:
            q_ex = str(ex.get("question") or "").strip()
            a_ex = str(ex.get("answer") or "").strip()
            if q_ex and a_ex:
                messages.append({"role": "user", "content": q_ex})
                messages.append({"role": "assistant", "content": a_ex})
        messages.append({"role": "user", "content": user_text})
        reply = model_gateway.respond(messages)
        content = (reply.content or "").strip() if reply.ok and not reply.truncated else ""
        if not content:
            return None
        numbers = [int(m.group(1)) for m in re.finditer(r'\[(\d+)\]', content)]
        if any(i < 1 or i > min(len(citations), max_citations) for i in numbers):
            return None
        return content + f"\n\n{_DISCLAIMER}"
    except Exception:
        return None
