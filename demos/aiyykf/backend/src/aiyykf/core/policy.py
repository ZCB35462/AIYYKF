"""Server policy: the ONE place where the hard caps live (A8).

Why this module exists
-------------------
`assets/catalogs/server-policy.yaml` was written in T13 and has been read
by **zero** lines of code since. The real caps lived in the `Budget()`
dataclass defaults, and the two sets of numbers disagreed:

    policy file : model 8  / tool 12 / turn 90s
    Budget()    : model 12 / tool 20 / turn 120s

That is not a documentation nit. A policy file that no code reads is a
promise, and a promise nobody enforces is worse than no policy at all:
it reads like a control that exists. A reviewer who greps for the
policy file finds nothing, which is the correct review outcome — but
the *fix* is not to delete the file, it is to make the file real.

So this module inverts the direction of authority:

    server-policy.yaml  ->  ServerPolicy  ->  Budget

The YAML is the source of truth. `Budget` becomes a plain carrier of
numbers that came from somewhere auditable, and its defaults become the
**fallback** used when the YAML is absent (a deployment that ships only
the code must still boot).

The tool allowlist is enforced too, not just declared: a tool that is
not on the allowlist is refused at the registry boundary with
`TOOL_NOT_ALLOWED` — the same shape as every other rejection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

__all__ = [
    "ServerPolicy",
    "load_server_policy",
    "load_server_policy_cached",
    "policy_budget",
    "policy_path",
]


# Cap name -> the Budget field it fills. Every cap in the policy file
# must appear here; a cap the code cannot honour is a lie in a file
# that claims to be the truth.
_CAP_FIELDS: tuple[str, ...] = (
    "max_model_requests_per_turn",
    "max_tool_calls_per_turn",
    "max_sql_executions_per_turn",
    "max_external_requests_per_turn",
    "max_turn_duration_seconds",
    "max_sql_duration_seconds",
    "max_sql_rows",
    "output_token_reserve",
    "max_evidence_tokens",
)


@dataclass(frozen=True)
class ServerPolicy:
    """The parsed server policy: hard caps + the tool allowlist."""

    version: str = "v1"
    caps: dict[str, int] = field(default_factory=dict)
    allowed_tools: tuple[str, ...] = ()
    denied_tools: tuple[str, ...] = ()
    source: str = ""

    def allows(self, tool_name: str) -> bool:
        """Whether a tool may run under this policy.

        An empty allowlist means "no restriction recorded" — that is the
        fallback mode for a deployment without the policy file. It must
        NOT mean "nothing is allowed": an empty list would silently stop
        every tool, which is a far worse failure than being permissive.
        """
        if not self.allowed_tools:
            return True
        return tool_name in self.allowed_tools

    def cap(self, name: str) -> int | None:
        return self.caps.get(name)


def policy_path(name: str = "server-policy.yaml") -> Path:
    """Path to the packaged server policy YAML."""
    from .assets import resolve_asset_dir

    return resolve_asset_dir("catalogs", name)


def load_server_policy(path: Path | str | None = None) -> ServerPolicy:
    """Load the server policy from YAML.

    A missing file yields an empty policy: the caller then falls back to
    the `Budget` defaults. That fallback is deliberate and documented —
    the code must boot on a deployment that ships only the package.
    """
    target = Path(path) if path is not None else policy_path()
    if not target.is_file():
        return ServerPolicy()
    try:
        raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 — a broken policy must not crash boot
        return ServerPolicy(source=str(target))
    if not isinstance(raw, dict):
        return ServerPolicy(source=str(target))

    caps_raw = raw.get("budget_caps") or {}
    caps: dict[str, int] = {}
    if isinstance(caps_raw, dict):
        for key in _CAP_FIELDS:
            value = caps_raw.get(key)
            if value is None:
                continue
            try:
                caps[key] = int(value)
            except (TypeError, ValueError):
                continue

    tools_raw = raw.get("tools") or {}
    allowed: tuple[str, ...] = ()
    denied: tuple[str, ...] = ()
    if isinstance(tools_raw, dict):
        allowed = tuple(str(x) for x in (tools_raw.get("allowed") or ()))
        denied = tuple(str(x) for x in (tools_raw.get("denied") or ()))

    return ServerPolicy(
        version=str(raw.get("version") or "v1"),
        caps=caps,
        allowed_tools=allowed,
        denied_tools=denied,
        source=str(target),
    )

_POLICY_CACHE: dict[str, ServerPolicy] = {}


def load_server_policy_cached(path: Path | str | None = None) -> ServerPolicy:
    """Load the policy once per path.

    The policy file does not change while the process runs, so re-reading
    it per request would be waste. The cache is keyed by the resolved path
    so a test that points at a different file still gets its own policy.
    """
    target = Path(path) if path is not None else policy_path()
    key = str(target.resolve()) if target.exists() else str(target)
    cached = _POLICY_CACHE.get(key)
    if cached is None:
        cached = load_server_policy(target)
        _POLICY_CACHE[key] = cached
    return cached


def policy_budget(path: Path | str | None = None) -> "Budget":
    """The budget the server policy says to use.

    This is the entry point every runtime call site should use instead of
    ``Budget()``: it is what makes the policy file the source of truth
    rather than a comment.
    """
    from .settings import Budget

    return Budget.from_policy(load_server_policy_cached(path))


class ExternalRequestLimitExceeded(RuntimeError):
    """The turn made more outbound requests than the policy allows."""


class ExternalRequestBudget:
    """Counts outbound requests for one turn and refuses the ones over cap.

    A8: ``max_external_requests_per_turn`` was a number in a YAML file that
    nothing read. The cap matters because an outbound request is the one
    thing in this system that costs money and can hang: it is the only
    place where a runaway loop becomes an unbounded bill.

    The budget is deliberately fail-closed: an outbound request that would
    exceed the cap raises instead of being sent.
    """

    def __init__(self, limit: int, *, collector: Any = None, trace_id: str | None = None) -> None:
        self.limit = int(limit or 0)
        self.count = 0
        self._collector = collector
        self._trace_id = trace_id

    @property
    def exhausted(self) -> bool:
        return self.limit > 0 and self.count >= self.limit

    def allow(self) -> bool:
        """Reserve one outbound request. False when the cap is reached."""
        if self.limit > 0 and self.count >= self.limit:
            return False
        self.count += 1
        if self._collector is not None:
            try:
                self._collector.record_external_call(self._trace_id)
            except Exception:  # noqa: BLE001 — counting must never break a call
                pass
        return True

    def require(self) -> None:
        """Reserve one outbound request or raise."""
        if not self.allow():
            raise ExternalRequestLimitExceeded(
                f"external request budget exceeded ({self.limit} per turn)"
            )
