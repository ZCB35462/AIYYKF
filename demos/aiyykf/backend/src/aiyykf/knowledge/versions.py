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
from typing import Sequence

from .corpus import DocumentMeta


class VersionError(ValueError):
    """Invalid effective_range / applicability_event / transition_rule."""


@dataclass(frozen=True)
class EffectiveRange:
    """Inclusive calendar-date interval. ``None`` bounds are open."""

    start: date | None
    end: date | None
    raw: str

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
