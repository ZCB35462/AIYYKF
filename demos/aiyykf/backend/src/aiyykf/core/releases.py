"""Config release: compile → validate → activate/rollback (T13)."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .identity import Identity, authorize
from ..improvement.evaluation import EvaluationStore


class ReleaseBlocked(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class ReleaseManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release_id: str
    candidate_hash: str
    revision: int
    state: Literal["active", "rolled_back", "superseded"]
    created_by: str
    created_at: float
    previous_release_id: str | None = None


class ReleaseView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release_id: str
    candidate_hash: str
    revision: int
    state: str
    created_by: str
    created_at: float
    previous_release_id: str | None = None


@dataclass(frozen=True)
class PreparedPersistedModel:
    model: Any
    candidate_hash: str
    release_id: str
    revision: int
    created_by: str


class ReleaseService:
    """In-memory release lifecycle. Feedback/preferences survive rollback."""

    def __init__(self, evaluation_store: EvaluationStore | None = None) -> None:
        self._eval = evaluation_store or EvaluationStore()
        # M1 S04：语义模型候选（保存≠生效）与运行记录/缓存
        self._model_candidates: dict[str, dict[str, Any]] = {}
        self._prompt_candidates: dict[str, dict[str, Any]] = {}
        self._run_records: dict[str, dict[str, Any]] = {}
        self._run_cache: dict[str, Any] = {}
        self._releases: list[ReleaseManifest] = []
        self._revision = 0
        self._active_release_id: str | None = None
        self._feedback: dict[str, Any] = {}
        self._preferences: dict[str, Any] = {}

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def feedback(self) -> dict[str, Any]:
        return self._feedback

    @property
    def preferences(self) -> dict[str, Any]:
        return self._preferences

    def activate(
        self,
        candidate_hash: str,
        expected_base_revision: int,
        identity: Identity,
    ) -> ReleaseView:
        authorize(identity, "publish_config")

        if expected_base_revision != self._revision:
            raise ReleaseBlocked(
                "REVISION_MISMATCH",
                f"expected revision {expected_base_revision}, current {self._revision}",
            )

        if not self._eval.has_passing(candidate_hash):
            raise ReleaseBlocked(
                "JOB_NOT_SUCCEEDED",
                f"candidate {candidate_hash[:12]} has no successful validation job",
            )

        # supersede previous active
        if self._active_release_id:
            for i, r in enumerate(self._releases):
                if r.release_id == self._active_release_id and r.state == "active":
                    self._releases[i] = r.model_copy(update={"state": "superseded"})

        self._revision += 1
        release = ReleaseManifest(
            release_id=str(uuid.uuid4()),
            candidate_hash=candidate_hash,
            revision=self._revision,
            state="active",
            created_by=identity.user_id,
            created_at=time.time(),
            previous_release_id=self._active_release_id,
        )
        self._releases.append(release)
        self._active_release_id = release.release_id
        return _to_view(release)

    def rollback(
        self,
        release_id: str,
        expected_base_revision: int,
        identity: Identity,
    ) -> ReleaseView:
        """Undo the currently active release_id and restore its predecessor."""
        authorize(identity, "publish_config")

        if expected_base_revision != self._revision:
            raise ReleaseBlocked(
                "REVISION_MISMATCH",
                f"expected revision {expected_base_revision}, current {self._revision}",
            )

        if release_id != self._active_release_id:
            raise ReleaseBlocked(
                "NOT_ACTIVE",
                f"release {release_id} is not the currently active release",
            )

        # find the release being undone
        target: ReleaseManifest | None = None
        for r in self._releases:
            if r.release_id == release_id:
                target = r
                break
        if target is None:
            raise ReleaseBlocked("NOT_FOUND", f"release {release_id} not found")

        # restore predecessor's candidate_hash
        prev_hash = target.previous_release_id
        if prev_hash is None:
            raise ReleaseBlocked("NOT_FOUND", "no previous release to roll back to")
        prev: ReleaseManifest | None = None
        for r in self._releases:
            if r.release_id == prev_hash:
                prev = r
                break
        if prev is None:
            raise ReleaseBlocked("NOT_FOUND", "previous release not found")

        # mark current active as rolled_back
        if self._active_release_id:
            for i, r in enumerate(self._releases):
                if r.release_id == self._active_release_id and r.state == "active":
                    self._releases[i] = r.model_copy(update={"state": "rolled_back"})

        # rollback does NOT delete feedback/preferences
        # (explicitly preserved — they live in self._feedback / self._preferences)

        self._revision += 1
        restored = ReleaseManifest(
            release_id=str(uuid.uuid4()),
            candidate_hash=prev.candidate_hash,
            revision=self._revision,
            state="active",
            created_by=identity.user_id,
            created_at=time.time(),
            previous_release_id=self._active_release_id,
        )
        self._releases.append(restored)
        self._active_release_id = restored.release_id
        return _to_view(restored)

    def list_releases(self) -> list[ReleaseView]:
        return [_to_view(r) for r in reversed(self._releases)]

    # —— M1 S04：语义模型候选 →验证→发布；发布包绑定与共享执行服务 ——

    def register_model_candidate(self, model: Any, *, saved_by: str = "") -> str:
        """登记语义模型候选。**保存≠生效**：不影响任何新请求。

        candidate_hash = 语义模型内容指纹（与受控计划的 model_hash 同源），
        发布后计划/运行按它绑定。"""
        from ..analysis.query_plan import _model_hash

        candidate_hash = _model_hash(model)
        self._model_candidates[candidate_hash] = {"model": model, "saved_by": saved_by}
        return candidate_hash

    def model_candidates(self) -> list[dict[str, Any]]:
        """候选清单（可追溯差异）；published 标记只描述当前是否生效。"""
        active_hash = self.active_release().candidate_hash if self.active_release() else None
        return [
            {
                "candidate_hash": digest,
                "saved_by": entry["saved_by"],
                "model_id": getattr(entry["model"], "id", ""),
                "revision": getattr(entry["model"], "revision", None),
                "published": digest == active_hash,
            }
            for digest, entry in sorted(self._model_candidates.items())
        ]

    def publish_model(
        self, candidate_hash: str, revision: int, identity: Identity
    ) -> ReleaseView:
        """发布语义模型候选 —— 复用 activate：评测门禁 + CAS；
        发布失败不替换当前，回滚后旧模型随旧发布包恢复。"""
        if candidate_hash not in self._model_candidates:
            raise ReleaseBlocked(
                "CANDIDATE_NOT_FOUND",
                f"候选 {candidate_hash[:12]}… 未登记 —— 未登记的候选不能发布",
            )
        return self.activate(candidate_hash, revision, identity)

    def active_release(self) -> ReleaseView | None:
        if not self._active_release_id:
            return None
        for release in reversed(self._releases):
            if release.release_id == self._active_release_id and release.state == "active":
                return _to_view(release)
        return None

    def active_model(self) -> Any | None:
        """活动发布包绑定的语义模型；候选未发布不生效（返回 None）。"""
        release = self.active_release()
        if release is None:
            return None
        entry = self._model_candidates.get(release.candidate_hash)
        return entry["model"] if entry else None

    def install_persisted_model(
        self,
        model: Any,
        *,
        release_id: str,
        revision: int,
        created_by: str,
    ) -> ReleaseView:
        """Restore a validated model from the persisted semantic catalog.

        This path is used only after the admin semantic-catalog store has
        validated and snapshotted the model. It avoids fabricating evaluation
        evidence while still making the persisted release available to the
        shared execution service.
        """
        return self.commit_persisted_model(
            self.prepare_persisted_model(
                model, release_id=release_id, revision=revision, created_by=created_by
            )
        )

    def prepare_persisted_model(
        self,
        model: Any,
        *,
        release_id: str,
        revision: int,
        created_by: str,
    ) -> PreparedPersistedModel:
        from ..analysis.query_plan import _model_hash
        return PreparedPersistedModel(
            model=model,
            candidate_hash=_model_hash(model),
            release_id=release_id,
            revision=max(self._revision + 1, int(revision)),
            created_by=created_by,
        )

    def commit_persisted_model(self, prepared: PreparedPersistedModel) -> ReleaseView:
        self._model_candidates[prepared.candidate_hash] = {
            "model": prepared.model,
            "saved_by": prepared.created_by,
        }
        if self._active_release_id:
            for index, release in enumerate(self._releases):
                if release.release_id == self._active_release_id and release.state == "active":
                    self._releases[index] = release.model_copy(
                        update={"state": "superseded"}
                    )
        self._revision = prepared.revision
        manifest = ReleaseManifest(
            release_id=prepared.release_id,
            candidate_hash=prepared.candidate_hash,
            revision=self._revision,
            state="active",
            created_by=prepared.created_by,
            created_at=time.time(),
            previous_release_id=self._active_release_id,
        )
        self._releases.append(manifest)
        self._active_release_id = prepared.release_id
        return _to_view(manifest)

    # —— M2 O04：Prompt 候选 → 验证 → 发布 → 回滚（沿用同一条发布链） ——

    def register_prompt_candidate(
        self, prompt_hash: str, payload: dict[str, Any], *, saved_by: str = ""
    ) -> str:
        """登记 Prompt 候选。**保存≠生效**：不影响任何活动请求。"""
        self._prompt_candidates[str(prompt_hash)] = {
            "payload": dict(payload),
            "saved_by": saved_by,
        }
        return str(prompt_hash)

    def prompt_candidates(self) -> list[dict[str, Any]]:
        active_hash = (
            self.active_release().candidate_hash if self.active_release() else None
        )
        return [
            {
                "prompt_hash": digest,
                "saved_by": entry["saved_by"],
                "published": digest == active_hash,
                **entry["payload"],
            }
            for digest, entry in sorted(self._prompt_candidates.items())
        ]

    def publish_prompt_candidate(
        self, prompt_hash: str, revision: int, identity: Identity
    ) -> ReleaseView:
        """发布 Prompt 候选 —— 复用 activate：验证证据 + revision CAS；
        未通过评测的候选不能发布，失败发布不替换现行。"""
        if prompt_hash not in self._prompt_candidates:
            raise ReleaseBlocked(
                "CANDIDATE_NOT_FOUND",
                f"Prompt 候选 {prompt_hash[:12]}… 未登记 —— 未登记的候选不能发布",
            )
        return self.activate(prompt_hash, revision, identity)

    def active_prompt(self) -> dict[str, Any] | None:
        """活动发布包绑定的 Prompt 候选载荷；候选未发布不生效。"""
        release = self.active_release()
        if release is None:
            return None
        entry = self._prompt_candidates.get(release.candidate_hash)
        return dict(entry["payload"]) if entry else None

    def run(
        self,
        plan: Any,
        active_release: Any,
        identity: Identity,
        *,
        database_path: Any,
        dataset_id: str = "unknown",
    ) -> Any:
        """受控计划的**共享执行服务**（HTTP/MCP/追问/历史/反向找数同一入口）。

        每次运行固定 model/catalog/caliber/DM-definition/quality/dataset/permission
        七类指纹（Review Focus #5）：视图下线/定义或口径变更 → 旧计划立即失效；
        权限修订 → 旧计划/旧 run 即时阻断。缓存 key 带当前授权与数据依赖。
        技术 SQL 不进业务响应。"""
        from ..analysis.query_plan import (
            _model_hash,
            _version_fingerprint,
            compile_plan,
            execute_plan,
        )
        from ..analysis.reconcile import reconcile

        authorize(identity, "run_analysis")
        if active_release is None or getattr(active_release, "state", None) != "active":
            raise ReleaseBlocked(
                "NOT_PUBLISHED", "没有活动发布包 —— 未发布配置不生效"
            )
        model = self.active_model()
        if model is None or _model_hash(model) != plan.model_hash:
            raise ReleaseBlocked(
                "PLAN_NOT_PUBLISHED",
                "计划绑定的语义模型未发布或已被替换 —— 不执行（候选未发布不生效）",
            )
        used = tuple(
            dict.fromkeys(
                [
                    *[q.metric_id for q in plan.view_queries],
                    *[s.metric_id for s in plan.derived_steps],
                ]
            )
        )
        if _version_fingerprint(
            model,
            used,
            getattr(plan, "scope_groups", None),
            bool(getattr(plan, "scope_denied", False)),
        ) != plan.version_fingerprint:
            raise ReleaseBlocked("PLAN_STALE", "计划依赖已变更，请重建计划")
        if not set(plan.permissions) <= set(identity.data_scopes):
            raise ReleaseBlocked("PERMISSION_REVISED", "授权已收窄，旧计划不可执行")
        from ..analysis.capabilities import check_query_capabilities
        from ..analysis.query_spec import QuerySpec, ValidationException
        from ..core.contracts import RequestContext
        from ..core.settings import Budget
        from ..analysis.catalog import load_catalog
        from ..core.assets import catalog_path
        try:
            check_query_capabilities(QuerySpec(metric_ids=list(used), period=dict(plan.period),
                    group_by=list(plan.align_dimensions)),
                RequestContext(identity=identity, release_id=active_release.release_id,
                    trace_id="capability-check", budget=Budget()),
                database_path, load_catalog(catalog_path()))
        except ValidationException as exc:
            raise ReleaseBlocked(exc.code, exc.message) from exc
        fingerprints = self._run_fingerprints(plan, used, model, identity, dataset_id)
        from ..analysis.capabilities import dataset_fingerprint
        fingerprints["dataset_content"] = dataset_fingerprint(database_path)
        cache_key = _sha(
            json.dumps(fingerprints, sort_keys=True)
            + json.dumps(dict(plan.period), sort_keys=True)
        )
        cached = self._run_cache.get(cache_key)
        if cached is not None:
            return cached

        run_id = f"run-{uuid.uuid4().hex[:12]}"
        queries = compile_plan(plan)
        sides = execute_plan(plan, queries, database_path=database_path)
        reconciled = reconcile(sides, plan, run_id=run_id)
        result = self._to_analysis_result(
            plan, used, model, reconciled, fingerprints, run_id
        )
        self._run_records[result.run_id] = {
            "result": result,
            "fingerprints": dict(fingerprints),
        }
        self._run_cache[cache_key] = result
        return result

    def run_fingerprints(self, run_id: str) -> dict[str, str] | None:
        entry = self._run_records.get(run_id)
        return dict(entry["fingerprints"]) if entry else None

    def restore_run(self, run_id: str, identity: Identity) -> Any:
        """恢复历史 run —— 授权修订后旧 run **不能**在新授权下恢复。"""
        authorize(identity, "run_analysis")
        entry = self._run_records.get(run_id)
        if entry is None:
            raise ReleaseBlocked("RUN_NOT_FOUND", "找不到该 run（可能不属于本执行服务）")
        if entry["fingerprints"]["permission"] != _permission_fingerprint(identity):
            raise ReleaseBlocked(
                "PERMISSION_REVISED", "授权已修订 —— 旧 run 不能在新授权下恢复"
            )
        return entry["result"]

    def _run_fingerprints(
        self, plan: Any, used: tuple[str, ...], model: Any, identity: Identity, dataset_id: str
    ) -> dict[str, str]:
        from ..analysis.catalog import load_catalog
        from ..core.assets import catalog_path
        from ..core.data_products import load_data_products
        from ..data.dm_views import published_view_fingerprints

        catalog = load_catalog(catalog_path())
        products = load_data_products()
        return {
            "model": str(plan.model_hash),
            "catalog": _sha(
                "|".join(
                    sorted(
                        f"{m}:{catalog.metrics[m].versions[-1].semver}"
                        for m in used
                        if m in catalog.metrics
                    )
                )
            ),
            "caliber": _sha(
                "|".join(
                    sorted(
                        f"{m}:{model.metric_bindings[m].caliber_version}"
                        for m in used
                        if m in model.metric_bindings
                    )
                )
            ),
            "dm_definition": _sha(str(sorted(published_view_fingerprints().items()))),
            "quality": _sha(
                "|".join(
                    sorted(
                        {
                            rule
                            for m in used
                            for p in products.for_metric(m)
                            for rule in p.contract.quality_gate
                        }
                    )
                )
            ),
            "dataset": str(dataset_id),
            "permission": _permission_fingerprint(identity),
        }

    @staticmethod
    def _to_analysis_result(
        plan: Any,
        used: tuple[str, ...],
        model: Any,
        reconciled: Any,
        fingerprints: dict[str, str],
        run_id: str,
    ) -> Any:
        from ..analysis.catalog import load_catalog
        from ..core.assets import catalog_path
        from ..core.contracts import AnalysisResult

        catalog = load_catalog(catalog_path())
        status = {
            "completed": "completed",
            "insufficient_evidence": "insufficient_evidence",
            "partial_failure": "insufficient_evidence",
        }.get(reconciled.status, "insufficient_evidence")
        if not reconciled.rows and not any(
            v is not None for v in reconciled.totals.values()
        ):
            status = "no_data"
        return AnalysisResult(
            result_id=f"res-{uuid.uuid4().hex[:12]}",
            run_id=run_id,
            query_hash=_sha(json.dumps(fingerprints, sort_keys=True)),
            dataset_id=str(fingerprints["dataset"]),
            catalog_version=str(getattr(catalog, "version", "")),
            metric_definitions={
                m: catalog.metrics[m].name for m in used if m in catalog.metrics
            },
            rows=[
                {
                    "dims": dict(r.dims),
                    "values": dict(r.values),
                    "present": dict(r.present),
                    "derived": dict(r.derived),
                }
                for r in reconciled.rows
            ],
            totals=dict(reconciled.totals),
            period_or_as_of=dict(plan.period),
            scope_summary=(
                f"受控计划：{len(used)} 指标 × {len(plan.align_dimensions)} 维度（左闭右开）"
            ),
            status=status,
            limitations=list(reconciled.limitations),
            record_refs=[],
            data_cutoff=(
                reconciled.watermarks.get("dm_cash")
                or reconciled.watermarks.get("dm_cash_daily")
                or None
            ),
            source_routes=list(plan.source_routes),
            metric_versions={
                m: model.metric_bindings[m].caliber_version
                for m in used
                if m in model.metric_bindings
            },
            compiled_sql=None,  # 技术 SQL 不进业务响应
        )


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _permission_fingerprint(identity: Identity) -> str:
    """授权指纹：用户 + grant_revision + 数据范围。缓存与恢复都绑它。"""
    scopes = sorted(frozenset(getattr(identity, "data_scopes", ()) or ()))
    return _sha(
        f"{getattr(identity, 'user_id', '')}:"
        f"{getattr(identity, 'grant_revision', 0)}:{scopes}"
    )


def _to_view(m: ReleaseManifest) -> ReleaseView:
    return ReleaseView(**m.model_dump())
