"""Prepare an isolated DM-compatible candidate without activating or editing source."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .dm_views import create_dm_views, validate_dm_views, verify_published_views
from .validators import validate_dataset_detailed


@dataclass(frozen=True)
class CandidateReport:
    source_sha256: str
    candidate_sha256: str
    source_path: Path
    candidate_path: Path
    validation_errors: tuple[str, ...]


def _fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    for candidate in (path, Path(str(path) + "-wal")):
        if candidate.exists():
            with candidate.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
    return digest.hexdigest()


def prepare_candidate(source: Path, destination: Path) -> CandidateReport:
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination or (destination.exists() and source.exists() and source.samefile(destination)):
        raise ValueError("source and destination must differ")
    if not source.is_file():
        raise FileNotFoundError(source)
    before = _fingerprint(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation also rejects a racing request for the same destination.
    with destination.open("xb"):
        pass
    errors: list[str] = []
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(destination)) as dst:
                src.backup(dst)
                create_dm_views(dst)
                errors.extend(validate_dm_views(dst))
                errors.extend(f"{view}: {reason}" for view, reason in verify_published_views(dst).items())
        report = validate_dataset_detailed(destination)
        errors.extend(f"[{f.code}] {f.detail}" for f in report.findings if f.blocks_activation)
    except sqlite3.Error:
        errors.append("候选数据结构不满足发布契约")
    if _fingerprint(source) != before:
        errors.append("源数据库在准备期间发生变化，候选不可发布")
    return CandidateReport(before, _fingerprint(destination), source, destination, tuple(errors))
