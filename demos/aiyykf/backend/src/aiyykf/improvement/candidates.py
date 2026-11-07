"""Config candidate compilation: base+overrides → hash (T13)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..core.identity import Identity


class CandidateView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_hash: str
    revision: int
    compiled: dict[str, Any]
    created_by: str
    overrides: dict[str, Any] = Field(default_factory=dict)


def _canonical_json(data: dict[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def compile_candidate(
    base: dict[str, Any],
    overrides: dict[str, Any],
    identity: Identity,
) -> CandidateView:
    """Merge base+overrides, hash canonical JSON (SHA-256)."""
    compiled = {**base, **overrides}
    raw = _canonical_json(compiled)
    candidate_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return CandidateView(
        candidate_hash=candidate_hash,
        revision=1,
        compiled=compiled,
        created_by=identity.user_id,
        overrides=overrides,
    )
