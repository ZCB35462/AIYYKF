"""T09 reviewed policy corpus loader: nine categories + required metadata."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


def _normalize_body(body: str) -> str:
    return body.replace("\r\n", "\n").replace("\r", "\n").strip() + "\n"


def content_hash(body: str) -> str:
    """Stable SHA-256 of normalized document body (frontmatter excluded)."""
    return hashlib.sha256(_normalize_body(body).encode("utf-8")).hexdigest()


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
    return DocumentMeta(
        doc_id=str(meta["doc_id"]),
        version=str(meta["version"]),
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
    )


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

    seen_ids = [d.doc_id for d in docs]
    if len(seen_ids) != len(set(seen_ids)):
        raise CorpusError("duplicate doc_id in corpus")

    return docs
