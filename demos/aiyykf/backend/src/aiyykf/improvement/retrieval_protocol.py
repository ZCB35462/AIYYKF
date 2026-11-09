"""T17: 检索实验协议 —— 开发集调参、保留集验证、默认冻结。

**这条协议解决什么**

计划 05 T17 写的是：

> 检索实验在开发集完成 8 组后冻结默认；保留集用默认及必要对照验证，
> 不无限窥题调参。

这句话拆开是三件**可执行**的事：

1. **开发集与保留集物理分开** —— 两套文件、两套哈希，不能互相顶替。
2. **默认在跑保留集之前就冻结** —— 冻结内容是一份带哈希的配置清单。
3. **保留集只允许跑「默认 + 必要对照」** —— 不是「不能跑别的」，
   而是「别的必须写进协议里说明为什么必要」。

**为什么必须先冻结再看保留集**

如果保留集可以随时拿来调参，那它就变成���个开发集，
最后报出去的那个数就不是泛化能力，是「见过题的最好表现」。
这不是学术洁癖 —— 是因为**看题会改变系统**：
改了切片策略、改了检索权重、改了分词器，
即使每一处改动都「有道理」，合起来也已经在**针对保留集**做优化了。

所以这个模块做三件事：

- `freeze_default()` —— 把某个配置连同哈希写进冻结文件
- `verify_frozen()` —— 核对当前默认与冻结文件是否一致（不一致就报错）
- `verify_holdout_hashes()` —— 核对保留集题面有没有被改过

**「参数不得混称」**

`top_k`（取前 k 条）和 `rrf_k`（融合时的排名平滑常数）是**两个参数**。
本仓库曾经把它们写成同一个键名 `"recall@5"`，于是把 k=3 跑出来的
数字标成了 @5 —— 报告读起来比实际更好。
协议里 `Protocol.default` 把两者**分字段**记，
报告里也分字段出，混了就看不出来。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

PROTOCOL_FILENAME = "retrieval_protocol.yaml"
FROZEN_DEFAULT_FILENAME = "retrieval_default_frozen.json"
HOLDOUT_HASHES_FILENAME = "rag_holdout_hashes.json"

DEV_CASES_FILENAME = "rag_dev_cases.json"
HOLDOUT_CASES_FILENAME = "rag_holdout_cases.json"

#: 开发集上跑满这么多组之后才允许冻结默认（计划 05 T17 原文：「8 组」）。
MIN_DEV_GROUPS_BEFORE_FREEZE = 8


class ProtocolError(RuntimeError):
    """协议被违反 —— 保留集纪律问题一律报错，不静默放行。"""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_case_payload(case: Mapping[str, Any]) -> str:
    """把一条用例压成**稳定字符串** —— 哈希的输入。

    只取**题面**字段：题面变了就是「题被改了」，
    块级标注变了不影响判分依据，但也要算进去（它是金标准）。
    """
    payload = {
        "case_id": case.get("case_id"),
        "question": case.get("question"),
        "expected_doc_id": case.get("expected_doc_id"),
        "expect_reject": case.get("expect_reject"),
        "task_type": case.get("task_type"),
        "tags": list(case.get("tags", ())),
        "gold_chunks": [
            {
                "doc_id": g.get("doc_id"),
                "must_include": list(g.get("must_include", ())),
                "source_start": g.get("source_start"),
                "source_end": g.get("source_end"),
            }
            for g in case.get("gold_chunks", ())
        ],
    }
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def suite_hash(cases: Sequence[Mapping[str, Any]]) -> str:
    """整份题集的哈希 —— 换一道题的顺序也会变。"""
    raw = "\n".join(canonical_case_payload(c) for c in cases)
    return _sha256(raw)


# --- E02: 题集家族（检索层 52 题与旧问答成绩分开计） ----------------------

#: 用例的家族字段名。家族 = 这批题属于哪套证据（如 rag-dev-36 / rag-holdout-52），
#: 不同家族分母不同，**不得合并计分**。
CASE_FAMILY_FIELD = "family"


def case_family(case: Mapping[str, Any]) -> str:
    return str(case.get(CASE_FAMILY_FIELD) or "")


def assert_case_families(
    cases: Sequence[Mapping[str, Any]], *, family_id: str, label: str = "题集"
) -> None:
    """每条用例必须显式声明家族且全集同族。

    家族缺失/混族一律拒绝 —— 52 题检索层成绩与 36 条旧问答成绩
    是两套证据，混进一个分母里就是拿旧成绩冒充新证据。
    """
    if not family_id:
        raise ProtocolError("family_id 不能为空 —— 家族必须显式声明")
    bad = [
        str(c.get("case_id"))
        for c in cases
        if case_family(c) != family_id
    ]
    if bad:
        raise ProtocolError(
            f"{label} 里有 {len(bad)} 条用例不属于家族 {family_id!r}"
            f"（例如 {bad[:3]}）—— 不同家族不得合并分母，缺失/混族一律拒绝"
        )


def family_suite_hash(
    cases: Sequence[Mapping[str, Any]], *, family_id: str
) -> str:
    """家族绑定题集哈希 —— 同一批题换家族标签就是另一套证据。

    防的是「看到保留集后把题改叫开发集/别的家族」重用成绩。
    """
    if not family_id:
        raise ProtocolError("family_id 不能为空 —— 家族必须显式声明")
    return _sha256(f"{family_id}\n{suite_hash(cases)}")


@dataclass(frozen=True)
class ProtocolDefault:
    """**冻结的默认检索配置**。

    `top_k` 与 `rrf_k` **分字段** —— 混称是本仓库真实踩过的坑。
    """

    profile_id: str
    embedding_profile: str | None = None
    rerank_profile: str | None = None
    strategy_id: str = "S1-heading"
    max_chars: int = 600
    overlap: int = 0
    top_k: int = 5
    rrf_k: int = 60
    param_fingerprint: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "embedding_profile": self.embedding_profile,
            "rerank_profile": self.rerank_profile,
            "chunking": {
                "strategy_id": self.strategy_id,
                "max_chars": self.max_chars,
                "overlap": self.overlap,
            },
            "top_k": self.top_k,
            "rrf_k": self.rrf_k,
            "param_fingerprint": self.param_fingerprint,
        }

    def fingerprint(self) -> str:
        """配置指纹 —— 换了任何一个字段，指纹就变。"""
        return _sha256(
            json.dumps(self.as_dict(), sort_keys=True, ensure_ascii=False)
        )


@dataclass(frozen=True)
class AllowedControl:
    """保留集上允许额外跑的一组对照。

    **不是「不能跑别的」，是「别的必须在这里登记理由」。**
    登记了 = 这是「必要对照」；没登记 = 那是「无限窥题调参」。
    """

    profile_id: str
    reason: str
    embedding_profile: str | None = None
    rerank_profile: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "reason": self.reason,
            "embedding_profile": self.embedding_profile,
            "rerank_profile": self.rerank_profile,
        }


@dataclass
class RetrievalProtocol:
    """一整套检索实验协议。"""

    protocol_id: str
    version: int
    default: ProtocolDefault
    allowed_controls: tuple[AllowedControl, ...] = ()
    dev_cases_file: str = DEV_CASES_FILENAME
    holdout_cases_file: str = HOLDOUT_CASES_FILENAME
    holdout_hashes_file: str = HOLDOUT_HASHES_FILENAME
    min_dev_groups: int = MIN_DEV_GROUPS_BEFORE_FREEZE
    thresholds: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    source_path: str = ""

    # --- 保留集纪律 ---

    def allowed_profile_ids(self) -> tuple[str, ...]:
        """保留集上允许出现的 profile 清单 —— 默认 + 已登记对照。"""
        return (self.default.profile_id,) + tuple(
            c.profile_id for c in self.allowed_controls
        )

    def is_allowed_on_holdout(self, profile_id: str) -> bool:
        return profile_id in self.allowed_profile_ids()

    def assert_allowed_on_holdout(self, profile_id: str) -> None:
        if not self.is_allowed_on_holdout(profile_id):
            raise ProtocolError(
                f"profile {profile_id!r} 不在保留集允许清单里"
                f"（允许：{', '.join(self.allowed_profile_ids())}）—— "
                f"保留集只跑冻结默认与已登记的必要对照；"
                f"要加对照先改协议并写明理由"
            )

    def as_dict(self) -> dict[str, Any]:
        return {
            "protocol_id": self.protocol_id,
            "version": self.version,
            "default": self.default.as_dict(),
            "default_fingerprint": self.default.fingerprint(),
            "allowed_controls": [c.as_dict() for c in self.allowed_controls],
            "dev_cases_file": self.dev_cases_file,
            "holdout_cases_file": self.holdout_cases_file,
            "holdout_hashes_file": self.holdout_hashes_file,
            "min_dev_groups": self.min_dev_groups,
            "thresholds": dict(self.thresholds),
            "notes": list(self.notes),
        }


def load_protocol(path: Path | str) -> RetrievalProtocol:
    """读协议文件。**找不到就报错** —— 不静默用默认值。"""
    p = Path(path)
    if not p.exists():
        raise ProtocolError(f"retrieval protocol not found: {p}")
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    d = raw.get("default") or {}
    chunking = d.get("chunking") or {}
    default = ProtocolDefault(
        profile_id=str(d.get("profile_id", "")),
        embedding_profile=d.get("embedding_profile"),
        rerank_profile=d.get("rerank_profile"),
        strategy_id=str(chunking.get("strategy_id", "S1-heading")),
        max_chars=int(chunking.get("max_chars", 600)),
        overlap=int(chunking.get("overlap", 0)),
        top_k=int(d.get("top_k", 5)),
        rrf_k=int(d.get("rrf_k", 60)),
        param_fingerprint=str(d.get("param_fingerprint", "")),
    )
    controls = tuple(
        AllowedControl(
            profile_id=str(c.get("profile_id", "")),
            reason=str(c.get("reason", "")),
            embedding_profile=c.get("embedding_profile"),
            rerank_profile=c.get("rerank_profile"),
        )
        for c in raw.get("allowed_controls", ())
    )
    return RetrievalProtocol(
        protocol_id=str(raw.get("protocol_id", "retrieval-v1")),
        version=int(raw.get("version", 1)),
        default=default,
        allowed_controls=controls,
        dev_cases_file=str(raw.get("dev_cases_file", DEV_CASES_FILENAME)),
        holdout_cases_file=str(
            raw.get("holdout_cases_file", HOLDOUT_CASES_FILENAME)
        ),
        holdout_hashes_file=str(
            raw.get("holdout_hashes_file", HOLDOUT_HASHES_FILENAME)
        ),
        min_dev_groups=int(raw.get("min_dev_groups", MIN_DEV_GROUPS_BEFORE_FREEZE)),
        thresholds=dict(raw.get("thresholds", {}) or {}),
        notes=list(raw.get("notes", ()) or ()),
        source_path=str(p),
    )


# --- E02: 实验许可清单签名（看到保留集后不许再加对照） ------------------


def controls_signature(protocol: "RetrievalProtocol") -> str:
    """实验许可清单签名 —— 默认配置 + 允许对照一起签。

    冻结之后增删对照（哪怕只是加一个 profile）都必须让签名对不上：
    「看到保留集后反复调 profile」是保留集纪律要拦的头号动作。
    """
    payload = {
        "protocol_id": protocol.protocol_id,
        "default_fingerprint": protocol.default.fingerprint(),
        "allowed_controls": [c.as_dict() for c in protocol.allowed_controls],
    }
    return _sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False)
    )


def verify_controls_signature(
    protocol: "RetrievalProtocol", signature: str
) -> None:
    now = controls_signature(protocol)
    if not signature or now != signature:
        raise ProtocolError(
            "实验许可清单签名对不上 —— 保留集冻结后不得增删对照"
            "（看到保留集再加对照就是窥题调参）；"
            "要加对照先走协议变更并重新冻结、重新签名"
        )


def verify_holdout_run(
    protocol: "RetrievalProtocol",
    *,
    profile_id: str,
    controls_signature: str | None = None,
) -> None:
    """跑保留集前的许可核验：profile 在允许清单 + 许可清单签名未被改动。"""
    protocol.assert_allowed_on_holdout(profile_id)
    if controls_signature is not None:
        verify_controls_signature(protocol, controls_signature)


# --- 冻结默认 ---


@dataclass
class FrozenDefault:
    """冻结记录。**冻结了就带哈希** —— 事后能证明默认没被偷偷换过。"""

    protocol_id: str
    dev_groups_run: int
    dev_suite_hash: str
    default: dict[str, Any]
    default_fingerprint: str
    frozen_at: str = ""
    # E02：实验许可清单签名 —— 冻结时一并记下，事后增删对照能被核验抓住
    controls_signature: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "protocol_id": self.protocol_id,
            "dev_groups_run": self.dev_groups_run,
            "dev_suite_hash": self.dev_suite_hash,
            "default": self.default,
            "default_fingerprint": self.default_fingerprint,
            "frozen_at": self.frozen_at,
            "controls_signature": self.controls_signature,
        }


def freeze_default(
    *,
    protocol: RetrievalProtocol,
    dev_groups_run: int,
    dev_suite_hash: str,
    path: Path | str,
    frozen_at: str = "",
) -> FrozenDefault:
    """**把默认冻结下来。**

    开发集上跑不满 `min_dev_groups` 组 —— **拒绝冻结**。
    这条限制就是「先在开发集完成 8 组后冻结默认」的机器形态。
    """
    if dev_groups_run < protocol.min_dev_groups:
        raise ProtocolError(
            f"开发集只跑了 {dev_groups_run} 组，不足协议要求的 "
            f"{protocol.min_dev_groups} 组 —— 不能冻结默认"
        )
    frozen = FrozenDefault(
        protocol_id=protocol.protocol_id,
        dev_groups_run=dev_groups_run,
        dev_suite_hash=dev_suite_hash,
        default=protocol.default.as_dict(),
        default_fingerprint=protocol.default.fingerprint(),
        frozen_at=frozen_at,
        controls_signature=controls_signature(protocol),
    )
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps(frozen.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return frozen


def load_frozen_default(path: Path | str) -> FrozenDefault:
    p = Path(path)
    if not p.exists():
        raise ProtocolError(f"frozen default not found: {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    return FrozenDefault(
        protocol_id=str(raw.get("protocol_id", "")),
        dev_groups_run=int(raw.get("dev_groups_run", 0)),
        dev_suite_hash=str(raw.get("dev_suite_hash", "")),
        default=dict(raw.get("default", {})),
        default_fingerprint=str(raw.get("default_fingerprint", "")),
        frozen_at=str(raw.get("frozen_at", "")),
        # 旧冻结文件没有签名字段 —— 读成空串，核验时跳过（向后兼容）
        controls_signature=str(raw.get("controls_signature", "")),
    )


def verify_frozen(
    *,
    protocol: RetrievalProtocol,
    frozen: FrozenDefault,
) -> None:
    """**核对当前默认与冻结记录是否一致。**

    不一致 = 有人在跑保留集之前改了默认 ——
    那这次保留集成绩**不能**当作泛化证据。
    """
    if frozen.protocol_id != protocol.protocol_id:
        raise ProtocolError(
            f"冻结记录属于协议 {frozen.protocol_id!r}，当前协议是 "
            f"{protocol.protocol_id!r}"
        )
    now = protocol.default.fingerprint()
    if now != frozen.default_fingerprint:
        raise ProtocolError(
            "当前默认与冻结记录不一致 —— "
            f"冻结指纹 {frozen.default_fingerprint[:12]}，"
            f"当前指纹 {now[:12]}；"
            "保留集跑之前不能改默认，否则这次成绩不是泛化证据"
        )
    # E02：实验许可清单也要没被动过 —— 冻结后加对照 = 窥题调参。
    # 旧冻结文件没有签名字段时跳过（只验不补写历史）。
    if frozen.controls_signature:
        verify_controls_signature(protocol, frozen.controls_signature)


# --- 保留集哈希冻结 ---


def compute_case_hashes(cases: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """每条用例一个哈希。"""
    return {
        str(c.get("case_id")): _sha256(canonical_case_payload(c)) for c in cases
    }


def verify_holdout_hashes(
    *,
    cases: Sequence[Mapping[str, Any]],
    hashes: Mapping[str, str],
) -> None:
    """**保留集题面被改过 —— 报错，不放行。**

    这与「不泄露答案」是两回事：
    保留集题面本身是公开的（答案在语料里），
    **哈希锁的是「题面没被偷偷改过」**，
    防的是「看到某条没做对，改一下题再跑一遍」。
    """
    current = compute_case_hashes(cases)
    missing = sorted(set(current) - set(hashes))
    if missing:
        raise ProtocolError(
            f"保留集有 {len(missing)} 条用例不在哈希清单里"
            f"（例如 {missing[:3]}）—— 新增题必须走协议变更，不能悄悄加"
        )
    extra = sorted(set(hashes) - set(current))
    if extra:
        raise ProtocolError(
            f"哈希清单里有 {len(extra)} 条清单外的用例"
            f"（例如 {extra[:3]}）—— 题面被删改了"
        )
    changed = [
        cid for cid, h in sorted(current.items()) if hashes[cid] != h
    ]
    if changed:
        raise ProtocolError(
            f"保留集题面被改动：{len(changed)} 条哈希对不上"
            f"（例如 {changed[:3]}）—— 保留集冻结后不可改"
        )


def load_holdout_hashes(path: Path | str) -> dict[str, str]:
    p = Path(path)
    if not p.exists():
        raise ProtocolError(f"holdout hashes not found: {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ProtocolError("holdout hashes file must be a JSON object")
    return {str(k): str(v) for k, v in raw.items()}


def write_holdout_hashes(
    cases: Sequence[Mapping[str, Any]], path: Path | str
) -> dict[str, str]:
    """写哈希清单。**只在建立保留集时用** —— 之后只验不改。"""
    hashes = compute_case_hashes(cases)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps(hashes, ensure_ascii=False, indent=1, sort_keys=True),
        encoding="utf-8",
    )
    return hashes


# --- 读题集 ---


def load_raw_cases(path: Path | str) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise ProtocolError(f"case file not found: {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "cases" not in raw:
        raise ProtocolError(f"case file must be an object with 'cases': {p}")
    return raw


def assert_unique_case_ids(
    cases: Sequence[Mapping[str, Any]], *, label: str
) -> None:
    """**一个 split 内部不能有重复 case_id。**

    两个 case_id 相同的用例在逐例报告里会互相覆盖 ——
    看起来跑了很多题，实际少了一半，而且**看不出少了**。
    """
    seen: set[str] = set()
    dupes: set[str] = set()
    for c in cases:
        cid = str(c.get("case_id"))
        if cid in seen:
            dupes.add(cid)
        seen.add(cid)
    if dupes:
        raise ProtocolError(
            f"{label} 内部有重复 case_id：{sorted(dupes)[:5]} —— "
            f"逐例报告里会互相覆盖"
        )


def assert_disjoint_splits(
    *,
    dev_cases: Sequence[Mapping[str, Any]],
    holdout_cases: Sequence[Mapping[str, Any]],
) -> None:
    """**开发集与保留集不得共用题面。**

    三条独立检查：
    1. case_id 不重复
    2. 题面文字不重复
    3. **金标准关键词不重复** —— 换句话说不能是同一道题的改写
    """
    assert_unique_case_ids(dev_cases, label="开发集")
    assert_unique_case_ids(holdout_cases, label="保留集")

    dev_ids = [str(c.get("case_id")) for c in dev_cases]
    hold_ids = [str(c.get("case_id")) for c in holdout_cases]
    dup = sorted(set(dev_ids) & set(hold_ids))
    if dup:
        raise ProtocolError(f"开发集与保留集有重复 case_id：{dup[:5]}")

    dev_q = {str(c.get("question", "")).strip() for c in dev_cases}
    same_q = [
        str(c.get("case_id"))
        for c in holdout_cases
        if str(c.get("question", "")).strip() in dev_q
    ]
    if same_q:
        raise ProtocolError(
            f"保留集题面与开发集重复：{same_q[:5]} —— 保留集必须是没见过的题"
        )

    def _kws(cases: Sequence[Mapping[str, Any]]) -> set[str]:
        out: set[str] = set()
        for c in cases:
            for g in c.get("gold_chunks", ()):
                for kw in g.get("must_include", ()):
                    out.add(str(kw).strip())
        return out

    dev_kw = _kws(dev_cases)
    shared = sorted(dev_kw & _kws(holdout_cases))
    if shared:
        raise ProtocolError(
            f"开发集与保留集共用 {len(shared)} 个金标准关键词"
            f"（例如 {shared[:5]}）—— 同一事实换问法不能算保留集"
        )
