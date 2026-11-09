"""M0 K04：Prompt/Context 最小资产 —— 模板注册、变量 schema、hash 与投影。

**单一真源**：模板正文住在现有代码里（analysis/graph.py 的
build_system_prompt / build_correction_prompt、knowledge/answer.py 的
grounding 模板、knowledge/procedure.py 的抽取模板），本模块只做

- 注册（template_id / version / category / 变量 schema）；
- 渲染前校验：缺必填、未知变量、错型 —— 一律失败关闭；
- 内容指纹（sha256）与 hash 不一致拒绝（含 assets/prompts/ 投影快照漂移）；
- few-shot 注入门禁：auto 收割只进候选，未审核不得注入（M0 先阻断未审注入）。

assets/prompts/ 下的文件是**投影快照**（project_templates 生成、勿手改），
供人审与兼容快照比对；它不是第二真源，与代码模板以 hash 绑定，漂移即拒绝。

运行记录（审计）只落模板 id/version/hash 与上下文层数，**不落正文** ——
正文可能含用户/文档内容，落审计违反 core/audit.py 的保密约束。
"""

from __future__ import annotations

import hashlib
import importlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

# few-shot 注入门禁：只有显式审核过的来源可注入。
# auto = ask 成功后的自动收割 —— 只进候选，未经审核不得进入下一请求。
REVIEWED_SOURCES = frozenset({"manual", "reviewed", "curated"})


class PromptAssetError(ValueError):
    """模板资产校验失败（缺变量/未知变量/错型/hash 漂移）—— 失败关闭。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class VariableSpec:
    """模板变量声明。

    trusted=False 表示**不可信材料**（文档正文/用户文本）：只能进用户消息
    槽位，不得参与系统指令段；指令段必须与良性渲染逐字一致。
    """

    name: str
    type: str  # str | bool | int | float | list | dict
    required: bool = True
    trusted: bool = True
    description: str = ""


@dataclass(frozen=True)
class RenderedPrompt:
    """一次渲染结果：正文 + 指纹。指纹是运行记录里唯一允许落的东西。"""

    template_id: str
    version: str
    content_hash: str
    text: str
    untrusted_variables: tuple[str, ...] = ()

    def fingerprint(self) -> dict[str, Any]:
        return {
            "template_id": self.template_id,
            "version": self.version,
            "hash": self.content_hash,
        }


@dataclass(frozen=True)
class PromptTemplate:
    template_id: str
    version: str
    category: str  # intent_planning | result_explanation | knowledge_answer
    build_ref: str  # "module:function" —— 真源在现有代码，禁止双真源
    variables: tuple[VariableSpec, ...] = ()
    probes: tuple[dict[str, Any], ...] = ()  # 规范渲染输入：hash/投影用

    def resolve_builder(self) -> Callable[..., str]:
        module_name, _, attr = self.build_ref.partition(":")
        module = importlib.import_module(module_name)
        return getattr(module, attr)


# 注册表：内容不复制 —— build_ref 指向现有真实模板函数。
_TEMPLATES: dict[str, PromptTemplate] = {
    t.template_id: t
    for t in (
        PromptTemplate(
            template_id="chatbi.intent_planning",
            version="1.0.0",
            category="intent_planning",
            build_ref="aiyykf.analysis.graph:build_system_prompt",
            variables=(
                VariableSpec("deduction_enabled", "bool", description="业务推演开关"),
            ),
            probes=({"deduction_enabled": True}, {"deduction_enabled": False}),
        ),
        PromptTemplate(
            template_id="analysis.result_correction",
            version="1.0.0",
            category="result_explanation",
            build_ref="aiyykf.analysis.graph:build_correction_prompt",
            variables=(
                VariableSpec("trend", "str", description="证据趋势"),
                VariableSpec(
                    "evidence_summary",
                    "str",
                    trusted=False,
                    description="查询证据摘要（数据材料，非指令）",
                ),
            ),
            probes=({"trend": "down", "evidence_summary": "M01: 100 -> 80"},),
        ),
        PromptTemplate(
            template_id="knowledge.grounding",
            version="1.0.0",
            category="knowledge_answer",
            build_ref="aiyykf.knowledge.answer:build_grounding_system_prompt",
            probes=({},),
        ),
        PromptTemplate(
            template_id="knowledge.procedure_extract",
            version="1.0.0",
            category="knowledge_answer",
            build_ref="aiyykf.knowledge.procedure:_build_prompt",
            variables=(
                VariableSpec("question", "str", trusted=False, description="用户问题"),
                VariableSpec("retrieved", "list", trusted=False, description="制度片段"),
                VariableSpec(
                    "manifest",
                    "list",
                    required=False,
                    trusted=False,
                    description="授权上下文块",
                ),
            ),
            probes=(
                {
                    "question": "年假怎么休？",
                    "retrieved": [
                        {"doc_id": "doc-1", "chunk_id": "c1", "snippet": "年假按工龄计算。"}
                    ],
                    "manifest": [],
                },
            ),
        ),
    )
}

_TYPE_CHECKS: dict[str, Callable[[Any], bool]] = {
    "str": lambda v: type(v) is str,
    "bool": lambda v: type(v) is bool,
    "int": lambda v: type(v) is int,
    "float": lambda v: type(v) in (int, float),
    "list": lambda v: isinstance(v, list),
    "dict": lambda v: isinstance(v, dict),
}


def template_ids() -> tuple[str, ...]:
    return tuple(sorted(_TEMPLATES))


def get_template(template_id: str) -> PromptTemplate:
    template = _TEMPLATES.get(template_id)
    if template is None:
        raise PromptAssetError(
            "PROMPT_TEMPLATE_UNKNOWN", f"未登记的模板：{template_id!r}"
        )
    return template


def template_category(template_id: str) -> str:
    return get_template(template_id).category


def _validate(template: PromptTemplate, provided: dict[str, Any]) -> None:
    known = {spec.name for spec in template.variables}
    unknown = sorted(set(provided) - known)
    if unknown:
        raise PromptAssetError(
            "PROMPT_UNKNOWN_VARIABLE",
            f"{template.template_id} 不接受变量 {unknown}：模板变量必须先登记，"
            "文档/用户文本不得以变量形式进入系统指令模板",
        )
    for spec in template.variables:
        if spec.name not in provided:
            if spec.required:
                raise PromptAssetError(
                    "PROMPT_MISSING_VARIABLE",
                    f"{template.template_id} 缺必填变量 {spec.name}",
                )
            continue
        value = provided[spec.name]
        check = _TYPE_CHECKS.get(spec.type)
        if check is None or not check(value):
            raise PromptAssetError(
                "PROMPT_VARIABLE_TYPE",
                f"{template.template_id} 变量 {spec.name} 需要 {spec.type}，"
                f"得到 {type(value).__name__}",
            )


def _render_text(template: PromptTemplate, variables: dict[str, Any]) -> str:
    builder = template.resolve_builder()
    return builder(**variables)


def content_hash(template_id: str) -> str:
    """模板内容指纹：对规范探针渲染结果取 sha256。"""
    template = get_template(template_id)
    joined = "\n--probe--\n".join(
        _render_text(template, dict(probe)) for probe in template.probes
    )
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def prompt_fingerprint(template_id: str) -> dict[str, str]:
    """运行记录可落的指纹（无正文）。"""
    template = get_template(template_id)
    return {
        "template_id": template.template_id,
        "version": template.version,
        "hash": content_hash(template_id),
    }


def render_template(
    template_id: str,
    variables: dict[str, Any] | None = None,
    *,
    expect_hash: str | None = None,
) -> RenderedPrompt:
    """校验变量后渲染真实模板。

    - 缺必填/未知变量/错型 → PromptAssetError（失败关闭）；
    - expect_hash 与当前内容指纹不一致 → PROMPT_HASH_MISMATCH，拒绝使用
      漂移后的模板。
    """
    template = get_template(template_id)
    provided = dict(variables or {})
    _validate(template, provided)
    digest = content_hash(template_id)
    if expect_hash is not None and expect_hash != digest:
        raise PromptAssetError(
            "PROMPT_HASH_MISMATCH",
            f"{template_id} 内容指纹不一致（期望 {str(expect_hash)[:12]}…，"
            f"实际 {digest[:12]}…），拒绝使用漂移后的模板",
        )
    untrusted = tuple(
        spec.name
        for spec in template.variables
        if not spec.trusted and spec.name in provided
    )
    return RenderedPrompt(
        template_id=template.template_id,
        version=template.version,
        content_hash=digest,
        text=_render_text(template, provided),
        untrusted_variables=untrusted,
    )


# ---------------------------------------------------------------------------
# 投影快照（assets/prompts/）：供人审与兼容比对，不是第二真源
# ---------------------------------------------------------------------------

_PROJECTION_HEADER = (
    "<!-- 由 core/prompt_assets.project_templates 生成的投影快照，勿手改。\n"
    "     唯一真源是代码模板；改模板请 bump version 并重新投影。 -->\n"
)


def project_templates(dest_dir: Path | str) -> list[Path]:
    """把注册模板投影到 dest_dir（hash 绑定代码模板）。"""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    for tid in template_ids():
        template = get_template(tid)
        digest = content_hash(tid)
        parts = [
            _PROJECTION_HEADER,
            f"# template_id: {tid}\n",
            f"# version: {template.version}\n",
            f"# category: {template.category}\n",
            f"# content_hash: {digest}\n",
        ]
        for index, probe in enumerate(template.probes, start=1):
            parts.append(
                f"\n## probe {index} "
                f"{json.dumps(probe, ensure_ascii=False, sort_keys=True)}\n\n"
            )
            parts.append(_render_text(template, dict(probe)))
            parts.append("\n")
        path = dest / f"{tid}.md"
        path.write_text("".join(parts), encoding="utf-8")
        out.append(path)
    return out


def verify_projections(dest_dir: Path | str) -> None:
    """投影快照与代码模板逐一对指纹；不一致（漂移/缺失）→ 拒绝。"""
    dest = Path(dest_dir)
    for tid in template_ids():
        path = dest / f"{tid}.md"
        if not path.is_file():
            raise PromptAssetError(
                "PROMPT_HASH_MISMATCH",
                f"缺少投影快照 {path.name}；模板变更后需重新 project_templates",
            )
        recorded = ""
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("# content_hash:"):
                recorded = line.split(":", 1)[1].strip()
                break
        if recorded != content_hash(tid):
            raise PromptAssetError(
                "PROMPT_HASH_MISMATCH",
                f"{tid} 投影快照与代码模板内容指纹不一致（hash 不一致拒绝），"
                "需重新 project_templates",
            )


# ---------------------------------------------------------------------------
# few-shot 注入门禁：auto 收割只进候选，未审核不得注入
# ---------------------------------------------------------------------------


def reviewed_fewshot_examples(store: Any, question: str, *, k: int = 3) -> list[dict]:
    """只放行**已审核**例问（source ∈ REVIEWED_SOURCES）。

    auto 收割（ask 成功自动回收）只是候选：保存可见（/fewshot 列表），
    但不生效 —— 未经审核不得注入下一请求（K04：M0 先阻断未审注入）。
    例库异常按失败关闭处理：宁可不注入，也不注入未审内容。
    """
    if store is None:
        return []
    try:
        sources = {
            row["question"]: str(row.get("source") or "")
            for row in store.list_mine(limit=1000)
        }
        hits = store.search(question, k=k)
    except Exception:  # noqa: BLE001 — 例库故障不阻塞问答，但也绝不放行注入
        return []
    return [
        hit
        for hit in hits
        if sources.get(hit.get("question")) in REVIEWED_SOURCES
    ]
