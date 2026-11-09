"""T09 reviewed policy corpus loader: nine categories + required metadata."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

REQUIRED_CATEGORIES: tuple[str, ...] = (
    "company",
    "leave",
    "attendance",
    "expense",
    "procurement",
    "warehouse",
    "sales",
    "aftersales",
    "data",
)

REQUIRED_FIELDS: tuple[str, ...] = (
    "doc_id",
    "version",
    "title",
    "category",
    "status",
    "effective_range",
    "applicability_event",
    "read_scopes",
)

#: K01 冻结：语料 read_scopes 词表。语料文档只允许声明这些可读范围，
#: 演示账号的授权映射也从这套词表取值（`*` 是显式全库授权）。
#: 词表变化必须显式修改这里与 tests/test_m0_knowledge_scope.py 的冻结记录。
READ_SCOPE_VOCABULARY: frozenset[str] = frozenset(
    {"employee", "manager", "hr", "ops", "finance", "warehouse"}
)

#: 显式全库授权标记 —— K01 起只有它能读全库；空 doc_scopes 一律默认拒绝。
FULL_CORPUS_SCOPE = "*"


class CorpusError(ValueError):
    """Reviewed corpus fails structural or metadata validation."""


@dataclass(frozen=True)
class DocumentMeta:
    doc_id: str
    version: str
    title: str
    category: str
    status: str
    effective_range: str
    applicability_event: str
    read_scopes: tuple[str, ...]
    content_hash: str
    source_path: str
    body: str
    transition_rule: str = ""
    #: K02：独立 version_id（稳定身份，与文件名/旧 doc 别名无关）。
    #: 旧构造路径不填时按 doc_id@version 补齐（见 versions.version_identity）。
    version_id: str = ""


def _normalize_body(body: str) -> str:
    return body.replace("\r\n", "\n").replace("\r", "\n").strip() + "\n"


def content_hash(body: str) -> str:
    """Stable SHA-256 of normalized document body (frontmatter excluded)."""
    return hashlib.sha256(_normalize_body(body).encode("utf-8")).hexdigest()


def version_id_for(doc_id: str, version: str) -> str:
    """K02 稳定 version_id：document_id + 独立版本号。

    同一文档可以有多个版本（各自独立 version_id）；历史/索引/反馈/cache
    的依赖记录统一用这个 key，缺依赖不可回放。
    """
    return f"{doc_id}@{version}"


def parse_frontmatter(text: str, source: str = "<memory>") -> tuple[dict[str, Any], str]:
    """Split YAML frontmatter from body. Body hash uses only the body."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.startswith("---\n"):
        raise CorpusError(f"{source}: missing YAML frontmatter")
    end = normalized.find("\n---\n", 4)
    if end < 0:
        raise CorpusError(f"{source}: unterminated YAML frontmatter")
    raw_meta = normalized[4:end]
    body = normalized[end + 5 :]
    try:
        meta = yaml.safe_load(raw_meta) or {}
    except yaml.YAMLError as exc:
        raise CorpusError(f"{source}: invalid YAML frontmatter: {exc}") from exc
    if not isinstance(meta, dict):
        raise CorpusError(f"{source}: frontmatter must be a mapping")
    return meta, body


def _require_fields(meta: dict[str, Any], source: str) -> None:
    missing = [f for f in REQUIRED_FIELDS if f not in meta or meta[f] in (None, "", [])]
    if missing:
        raise CorpusError(f"{source}: missing required fields: {', '.join(missing)}")


def _document_from_text(text: str, source_path: str) -> DocumentMeta:
    meta, body = parse_frontmatter(text, source=source_path)
    _require_fields(meta, source_path)
    scopes = meta["read_scopes"]
    if isinstance(scopes, str):
        scopes = [scopes]
    if not isinstance(scopes, (list, tuple)) or not all(isinstance(s, str) and s for s in scopes):
        raise CorpusError(f"{source_path}: read_scopes must be a non-empty string list")
    doc_id = str(meta["doc_id"])
    version = str(meta["version"])
    return DocumentMeta(
        doc_id=doc_id,
        version=version,
        title=str(meta["title"]),
        category=str(meta["category"]),
        status=str(meta["status"]),
        effective_range=str(meta["effective_range"]),
        applicability_event=str(meta["applicability_event"]),
        read_scopes=tuple(str(s) for s in scopes),
        content_hash=content_hash(body),
        source_path=source_path,
        body=_normalize_body(body),
        transition_rule=str(meta.get("transition_rule") or ""),
        version_id=version_id_for(doc_id, version),
    )


def allowed_documents(ctx: Any, docs: list[DocumentMeta]) -> list[DocumentMeta]:
    """K01 canonical 服务端文档授权过滤 —— **默认拒绝**（失败关闭）。

    规则（安全需求，不是产品偏好）：

    * 无身份（ctx 为 None）→ 拒绝 —— 没有主体就没有读取权；
    * doc_scopes 为空 → 拒绝 —— 空权限不等于全库（旧实现把空当全库，
      任何未授权账号都能读全部制度）；
    * 显式 `*` → 全库（声明了 read_scopes 的文档）；
    * 否则按 read_scopes ∩ doc_scopes 取交集，没有交集就是看不见。

    没有声明 read_scopes 的文档谁都不能读 —— 包括 `*`：
    「无可读范围」是文档侧的锁定声明，不因读者全库授权而解开。

    引用/parent-chunk/历史/缓存复用同一过滤 —— 授权只在这一处判定。
    """
    if ctx is None:
        return []
    scopes = set(getattr(ctx.identity, "doc_scopes", ()) or ())
    if not scopes:
        return []
    if FULL_CORPUS_SCOPE in scopes:
        return [d for d in docs if d.read_scopes]
    return [d for d in docs if set(d.read_scopes) & scopes]


def build_document(
    meta: Mapping[str, Any], body: str, source: str = "<publication>"
) -> DocumentMeta:
    """从元数据 + 正文构造文档（M2-O02 发布候选入口）。

    校验与语料加载**同一套规则**（必需字段/生效区间/read_scopes）——
    候选不会因为走发布入口而绕过语料门禁。
    """
    import yaml as _yaml

    text = (
        "---\n"
        + _yaml.safe_dump(dict(meta), allow_unicode=True, sort_keys=False)
        + "---\n"
        + (body or "")
    )
    return _document_from_text(text, source_path=source)


def load_corpus(dir: Path | str) -> list[DocumentMeta]:
    """Load reviewed corpus Markdown files and validate T09 completeness."""
    root = Path(dir)
    if not root.is_dir():
        raise CorpusError(f"corpus directory not found: {root}")

    paths = sorted(root.rglob("*.md"))
    if not paths:
        raise CorpusError(f"no markdown corpus files under {root}")

    docs: list[DocumentMeta] = []
    for path in paths:
        docs.append(_document_from_text(path.read_text(encoding="utf-8"), source_path=str(path)))

    seen_categories = {d.category for d in docs}
    missing = [c for c in REQUIRED_CATEGORIES if c not in seen_categories]
    if missing:
        raise CorpusError(f"corpus missing categories: {', '.join(missing)}")

    # K02：同一文档允许并存多个版本（稳定 doc_id + 独立 version_id），
    # 唯一性按 (doc_id, version) —— 同版本重复登记才是错误。
    seen_ids = [(d.doc_id, d.version) for d in docs]
    if len(seen_ids) != len(set(seen_ids)):
        raise CorpusError("duplicate doc_id+version in corpus")

    # K02：同一文档多个版本的生效日期交叠 → 明确异常（不静默取舍）。
    # 局部导入避免 corpus <-> versions 循环依赖。
    from .versions import ensure_disjoint_versions

    ensure_disjoint_versions(docs)

    return docs
