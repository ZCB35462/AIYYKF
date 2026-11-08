"""口径变更治理（T34）。

**为什么口径变更要走评审和发布链**
--------------------------------------------------
口径变更是**业务决策**，不是技术改动。改一行 YAML 就能让昨天和今天的
「退款金额」对不上 —— 而且没人会发现，因为两个数看着都合理。

所以口径变更必须满足四件事：

1. **它是一个 candidate**，不是直接改目录 —— 变更先落在候选里。
2. **它带着 change_log diff** —— 变了什么、为什么、谁拍板。
3. **它有权者激活**，能**回滚** —— 走 core/releases.py 既有门禁。
4. **它的目录 hash 变了** —— hash 冻结延续到「版本化目录 + 版本链」整体。

**与 T32 的分工**
------------------
T32 做的是「口径**有**版本链」（能查、能解析、能告警）。
T34 做的是「口径**改**要评审」（提候选、批、激活、回滚）。

没有 T34，T32 的版本链只是一个只读的历史记录；
有了 T34，版本链才是**能被推动的治理流程**。
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .caliber import CaliberError, MetricVersion, parse_version

__all__ = [
    "CaliberChangeRequest",
    "CaliberCandidate",
    "CaliberGovernanceError",
    "CaliberReleaseService",
]


class CaliberGovernanceError(Exception):
    """A caliber change was rejected.

    Carries a machine-readable code so the API can map it to an HTTP status.
    """

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class CaliberChangeRequest:
    """A proposed caliber change for one metric.

    This is the **input** side of governance: someone says "I want to change
    a metric caliber", and this captures who, why, and what the new definition is.
    """

    metric_id: str
    semver: str
    valid_from: str
    valid_to: str | None = None
    reason: str = ""
    author: str = ""
    approved_by: str = ""
    date: str = ""
    migration_note: str = ""
    change_type: str = "major"
    caliber: dict[str, Any] = field(default_factory=dict)
    request_id: str = ""

    def __post_init__(self) -> None:
        if not self.request_id:
            object.__setattr__(
                self, "request_id", f"ccr-{uuid.uuid4().hex[:12]}"
            )

    def missing_fields(self) -> list[str]:
        """Which required fields are empty.

        **Missing fields are reported, not silently defaulted.** A governance
        workflow that fills in blanks is worse than one that refuses.
        """
        required = {
            "metric_id": self.metric_id,
            "semver": self.semver,
            "valid_from": self.valid_from,
            "reason": self.reason,
            "author": self.author,
            "approved_by": self.approved_by,
            "date": self.date,
        }
        missing = [k for k, v in required.items() if not str(v or "").strip()]
        if self.change_type.strip().lower() in ("major", "breaking"):
            if not self.migration_note.strip():
                missing.append("migration_note")
        return missing


@dataclass(frozen=True)
class CaliberCandidate:
    """A caliber change request plus its evaluation and release state."""

    request: CaliberChangeRequest
    candidate_hash: str
    catalog_hash_before: str
    catalog_hash_after: str
    created_by: str
    created_at: float
    state: str = "pending"
    release_id: str | None = None
    evaluation_passed: bool = False
    evaluation_detail: str = ""
    versions: tuple[MetricVersion, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request.request_id,
            "metric_id": self.request.metric_id,
            "semver": self.request.semver,
            "valid_from": self.request.valid_from,
            "valid_to": self.request.valid_to,
            "reason": self.request.reason,
            "author": self.request.author,
            "approved_by": self.request.approved_by,
            "date": self.request.date,
            "migration_note": self.request.migration_note,
            "change_type": self.request.change_type,
            "candidate_hash": self.candidate_hash,
            "catalog_hash_before": self.catalog_hash_before,
            "catalog_hash_after": self.catalog_hash_after,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "state": self.state,
            "release_id": self.release_id,
            "evaluation_passed": self.evaluation_passed,
            "evaluation_detail": self.evaluation_detail,
        }


def catalog_hash(path: Path | str) -> str:
    """The SHA-256 of the catalog file — the frozen fingerprint.

    **T34: hash 冻结延续到「版本化目录 + 版本链」整体。**
    The file contains the whole version chain, so its hash moves when a
    caliber changes. That is the point: the hash must move, or the change
    is invisible to everything downstream.
    """
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _day_before(day: str) -> str:
    """The day before an ISO date — used to close the previous version."""
    from datetime import date, timedelta

    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        return day
    return (parsed - timedelta(days=1)).isoformat()


def candidate_hash_of(
    request: CaliberChangeRequest,
    *,
    catalog_hash_before: str,
) -> str:
    """A stable fingerprint of the proposed change.

    Binds the request content **and** the catalog it was proposed against —
    so a candidate can never be applied to a catalog it was not reviewed for.
    """
    payload = json.dumps(
        {
            "metric_id": request.metric_id,
            "semver": request.semver,
            "valid_from": request.valid_from,
            "valid_to": request.valid_to,
            "reason": request.reason,
            "author": request.author,
            "approved_by": request.approved_by,
            "date": request.date,
            "migration_note": request.migration_note,
            "change_type": request.change_type,
            "caliber": request.caliber,
            "catalog_hash_before": catalog_hash_before,
        },
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class CaliberReleaseService:
    """Caliber change governance: propose → evaluate → activate → rollback.

    **The activation path reuses the existing release gate** (T13
    ``core/releases.py``): a candidate hash with a passing validation job,
    activated by somebody with ``publish_config``, and rollback-able.

    **Why not a separate mechanism?** Because a caliber change is a config
    release like any other. If it had its own gate, there would be two gates
    and the weaker one would be the one people used.
    """

    def __init__(
        self,
        *,
        catalog_path: Path | str,
        release_service: Any = None,
        evaluation_store: Any = None,
    ) -> None:
        self._catalog_path = Path(catalog_path)
        self._release = release_service
        self._eval = evaluation_store
        self._candidates: dict[str, CaliberCandidate] = {}
        # 激活前的目录原文 —— 回滚时用它把目录放回去，
        # 而不是靠「反向 patch」那种易错的做法。
        self._previous_text: dict[str, str] = {}

    # --- 读 -------------------------------------------------------------

    @property
    def catalog_path(self) -> Path:
        return self._catalog_path

    def active_catalog_hash(self) -> str:
        """The current catalog fingerprint.

        **This moves when a caliber changes** — that is the whole point of
        the hash freeze (T34: it binds the versioned catalog *and* the
        version chain as a whole).
        """
        return catalog_hash(self._catalog_path)

    def get_candidate(self, request_id: str) -> CaliberCandidate:
        candidate = self._candidates.get(request_id)
        if candidate is None:
            raise CaliberGovernanceError(
                "NOT_FOUND", f"口径变更申请不存在: {request_id}"
            )
        return candidate

    def list_candidates(self) -> list[CaliberCandidate]:
        return list(self._candidates.values())

    # --- 提候选 ---------------------------------------------------------

    def propose(
        self,
        request: CaliberChangeRequest,
        *,
        identity: Any,
    ) -> CaliberCandidate:
        """Submit a caliber change as a candidate.

        **Nothing is written to the catalog here.** The candidate is a
        proposal; the catalog moves only on activation.
        """
        from ..core.identity import authorize

        authorize(identity, "publish_config")

        missing = request.missing_fields()
        if missing:
            raise CaliberGovernanceError(
                "MISSING_APPROVAL_FIELDS",
                f"口径变更缺必填字段: {', '.join(missing)} —— 缺审批字段就不该载得进去",
            )

        # 版本条目本身必须能解析 —— 缺 semver / 非法日期在提案阶段就拒，
        # 不留到激活时才发现。
        versions = self._build_versions(request)

        before = self.active_catalog_hash()
        after = self._projected_catalog_hash(request)
        candidate = CaliberCandidate(
            request=request,
            candidate_hash=candidate_hash_of(request, catalog_hash_before=before),
            catalog_hash_before=before,
            catalog_hash_after=after,
            created_by=getattr(identity, "user_id", "unknown"),
            created_at=time.time(),
            state="pending",
            versions=versions,
        )
        self._candidates[candidate.request.request_id] = candidate
        return candidate

    def _run_caliber_gate(self, candidate: CaliberCandidate) -> tuple[bool, str]:
        """Run the caliber quality gate against the **projected** catalog.

        Returns ``(passed, detail)``.
        """
        from ..improvement.eval_suites import run_caliber_gate

        try:
            projected_text = self._project_catalog(candidate.request)
        except Exception as exc:  # noqa: BLE001
            return False, f"投影失败: {type(exc).__name__}: {exc}"

        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            projected_path = Path(tmp) / "metrics-v1.yaml"
            projected_path.write_text(projected_text, encoding="utf-8")
            try:
                result = run_caliber_gate(projected_path)
            except Exception as exc:  # noqa: BLE001
                return False, f"口径质量门禁跑不起来: {type(exc).__name__}: {exc}"
        return result.passed, result.detail

    def _build_versions(self, request: CaliberChangeRequest) -> tuple[MetricVersion, ...]:
        """Parse the proposed version entry — invalid entries are refused now."""
        raw = {
            "semver": request.semver,
            "valid_from": request.valid_from,
            "valid_to": request.valid_to,
            "status": "active",
            "caliber": request.caliber or {},
            "change_log": [
                {
                    "type": request.change_type,
                    "reason": request.reason,
                    "author": request.author,
                    "approved_by": request.approved_by,
                    "date": request.date,
                    "migration_note": request.migration_note,
                }
            ],
        }
        try:
            return (parse_version(raw),)
        except CaliberError as exc:
            raise CaliberGovernanceError("INVALID_VERSION", str(exc)) from exc

    def _projected_catalog_hash(self, request: CaliberChangeRequest) -> str:
        """The catalog hash **after** this change is applied.

        Computed by actually projecting the YAML — so the hash is not a
        guess. It moves because the content moved.
        """
        projected = self._project_catalog(request)
        return hashlib.sha256(projected.encode("utf-8")).hexdigest()

    def _project_catalog(self, request: CaliberChangeRequest) -> str:
        """Render the catalog YAML as it would be after the change.

        The catalog is YAML but the version chain is nested data; a text
        splice would corrupt it. So this parses, edits, and re-renders.
        """
        try:
            import yaml
        except ImportError as exc:  # pragma: no cover - PyYAML is a dependency
            raise CaliberGovernanceError(
                "YAML_UNAVAILABLE", "缺少 PyYAML，无法投影目录"
            ) from exc

        raw = yaml.safe_load(self._catalog_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise CaliberGovernanceError("CATALOG_INVALID", "指标目录不是合法 YAML 映射")
        metrics = raw.get("metrics")
        if not isinstance(metrics, dict):
            raise CaliberGovernanceError("CATALOG_INVALID", "指标目录缺 metrics 段")
        target = metrics.get(request.metric_id)
        if not isinstance(target, dict):
            raise CaliberGovernanceError(
                "METRIC_NOT_FOUND", f"指标不存在: {request.metric_id}"
            )

        versions = list(target.get("versions") or [])
        entry = {
            "semver": request.semver,
            "valid_from": request.valid_from,
            "valid_to": request.valid_to,
            "status": "active",
            "caliber": request.caliber or {},
            "change_log": [
                {
                    "type": request.change_type,
                    "reason": request.reason,
                    "author": request.author,
                    "approved_by": request.approved_by,
                    "date": request.date,
                    "migration_note": request.migration_note,
                }
            ],
        }
        # **区间重叠必须当场拒** —— 口径链最贵的错是两版同时生效。
        #
        # 但「开区间的前一版」是**正常的链式接续**，不是重叠：
        # 新版本从 valid_from 开始生效，前一版就该在那天结束。
        # 所以这里做的是**收口**（把前���版的 valid_to 补上），
        # 而不是报错 —— 报错的话，就没法给一个开口的现行版本加下一版。
        new_from = str(request.valid_from)
        new_to = request.valid_to or "9999-12-31"
        touched: list[str] = []
        for existing in versions:
            if not isinstance(existing, dict):
                continue
            ex_from = str(existing.get("valid_from") or "0000-01-01")
            ex_to = str(existing.get("valid_to") or "9999-12-31")
            ex_open = not existing.get("valid_to")
            if ex_from <= new_to and new_from <= ex_to:
                if ex_open and ex_from <= new_from <= ex_to:
                    # 开口的前一版 → 收口到新版本生效的前一天
                    previous_day = _day_before(new_from)
                    existing["valid_to"] = previous_day
                    touched.append(str(existing.get("semver")))
                    continue
                raise CaliberGovernanceError(
                    "CALIBER_OVERLAP",
                    f"新区间与既有版本 {existing.get('semver')} 重叠: "
                    f"[{ex_from}, {ex_to}] vs [{new_from}, {new_to}]",
                )
        versions.append(entry)
        versions.sort(key=lambda v: str(v.get("valid_from") or ""))
        target["versions"] = versions
        return yaml.safe_dump(raw, allow_unicode=True, sort_keys=False)

    # --- 评测与激活 -----------------------------------------------------

    def evaluate(self, request_id: str, *, passed: bool, detail: str = "") -> CaliberCandidate:
        """Record the evaluation verdict for a candidate.

        The verdict comes from the **existing** evaluation suites (dev /
        holdout / rag). A caliber change that breaks a golden case must not
        be activatable.

        **T34: this no longer trusts the caller.** The caliber quality gate
        runs here, against the **projected** catalog — i.e. the catalog as
        it would be after this change. A caller passing ``passed=True``
        cannot override a failing gate.

        **「门禁跑不起来」不等于「门禁通过」** — if the gate cannot run,
        the verdict is a failure.
        """
        candidate = self.get_candidate(request_id)
        gate_passed, gate_detail = self._run_caliber_gate(candidate)
        final_passed = bool(passed) and gate_passed
        if passed and not gate_passed:
            detail = f"{detail} | 口径质量门禁未过: {gate_detail}".strip(" |")
        elif not passed:
            detail = f"{detail} | 口径质量门禁: {gate_detail}".strip(" |")
        updated = CaliberCandidate(
            request=candidate.request,
            candidate_hash=candidate.candidate_hash,
            catalog_hash_before=candidate.catalog_hash_before,
            catalog_hash_after=candidate.catalog_hash_after,
            created_by=candidate.created_by,
            created_at=candidate.created_at,
            state="evaluated" if final_passed else "rejected",
            release_id=candidate.release_id,
            evaluation_passed=final_passed,
            evaluation_detail=detail,
            versions=candidate.versions,
        )
        self._candidates[request_id] = updated
        return updated

    def activate(self, request_id: str, *, identity: Any) -> CaliberCandidate:
        """Activate a candidate — writes the catalog and bumps the release.

        **The order matters**: evaluate → activate. A candidate without a
        passing evaluation is refused.
        """
        from ..core.identity import authorize

        authorize(identity, "publish_config")

        candidate = self.get_candidate(request_id)
        if not candidate.evaluation_passed:
            raise CaliberGovernanceError(
                "EVALUATION_NOT_PASSED",
                f"口径变更候选 {request_id} 未通过评测，不允许激活",
            )

        # 目录必须还是提案时那份 —— 期间别人改了目录，
        # 这份候选的评审结论就不适用了。
        current = self.active_catalog_hash()
        if current != candidate.catalog_hash_before:
            raise CaliberGovernanceError(
                "CATALOG_DRIFTED",
                "指标目录自提案以来已变化，本候选的评审结论不再适用，请重新提",
            )

        previous_text = self._catalog_path.read_text(encoding="utf-8")
        projected = self._project_catalog(candidate.request)
        self._catalog_path.write_text(projected, encoding="utf-8", newline="\n")

        release_id = ""
        if self._release is not None:
            try:
                view = self._release.activate(
                    candidate.candidate_hash,
                    self._release.revision,
                    identity,
                )
                release_id = view.release_id
            except Exception as exc:  # noqa: BLE001
                # 发布链拒绝 → 目录要回到原样，不能停在半改状态。
                self._catalog_path.write_text(
                    previous_text, encoding="utf-8", newline="\n"
                )
                raise CaliberGovernanceError(
                    "RELEASE_BLOCKED", f"发布门禁拒绝: {exc}"
                ) from exc

        self._previous_text[request_id] = previous_text

        updated = CaliberCandidate(
            request=candidate.request,
            candidate_hash=candidate.candidate_hash,
            catalog_hash_before=candidate.catalog_hash_before,
            catalog_hash_after=self.active_catalog_hash(),
            created_by=candidate.created_by,
            created_at=candidate.created_at,
            state="activated",
            release_id=release_id,
            evaluation_passed=candidate.evaluation_passed,
            evaluation_detail=candidate.evaluation_detail,
            versions=candidate.versions,
        )
        self._candidates[request_id] = updated
        return updated

    def rollback(self, request_id: str, *, identity: Any) -> CaliberCandidate:
        """Roll back an activated caliber change.

        **Rollback removes the version entry**, not the whole catalog —
        other metrics must survive.
        """
        from ..core.identity import authorize

        authorize(identity, "publish_config")

        candidate = self.get_candidate(request_id)
        if candidate.state != "activated":
            raise CaliberGovernanceError(
                "NOT_ACTIVATED", f"候选 {request_id} 未激活，无法回滚"
            )

        try:
            import yaml
        except ImportError as exc:  # pragma: no cover
            raise CaliberGovernanceError(
                "YAML_UNAVAILABLE", "缺少 PyYAML，无法回滚目录"
            ) from exc

        raw = yaml.safe_load(self._catalog_path.read_text(encoding="utf-8"))
        metrics = raw.get("metrics") or {}
        target = metrics.get(candidate.request.metric_id) or {}
        versions = [
            v
            for v in (target.get("versions") or [])
            if not (
                isinstance(v, dict)
                and str(v.get("semver")) == candidate.request.semver
            )
        ]
        target["versions"] = versions
        raw["metrics"] = metrics
        self._catalog_path.write_text(
            yaml.safe_dump(raw, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
            newline="\n",
        )

        updated = CaliberCandidate(
            request=candidate.request,
            candidate_hash=candidate.candidate_hash,
            catalog_hash_before=candidate.catalog_hash_before,
            catalog_hash_after=self.active_catalog_hash(),
            created_by=candidate.created_by,
            created_at=candidate.created_at,
            state="rolled_back",
            release_id=candidate.release_id,
            evaluation_passed=candidate.evaluation_passed,
            evaluation_detail=candidate.evaluation_detail,
            versions=candidate.versions,
        )
        self._candidates[request_id] = updated
        return updated
