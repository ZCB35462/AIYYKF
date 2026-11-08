"""T55: 反馈 → 候选评测集 → 转正回归。

**为什么这件事不是「做个反馈收集页面」那么浅**

反馈如果不回流到评测集，它就只是一个**工单系统**。
真正的闭环是：

    用户反馈「引用不相关」
        ↓
    自动进候选评测集（带原因标签，指向召回环节）
        ↓
    人工确认 → 转正为回归用例（进 rag_dev_cases.json 的扩展集）
        ↓
    之后的每次调参扫描都会跑它 —— **回归不通过就不许切配置**

**三个新反馈类型对应三个优化环节**

| 类型 | 指向哪个环节 | 该改什么 |
|---|---|---|
| `citation_irrelevant` 引用不相关 | **召回** | BM25 参数 / 分词 / 融合 / top_k |
| `context_truncated` 切断了上下文 | **切片** | 切片策略 / max_chars / overlap |
| `wrong_version` 口径/版本不对 | **版本** | effective_range / transition_rule |

**这三类必须分开** —— 它们指向完全不同的动作，
混在一起就只能「凭感觉改参数」。

**一条重要规矩**

**候选 ≠ 回归。**
候选评测集里的用例**还没有金标**，不能直接算指标。
只有人工确认过、标了金标的才转正进回归集。
**没金标的用例算出来的分数是假的。**

"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Sequence


class FeedbackKind(str, Enum):
    """**三类新增反馈** —— 各自指向一个优化环节。"""

    CITATION_IRRELEVANT = "citation_irrelevant"
    CONTEXT_TRUNCATED = "context_truncated"
    WRONG_VERSION = "wrong_version"

    @property
    def optimization_lane(self) -> str:
        """**这个反馈该改哪个环节。**"""
        return {
            FeedbackKind.CITATION_IRRELEVANT: "retrieval",
            FeedbackKind.CONTEXT_TRUNCATED: "chunking",
            FeedbackKind.WRONG_VERSION: "versioning",
        }[self]

    @property
    def label(self) -> str:
        return {
            FeedbackKind.CITATION_IRRELEVANT: "引用不相关",
            FeedbackKind.CONTEXT_TRUNCATED: "切断了上下文",
            FeedbackKind.WRONG_VERSION: "口径/版本不对",
        }[self]


class CandidateStatus(str, Enum):
    """候选用例的生命周期。"""

    PENDING = "pending"        # 刚进候选池，等人确认
    CONFIRMED = "confirmed"    # 人工确认 + 标了金标 → 转正进回归集
    REJECTED = "rejected"      # 人看过了，觉得不是真问题


@dataclass(frozen=True)
class CandidateCase:
    """一条候选评测用例。

    **没有金标之前不算数** —— `gold_doc_ids` / `gold_chunks` 为空时
    它只能进候选池，不能进回归集。
    """

    case_id: str
    question: str
    kind: FeedbackKind
    source_feedback_id: str
    created_at: str
    status: CandidateStatus = CandidateStatus.PENDING
    gold_doc_ids: tuple[str, ...] = ()
    gold_chunks: tuple[dict[str, Any], ...] = ()
    note: str = ""
    reviewed_by: str = ""

    @property
    def optimization_lane(self) -> str:
        """**这个用例该改哪个环节** —— 召回 / 切片 / 版本。"""
        return self.kind.optimization_lane

    @property
    def has_gold(self) -> bool:
        """**有没有金标** —— 没金标就不能进回归集。"""
        return bool(self.gold_doc_ids or self.gold_chunks)

    @property
    def can_promote(self) -> bool:
        """**能不能转正** —— 必须已确认且有金标。"""
        return self.status == CandidateStatus.CONFIRMED and self.has_gold

    def as_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "question": self.question,
            "kind": self.kind.value,
            "kind_label": self.kind.label,
            "optimization_lane": self.kind.optimization_lane,
            "source_feedback_id": self.source_feedback_id,
            "created_at": self.created_at,
            "status": self.status.value,
            "gold_doc_ids": list(self.gold_doc_ids),
            "gold_chunks": [dict(g) for g in self.gold_chunks],
            "note": self.note,
            "reviewed_by": self.reviewed_by,
            "has_gold": self.has_gold,
            "can_promote": self.can_promote,
        }


@dataclass(frozen=True)
class PromotionResult:
    """转正结果。**转正了不等于立刻生效** —— 还要跑回归。"""

    case_id: str
    promoted: bool
    reason: str = ""
    regression_path: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "promoted": self.promoted,
            "reason": self.reason,
            "regression_path": self.regression_path,
        }



class CandidateEvalStore:
    """候选评测集存储。

    **默认在内存里** —— 候选池是「还没确认的东西」，
    丢了不该影响已转正的回归集。

    落盘用 `save` / `load`（JSONL），供 CI 归档。
    """

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else None
        self._cases: dict[str, CandidateCase] = {}

    # -- 写入 ----------------------------------------------------------------

    def add(
        self,
        *,
        question: str,
        kind: FeedbackKind,
        source_feedback_id: str,
        note: str = "",
    ) -> CandidateCase:
        """**反馈 → 候选用例**。

        同一个问题重复反馈**不重复建条目** ——
        否则用户点十次就产生十条候选，人工确认的工作量翻十倍。
        """
        q = (question or "").strip()
        if not q:
            raise ValueError("question must not be empty")
        for case in self._cases.values():
            if case.question == q and case.kind == kind:
                return case
        case_id = "cand-" + hashlib.sha256(
            f"{q}|{kind.value}|{source_feedback_id}".encode("utf-8")
        ).hexdigest()[:12]
        case = CandidateCase(
            case_id=case_id,
            question=q,
            kind=kind,
            source_feedback_id=source_feedback_id,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            note=note,
        )
        self._cases[case_id] = case
        return case

    # -- 读取 ----------------------------------------------------------------

    def get(self, case_id: str) -> CandidateCase | None:
        return self._cases.get(case_id)

    def list_all(self) -> list[CandidateCase]:
        return list(self._cases.values())

    def list_by_lane(self, lane: str) -> list[CandidateCase]:
        """**按优化环节筛** —— 「召回这边有哪几条待办」。"""
        return [c for c in self._cases.values() if c.kind.optimization_lane == lane]

    def list_pending(self) -> list[CandidateCase]:
        return [c for c in self._cases.values() if c.status == CandidateStatus.PENDING]

    # -- 人工确认 ------------------------------------------------------------

    def confirm(
        self,
        case_id: str,
        *,
        gold_doc_ids: Sequence[str] = (),
        gold_chunks: Sequence[dict[str, Any]] = (),
        note: str = "",
        reviewed_by: str = "",
    ) -> CandidateCase:
        """**人工确认并标金标**。

        **没标金标也能确认** —— 但那样的用例**不能转正**
        （`can_promote` 为 False）。
        这不是 bug：**没有金标的用例算出来的分是假的。**
        """
        case = self._cases.get(case_id)
        if case is None:
            raise KeyError(case_id)
        updated = CandidateCase(
            case_id=case.case_id,
            question=case.question,
            kind=case.kind,
            source_feedback_id=case.source_feedback_id,
            created_at=case.created_at,
            status=CandidateStatus.CONFIRMED,
            gold_doc_ids=tuple(gold_doc_ids),
            gold_chunks=tuple(dict(g) for g in gold_chunks),
            note=note or case.note,
            reviewed_by=reviewed_by or case.reviewed_by,
        )
        self._cases[case_id] = updated
        return updated

    def reject(self, case_id: str, *, note: str = "", reviewed_by: str = "") -> CandidateCase:
        """**人工判定不是真问题** —— 也要留痕。

        **否掉的反馈也是数据** —— 如果同一条反馈反复出现，
        说明系统性的误判，而不是用户的错。
        """
        case = self._cases.get(case_id)
        if case is None:
            raise KeyError(case_id)
        updated = CandidateCase(
            case_id=case.case_id,
            question=case.question,
            kind=case.kind,
            source_feedback_id=case.source_feedback_id,
            created_at=case.created_at,
            status=CandidateStatus.REJECTED,
            gold_doc_ids=case.gold_doc_ids,
            gold_chunks=case.gold_chunks,
            note=note or case.note,
            reviewed_by=reviewed_by or case.reviewed_by,
        )
        self._cases[case_id] = updated
        return updated


    # -- 转正 ----------------------------------------------------------------

    def promote(self, case_id: str, *, regression_path: Path | str) -> PromotionResult:
        """**转正为回归用例**。

        **门槛**：必须已确认 **且** 有金标。

        转正的动作是**写进回归评测集文件** ——
        下次跑参数扫描时它自动参与评分。
        """
        case = self._cases.get(case_id)
        if case is None:
            raise KeyError(case_id)
        if case.status != CandidateStatus.CONFIRMED:
            return PromotionResult(
                case_id=case_id,
                promoted=False,
                reason="还没人工确认 —— 未经确认的反馈不能直接进回归集",
            )
        if not case.has_gold:
            return PromotionResult(
                case_id=case_id,
                promoted=False,
                reason="没有金标 —— 没金标的用例算出来的分是假的",
            )
        path = Path(regression_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = _read_jsonl(path)
        if any(r.get("case_id") == case_id for r in existing):
            return PromotionResult(
                case_id=case_id,
                promoted=False,
                reason="已经在回归集里了",
                regression_path=str(path),
            )
        existing.append(_to_regression_record(case))
        _write_jsonl(path, existing)
        return PromotionResult(
            case_id=case_id,
            promoted=True,
            reason="已转正进回归评测集",
            regression_path=str(path),
        )

    # -- 落盘 ----------------------------------------------------------------

    def save(self, path: Path | str | None = None) -> Path:
        target = Path(path) if path else self.path
        if target is None:
            raise ValueError("no path to save to")
        target.parent.mkdir(parents=True, exist_ok=True)
        _write_jsonl(target, [c.as_dict() for c in self._cases.values()])
        return target

    def load(self, path: Path | str | None = None) -> int:
        target = Path(path) if path else self.path
        if target is None:
            raise ValueError("no path to load from")
        rows = _read_jsonl(target)
        count = 0
        for row in rows:
            try:
                case = CandidateCase(
                    case_id=row["case_id"],
                    question=row["question"],
                    kind=FeedbackKind(row["kind"]),
                    source_feedback_id=row.get("source_feedback_id", ""),
                    created_at=row.get("created_at", ""),
                    status=CandidateStatus(row.get("status", "pending")),
                    gold_doc_ids=tuple(row.get("gold_doc_ids") or ()),
                    gold_chunks=tuple(row.get("gold_chunks") or ()),
                    note=row.get("note", ""),
                    reviewed_by=row.get("reviewed_by", ""),
                )
            except (KeyError, ValueError):
                continue
            self._cases[case.case_id] = case
            count += 1
        return count


def _to_regression_record(case: CandidateCase) -> dict[str, Any]:
    """**转正后的记录格式** —— 与 `rag_dev_cases.json` 对齐。

    **保持格式一致**，这样回归集和开发集可以合并跑，
    不用维护两套加载逻辑。
    """
    return {
        "case_id": case.case_id,
        "question": case.question,
        "kind": case.kind.value,
        "optimization_lane": case.kind.optimization_lane,
        "source_feedback_id": case.source_feedback_id,
        "gold_doc_ids": list(case.gold_doc_ids),
        "gold_chunks": [dict(g) for g in case.gold_chunks],
    }


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )
