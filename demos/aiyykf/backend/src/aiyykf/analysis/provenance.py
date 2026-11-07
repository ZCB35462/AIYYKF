"""T08 provenance: evidence checks for Chinese口径/period/auth (minimal)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EvidenceCheck:
    ok: bool
    missing: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


def check_evidence(payload: dict[str, Any]) -> EvidenceCheck:
    """Require口径/期间/截止/授权字段。不自称通用事实验证器。"""
    required = ("metric_definitions", "period_or_as_of", "data_cutoff", "auth_scopes")
    missing = tuple(k for k in required if not payload.get(k))
    if missing:
        return EvidenceCheck(ok=False, missing=missing)
    return EvidenceCheck(
        ok=True,
        notes=("人工仍需核对业务口径是否与制度一致",),
    )
