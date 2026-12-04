"""S10 policy version applicability across effective dates.

Parses ``effective_range``, ``applicability_event``, and optional
``transition_rule`` from reviewed-corpus documents, and resolves which
versions apply at a given ``as_of`` date for a given event.
Overlapping ranges surface every match — conflicts are shown, not hidden.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Sequence

from .corpus import DocumentMeta, allowed_documents, version_id_for


class VersionError(ValueError):
    """Invalid effective_range / applicability_event / transition_rule."""


class VersionOverlapError(VersionError):
    """K02：同一文档多个版本的生效日期交叠 —— 明确异常，不静默取舍。"""


@dataclass(frozen=True)
class EffectiveRange:
    """Inclusive calendar-date interval. ``None`` bounds are open."""

    start: date | None
    end: date | None
    raw: str

    def overlaps(self, other: "EffectiveRange") -> bool:
        """两个生效区间是否重叠（闭区间；None 为开边界）。"""
        if self.start is not None and other.end is not None and self.start > other.end:
            return False
        if other.start is not None and self.end is not None and other.start > self.end:
            return False
        return True

    def contains(self, as_of: date) -> bool:
        if self.start is not None and as_of < self.start:
            return False
        if self.end is not None and as_of > self.end:
            return False
        return True


@dataclass(frozen=True)
class ApplicabilityEvent:
    raw: str
    alternatives: tuple[str, ...]

    def matches(self, event: str) -> bool:
        e = (event or "").strip()
        if not e:
            return True
        if e == self.raw.strip():
            return True
        return any(e == a or e in a or a in e for a in self.alternatives)


@dataclass(frozen=True)
class TransitionRule:
    raw: str


@dataclass(frozen=True)
class ApplicableVersion:
    doc: DocumentMeta
    effective_range: EffectiveRange
    applicability_event: ApplicabilityEvent
    transition_rule: TransitionRule | None


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_EVENT_SPLIT_RE = re.compile(r"或|/")


def _parse_date(token: str, source: str) -> date:
    token = token.strip()
    if not _DATE_RE.match(token):
        raise VersionError(f"invalid date {token!r} in {source}")
    try:
        return date.fromisoformat(token)
    except ValueError as exc:
        raise VersionError(f"invalid date {token!r} in {source}") from exc


def _parse_as_of(as_of: date | datetime | str) -> date:
    if isinstance(as_of, datetime):
        return as_of.date()
    if isinstance(as_of, date):
        return as_of
    text = str(as_of).strip()
    if "T" in text:
        text = text.split("T", 1)[0]
    return _parse_date(text, "as_of")


def effective_ranges_overlap(a: str, b: str) -> bool:
    """两个生效区间文本是否重叠（M2-O02 版本冲突判定）。

    无法解析的区间 **fail-closed 判为重叠** —— 拿不准就阻止发布，
    不允许两个解析不了的区间悄悄共存。
    """
    try:
        ra = parse_effective_range(a)
        rb = parse_effective_range(b)
    except VersionError:
        return True
    return ra.overlaps(rb)


def parse_effective_range(raw: str) -> EffectiveRange:
    """Parse ``start/end`` ISO dates. Endpoints are inclusive.

    Supported forms: ``YYYY-MM-DD/YYYY-MM-DD``, ``YYYY-MM-DD/`` (open end),
    ``/YYYY-MM-DD`` (open start).
    """
    text = (raw or "").strip()
    if "/" not in text:
        raise VersionError(f"effective_range must be start/end: {raw!r}")
    start_s, end_s = text.split("/", 1)
    start_s, end_s = start_s.strip(), end_s.strip()
    if not start_s and not end_s:
        raise VersionError(f"effective_range must bound at least one side: {raw!r}")
    start = _parse_date(start_s, raw) if start_s else None
    end = _parse_date(end_s, raw) if end_s else None
    if start is not None and end is not None and start > end:
        raise VersionError(f"effective_range start after end: {raw!r}")
    return EffectiveRange(start=start, end=end, raw=text)


def parse_applicability_event(raw: str) -> ApplicabilityEvent:
    """Parse event basis; alternatives are split on ``或`` / ``/``."""
    text = (raw or "").strip()
    if not text:
        raise VersionError("applicability_event must be non-empty")
    alts = tuple(a.strip() for a in _EVENT_SPLIT_RE.split(text) if a.strip())
    return ApplicabilityEvent(raw=text, alternatives=alts or (text,))


def parse_transition_rule(raw: str) -> TransitionRule | None:
    """Wrap optional transition-rule text. Empty → ``None``."""
    text = (raw or "").strip()
    if not text:
        return None
    return TransitionRule(raw=text)


def resolve_applicable(
    docs: Sequence[DocumentMeta],
    as_of: date | datetime | str,
    event: str | None = None,
) -> list[ApplicableVersion]:
    """Return every document version applicable at ``as_of`` for ``event``.

    All overlapping matches are returned so conflicts stay visible; callers
    must not silently collapse them to a single winner.
    """
    as_of_date = _parse_as_of(as_of)
    out: list[ApplicableVersion] = []
    for doc in docs:
        if doc.status in {'retired', 'withdrawn', 'draft', 'candidate', '废止', '已废止', '草稿'}:
            continue
        try:
            er = parse_effective_range(doc.effective_range)
        except VersionError:
            continue
        if not er.contains(as_of_date):
            continue
        try:
            ae = parse_applicability_event(doc.applicability_event)
        except VersionError:
            continue
        if event is not None and not ae.matches(event):
            continue
        tr = parse_transition_rule(getattr(doc, "transition_rule", "") or "")
        out.append(
            ApplicableVersion(
                doc=doc,
                effective_range=er,
                applicability_event=ae,
                transition_rule=tr,
            )
        )
    out.sort(key=lambda v: (v.effective_range.start or date.min, v.doc.version), reverse=True)
    return out


# --- K02：稳定 document_id + 独立 version_id + legacy alias 解析 -------------


def version_identity(doc: DocumentMeta) -> str:
    """稳定版本身份 doc_id@version（旧构造未填 version_id 时补齐）。"""
    return getattr(doc, "version_id", "") or version_id_for(doc.doc_id, doc.version)


def _ranges_overlap(a: EffectiveRange, b: EffectiveRange) -> bool:
    """双闭生效期是否交叠（None=开放端；共用边界日也算交叠）。"""
    if a.start is not None and b.end is not None and a.start > b.end:
        return False
    if b.start is not None and a.end is not None and b.start > a.end:
        return False
    return True


def ensure_disjoint_versions(docs: Sequence[DocumentMeta]) -> None:
    """同一 doc_id 的多个版本，生效日期不得交叠 —— 交叠抛 VersionOverlapError。

    不同文档之间的交叠是并列冲突，由 resolve_applicable 完整返回
    （展示不隐藏），不在此拒绝。
    """
    by_doc: dict[str, list[DocumentMeta]] = {}
    for doc in docs:
        by_doc.setdefault(doc.doc_id, []).append(doc)
    for doc_id, group in by_doc.items():
        if len(group) < 2:
            continue
        parsed: list[tuple[DocumentMeta, EffectiveRange]] = []
        for doc in group:
            try:
                parsed.append((doc, parse_effective_range(doc.effective_range)))
            except VersionError:
                continue
        for i, (a, ra) in enumerate(parsed):
            for b, rb in parsed[i + 1 :]:
                if _ranges_overlap(ra, rb):
                    raise VersionOverlapError(
                        f"document {doc_id} versions {a.version!r} and {b.version!r} "
                        f"have overlapping effective ranges "
                        f"({a.effective_range!r} vs {b.effective_range!r})"
                    )


def _split_ref(ref: str) -> tuple[str, str | None]:
    """历史引用拆成 (文档键, 版本键)：支持 doc@ver / doc@ver#3 / doc#3 / doc。"""
    text = (ref or "").strip()
    if not text:
        return "", None
    doc_part, _, _chunk = text.partition("#")
    doc_part = doc_part.strip()
    if "@" in doc_part:
        doc_key, _, ver = doc_part.partition("@")
        return doc_key.strip(), (ver.strip() or None)
    return doc_part, None


def resolve_version_ref(
    ref: str,
    docs: Sequence[DocumentMeta],
    *,
    version: str | None = None,
) -> DocumentMeta | None:
    """legacy alias 解析 —— 历史引用 → 精确版本；缺依赖/歧义/未知一律 None。

    支持的引用形态：
    - 新式 version_id：doc_id@version（可带 #chunk 后缀）
    - legacy：doc_id + version 参数
    - legacy：单一版本的裸 doc_id（唯一时才解析；多版本裸引用不猜版本，
      依赖不完整就是不可回放）
    """
    doc_key, ref_version = _split_ref(ref)
    if not doc_key:
        return None
    wanted = version if version is not None else ref_version
    candidates = [d for d in docs if d.doc_id == doc_key]
    if not candidates:
        return None
    if wanted is not None:
        matched = [d for d in candidates if d.version == wanted]
        return matched[0] if len(matched) == 1 else None
    return candidates[0] if len(candidates) == 1 else None


def replayable_version_ref(
    ref: str,
    docs: Sequence[DocumentMeta],
    ctx: Any,
    *,
    version: str | None = None,
) -> DocumentMeta | None:
    """历史引用回放：legacy alias 解析 + 旧版阅读权限校验。

    撤下版本的引用只对持有该版本 read_scopes 的身份可回放；
    缺依赖（解析不到）或无权一律 None —— 失败关闭，不回落别的版本。
    """
    doc = resolve_version_ref(ref, docs, version=version)
    if doc is None:
        return None
    if not allowed_documents(ctx, [doc]):
        return None
    return doc
