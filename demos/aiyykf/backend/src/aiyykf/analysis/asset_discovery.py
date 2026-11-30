"""M1-S02：业务术语、候选与歧义澄清（限定作用域的资产发现）。

业务只提问、不选物理视图。discover_assets(question, ctx, active_model) 把问句解析成：

- **候选指标**（业务名 + metric_id，来源：语义模型术语 / 指标目录名称与别名 /
  已激活例问）；
- **业务概念澄清**（同名异义 → 请用户在业务口径之间确认，绝不给物理视图）；
- **维度值别名**（线上/offline → channel=online/offline；地区词按当前数据范围过滤）。

硬规则（安全需求，不是产品偏好）：

1. **候选检索前授权/发布过滤** —— 只有当前权限可见的词、例问与 DM 来源
   进入检索；主题（语义模型）只缩小候选，绝不扩权。未授权/未注册资产的
   词与不存在的词**不可区分**（不泄漏存在性）。
2. **例问只用已激活状态**（fewshot 候选→审核→激活→撤回）：未审核/已撤回/
   配置失效的映射不注入、不据其自动定口径。
3. **同名异义必须业务澄清**，不任意选一张 DM；澄清选项只有业务口径名。
4. **未匹配返回「能力未提供」**；结果不含物理视图/SQL —— 模型没有、也不需要
   提交 view/SQL 的入口。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

__all__ = [
    "AssetDiscoveryError",
    "Clarification",
    "DimensionValue",
    "DiscoveryResult",
    "MetricCandidate",
    "discover_assets",
    "format_clarification",
]


class AssetDiscoveryError(ValueError):
    """资产发现的输入非法（缺模型/缺身份等）—— 失败关闭。"""


# ---------------------------------------------------------------------------
# 限定作用域的维度值别名表：只覆盖语义模型登记的公共维度，不做自由词表
# ---------------------------------------------------------------------------

DIMENSION_VALUE_ALIASES: dict[str, dict[str, str]] = {
    "channel": {
        "线上渠道": "online",
        "线上": "online",
        "online": "online",
        "线下渠道": "offline",
        "线下": "offline",
        "offline": "offline",
    },
    "region": {
        "华东": "CN-EAST",
        "cn-east": "CN-EAST",
        "华西": "CN-WEST",
        "cn-west": "CN-WEST",
    },
}

# 维度名本身不是未知词（用户说"按渠道拆"是合法提问）
_DIMENSION_NAME_WORDS = ("渠道", "地区", "区域", "维度", "口径", "分组")

# 提问脚手架字符：剥掉后剩下的 CJK 片段才是"没识别出的业务词"
_SCAFFOLD_CHARS = frozenset(
    "0123456789abcdefghijklmnopqrstuvwxyz"
    " ,.，。？?！!、：:；;（）()【】[]{}<>《》~·…—-+=/*&#%@|\\\"'`_"
    "的了吗呢是为和与在有及或者请帮我想查询看看说下一下多少什么怎么样如何"
    "哪个哪些第从到至间共跟给对把上月年日周天期近最这那个本去今想知到按"
)

_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")


@dataclass(frozen=True)
class MetricCandidate:
    """候选指标 —— 只有业务身份：metric_id + 业务名，绝不含物理视图/SQL。"""

    metric_id: str
    label: str
    basis: str  # term | alias | fewshot
    evidence_word: str = ""


@dataclass(frozen=True)
class Clarification:
    """需要业务澄清的一项 —— 选项是业务口径名，不是物理视图。"""

    code: str  # ambiguous_term | unknown_word | capability_unavailable
    reason: str
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class DimensionValue:
    """已解析的维度值别名（只含当前授权可见的值）。"""

    dimension: str
    value: str
    word: str


@dataclass(frozen=True)
class DiscoveryResult:
    status: str  # matched | needs_clarification | capability_unavailable
    candidates: tuple[MetricCandidate, ...] = ()
    clarifications: tuple[Clarification, ...] = ()
    dimension_values: tuple[DimensionValue, ...] = ()

    def metric_ids(self) -> tuple[str, ...]:
        return tuple(c.metric_id for c in self.candidates)


#: active_model 参数本身就是**活动发布**的语义模型；调用方另有发布包时显式传 release。
_ACTIVE_MODEL_SENTINEL = SimpleNamespace(state="active")


def _visible(active_model: Any, ctx: Any, metric_id: str, release: Any) -> bool:
    """候选检索前的授权/发布过滤 —— 检索到了不等于授权。"""
    try:
        return active_model.lookup(metric_id, ctx, release) is not None
    except Exception:
        return False


def _region_visible(ctx: Any, code: str) -> bool:
    identity = getattr(ctx, "identity", None)
    scopes = frozenset(getattr(identity, "data_scopes", ()) or ())
    if not scopes:
        return False
    if "*" in scopes or "CN-ALL" in scopes:
        return True
    return code in scopes


def _metric_of(catalog: Any, metric_id: str) -> Any:
    """容错取目录条目：模型里的指标不一定在目录（自定义模型/组合目录）。"""
    metrics = getattr(catalog, "metrics", None)
    if isinstance(metrics, dict):
        return metrics.get(metric_id)
    return None


def _word_index(
    catalog: Any,
    active_model: Any,
    ctx: Any,
    release: Any,
    available_metric_ids: set[str] | None = None,
) -> dict[str, dict[str, str]]:
    """词 → {metric_id: basis}：只收**当前权限可见且已注册**的词。"""
    words: dict[str, dict[str, str]] = {}
    for word, mid in (getattr(active_model, "terms", None) or {}).items():
        if available_metric_ids is not None and str(mid) not in available_metric_ids:
            continue
        word = str(word).strip()
        if word and _visible(active_model, ctx, str(mid), release):
            words.setdefault(word, {})[str(mid)] = "term"
    for mid in active_model.metric_bindings:
        if available_metric_ids is not None and mid not in available_metric_ids:
            continue
        if not _visible(active_model, ctx, mid, release):
            continue
        metric = _metric_of(catalog, mid)
        if metric is None:
            continue
        for word in (metric.name, *(metric.aliases or ())):
            word = str(word).strip()
            if word:
                words.setdefault(word, {}).setdefault(mid, "alias")
    return words


def _remove_spans(text: str, words: list[str]) -> str:
    """最长优先地从文本里去掉已知词，返回剩余文本。"""
    out = text
    for word in sorted(words, key=len, reverse=True):
        if word:
            out = out.replace(word, " ")
    return out


def _unknown_words(text: str) -> tuple[str, ...]:
    """剥掉提问脚手架后剩下的 CJK 片段 = 没识别出的业务词。

    ASCII 物理标识/SQL 片段（dm_...、SELECT ...）**不回显** ——
    它们不是业务词，回显反而成了模型/用户提交 view/SQL 的通道。
    """
    stripped = "".join(ch for ch in text if ch not in _SCAFFOLD_CHARS)
    return tuple(_CJK_RUN_RE.findall(stripped))


def discover_assets(
    question: str,
    ctx: Any,
    active_model: Any,
    *,
    catalog: Any = None,
    fewshot: Any = None,
    release: Any = None,
    available_metric_ids: set[str] | None = None,
) -> DiscoveryResult:
    """M1-S02 入口：业务词发现与歧义澄清。

    返回候选指标/业务概念/澄清原因；同名异义给业务澄清而不是任选一张 DM；
    未匹配给「能力未提供」。结果只含业务身份 —— 不含物理视图/SQL。
    """
    if active_model is None:
        raise AssetDiscoveryError("discover_assets 需要活动语义模型")
    q = (question or "").strip().lower()
    if not q:
        return DiscoveryResult(
            status="capability_unavailable",
            clarifications=(
                Clarification(
                    code="capability_unavailable",
                    reason="能力未提供：没有可识别的业务问题",
                ),
            ),
        )
    if catalog is None:
        from ..core.assets import catalog_path
        from .catalog import load_catalog

        catalog = load_catalog(catalog_path())
    rel = release if release is not None else _ACTIVE_MODEL_SENTINEL

    words = _word_index(catalog, active_model, ctx, rel, available_metric_ids)
    registered = set(active_model.metric_bindings)
    if available_metric_ids is not None:
        registered &= available_metric_ids

    # —— 维度值别名（限定作用域）；地区值按数据范围过滤，不可见=当它不存在 ——
    dimension_values: list[DimensionValue] = []
    dim_words: list[str] = []
    for dimension, aliases in DIMENSION_VALUE_ALIASES.items():
        if dimension not in (getattr(active_model, "dimensions", None) or {}):
            continue
        for word, value in sorted(aliases.items(), key=lambda kv: -len(kv[0])):
            probe = word.lower()
            if probe not in q:
                continue
            if dimension == "region" and not _region_visible(ctx, value):
                continue  # 无权地区词与不存在的词不可区分（不泄漏存在性）
            dimension_values.append(DimensionValue(dimension=dimension, value=value, word=word))
            dim_words.append(probe)
            q = q.replace(probe, " ")

    # —— 词 → 指标：先授权/发布过滤（_word_index 内），再按词聚合 ——
    matched: dict[str, dict[str, str]] = {}
    for word in sorted(words, key=len, reverse=True):
        probe = word.lower()
        if probe in q:
            matched[word] = words[word]
            q = q.replace(probe, " ")

    candidates: dict[str, MetricCandidate] = {}
    clarifications: list[Clarification] = []
    ambiguous: dict[str, set[str]] = {}
    for word, mids in matched.items():
        ids = set(mids)
        if len(ids) > 1:
            ambiguous[word] = ids
            continue
        mid = next(iter(ids))
        metric = _metric_of(catalog, mid)
        candidates[mid] = MetricCandidate(
            metric_id=mid,
            label=metric.name if metric is not None else mid,
            basis=mids[mid],
            evidence_word=word,
        )

    # —— 已激活例问：可定口径（也先过滤：未注册/未授权的映射不注入）——
    example_ids: set[str] = set()
    if fewshot is not None:
        try:
            hits = fewshot.search_active(question, k=3)
        except Exception:
            hits = []
        for hit in hits:
            for mid in ((hit.get("spec") or {}).get("metric_ids") or []):
                mid = str(mid)
                if mid in registered and _visible(active_model, ctx, mid, rel):
                    example_ids.add(mid)

    for word, ids in ambiguous.items():
        pinned = example_ids & ids
        if len(pinned) == 1:
            # 已激活例问给定了业务口径 → 解除歧义（未审核/已撤回例问不注入）
            mid = next(iter(pinned))
            metric = _metric_of(catalog, mid)
            candidates[mid] = MetricCandidate(
                metric_id=mid,
                label=metric.name if metric is not None else mid,
                basis="fewshot",
                evidence_word=word,
            )
            continue
        metric_names = []
        for mid in sorted(ids):
            metric = _metric_of(catalog, mid)
            metric_names.append(metric.name if metric is not None else mid)
        clarifications.append(
            Clarification(
                code="ambiguous_term",
                reason=(
                    f"「{word}」在业务上可能指多个口径，请确认要查哪一种（业务口径，"
                    "不是底层数据表）"
                ),
                options=tuple(metric_names),
            )
        )
    # —— 未识别业务词（含无权词）→ 业务澄清；ASCII 物理标识不回显 ——
    unknown = _unknown_words(_remove_spans(q, _DIMENSION_NAME_WORDS))
    if unknown and (candidates or ambiguous):
        clarifications.append(
            Clarification(
                code="unknown_word",
                reason="存在未能识别的业务词，请换用业务口径名称或确认其含义",
                options=tuple(sorted(set(unknown))),
            )
        )

    if candidates and not clarifications:
        return DiscoveryResult(
            status="matched",
            candidates=tuple(candidates.values()),
            dimension_values=tuple(dimension_values),
        )
    if candidates or any(c.code == "ambiguous_term" for c in clarifications):
        return DiscoveryResult(
            status="needs_clarification",
            candidates=tuple(candidates.values()),
            clarifications=tuple(clarifications),
            dimension_values=tuple(dimension_values),
        )
    # 未匹配：能力未提供（无论词是否识别，一律同一结论 —— 不泄漏存在性）
    return DiscoveryResult(
        status="capability_unavailable",
        clarifications=(
            Clarification(
                code="capability_unavailable",
                reason="能力未提供：当前语义模型/权限范围内没有可查的对应指标",
            ),
        ),
    )


def format_clarification(result: DiscoveryResult) -> str:
    """把澄清/未提供结论拼成给用户看的业务文案（不含物理视图/SQL）。"""
    if result.status == "matched":
        names = "、".join(c.label for c in result.candidates)
        return f"已识别业务指标：{names}"
    parts: list[str] = []
    for c in result.clarifications:
        parts.append(c.reason)
        if c.options:
            parts.append("可选业务口径：" + "、".join(c.options))
    if result.candidates:
        parts.append(
            "候选业务口径：" + "、".join(c.label for c in result.candidates)
        )
    return "\n".join(parts) if parts else "能力未提供"
