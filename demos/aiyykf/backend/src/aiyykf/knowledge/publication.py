"""M2-O02：Markdown 文档生命周期 —— 候选→验证→发布→废止（原子索引）。

为什么要有这一层（计划 23 Task O02 / Review Focus #2）：

「文档发布新版本失败却半更新索引」是最典型的运营事故：新版本切了一半、
旧版本被覆盖、全库被清空 —— 问答当场失去证据。所以：

* **候选不生效**：导入/预览只写候选库，活动快照与索引一个字节都不动；
* **发布成套切换**：合并快照（基线语料 + 已发布版本）先在临时目录
  建好、校验（九类完整性/切块/生效区间）通过后**原子切换**；
  任何一步失败 → 临时目录丢弃，旧快照原样保留，**绝不清空全库**；
* **废止可查**：废止后新问答不再召回该版本，记录不删除
  （历史读取按当前授权另行处理）；
* **版本/指纹可查**：正文 hash、生效范围、审核人、索引指纹随发布记录；
* **并发发布冲突**：修订号 CAS —— 拿旧修订号的第二个发布者 409 语义冲突。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from ..core.identity import Identity, authorize
from .corpus import DocumentMeta, build_document, content_hash, load_corpus, parse_frontmatter
from .versions import VersionError, effective_ranges_overlap, parse_effective_range

__all__ = [
    "PublicationError",
    "PublicationConflict",
    "PublicationStore",
]


class PublicationError(RuntimeError):
    """文档发布链失败 —— 失败关闭；活动快照保持不变。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PublicationConflict(PublicationError):
    """并发发布冲突（修订号 CAS 不匹配）。"""

    def __init__(self, message: str) -> None:
        super().__init__("REVISION_MISMATCH", message)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS doc_candidates (
    candidate_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    version TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    meta_json TEXT NOT NULL,
    body TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    reviewer TEXT NOT NULL DEFAULT '',
    blocking_json TEXT NOT NULL DEFAULT '[]',
    error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS doc_active (
    doc_id TEXT PRIMARY KEY,
    version TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    published_at TEXT NOT NULL,
    reviewer TEXT NOT NULL DEFAULT '',
    retired INTEGER NOT NULL DEFAULT 0,
    retired_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS pub_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _doc_fingerprint(meta: Mapping[str, Any], body: str) -> str:
    payload = json.dumps(
        {"meta": dict(meta), "content_hash": content_hash(body)},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class PublicationStore:
    """文档候选/发布/废止的台账 + 活动快照（目录级原子切换）。"""

    def __init__(
        self,
        db_path: Path | str,
        *,
        active_dir: Path | str,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self.active_dir = Path(active_dir)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.execute(
            "INSERT OR IGNORE INTO pub_meta(key,value) VALUES ('revision','0')"
        )
        self._conn.commit()
        self._recover_switch()

    # --- 基础读写 -------------------------------------------------------

    def _switch_journal(self):
        return self.active_dir.parent / (self.active_dir.name + '.switch.json')

    def _prepare_switch(self, temporary, trash):
        self._switch_journal().write_text(json.dumps({'revision':self.revision,'temporary':temporary.name,
            'trash':trash.name,'had_active':self.active_dir.exists()}),encoding='utf-8')

    def _recover_switch(self):
        journal=self._switch_journal()
        if not journal.is_file():
            return
        info=json.loads(journal.read_text(encoding='utf-8'))
        parent=self.active_dir.parent.resolve()
        trash=(parent/info['trash']).resolve()
        temporary=(parent/info['temporary']).resolve()
        if trash.parent!=parent or temporary.parent!=parent or not trash.name.startswith(self.active_dir.name+'.old-') or not temporary.name.startswith(self.active_dir.name+'.tmp-'):
            raise RuntimeError('invalid publication recovery paths')
        if self.revision<=info['revision']:
            if trash.exists():
                if self.active_dir.exists():shutil.rmtree(self.active_dir)
                os.rename(trash,self.active_dir)
            elif not info['had_active'] and not temporary.exists() and self.active_dir.exists():
                shutil.rmtree(self.active_dir)
        shutil.rmtree(temporary,ignore_errors=True)
        shutil.rmtree(trash,ignore_errors=True)
        journal.unlink()

    @property
    def revision(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM pub_meta WHERE key='revision'"
            ).fetchone()
            return int(row["value"]) if row else 0

    def _bump_revision(self) -> int:
        new = self.revision + 1
        self._conn.execute(
            "INSERT OR REPLACE INTO pub_meta(key,value) VALUES ('revision',?)",
            (str(new),),
        )
        return new

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- 候选：导入与验证（不改活动库） ---------------------------------

    def create_document_candidate(
        self,
        source: str,
        metadata: Mapping[str, Any],
        *,
        identity: Identity,
    ) -> str:
        """导入 Markdown 候选。权限/元数据不完整一律拒绝；活动库不动。"""
        authorize(identity, "edit_documents")
        try:
            doc = build_document(metadata, source, source="<candidate>")
        except Exception as exc:  # noqa: BLE001 —— 统一转发布错误（校验同源）
            raise PublicationError("INVALID_METADATA", f"元数据不完整或不合法: {exc}") from exc
        try:
            parse_effective_range(doc.effective_range)
        except VersionError as exc:
            raise PublicationError(
                "INVALID_METADATA", f"生效区间无法解析: {doc.effective_range}（{exc}）"
            ) from exc
        candidate_id = f"cand-{uuid.uuid4().hex[:12]}"
        meta = {
            "doc_id": doc.doc_id,
            "version": doc.version,
            "title": doc.title,
            "category": doc.category,
            "status": doc.status,
            "effective_range": doc.effective_range,
            "applicability_event": doc.applicability_event,
            "read_scopes": list(doc.read_scopes),
            "transition_rule": doc.transition_rule,
        }
        with self._lock:
            self._conn.execute(
                "INSERT INTO doc_candidates(candidate_id, doc_id, version, title, status,"
                " meta_json, body, content_hash, fingerprint, created_by, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    candidate_id,
                    doc.doc_id,
                    doc.version,
                    doc.title,
                    "candidate",
                    json.dumps(meta, ensure_ascii=False, sort_keys=True),
                    source,
                    doc.content_hash,
                    _doc_fingerprint(meta, source),
                    identity.user_id,
                    _now(),
                ),
            )
            self._conn.commit()
        return candidate_id

    def validate_candidate(self, candidate_id: str, *, reviewer: str = "", supersede: bool = False) -> dict[str, Any]:
        """验证候选：元数据/生效区间冲突/切块 —— 任一不过即阻断（不改活动库）。"""
        row = self._candidate_row(candidate_id)
        if row is None:
            raise PublicationError("CANDIDATE_NOT_FOUND", f"候选不存在: {candidate_id}")
        meta = json.loads(row["meta_json"])
        blocking: list[str] = []
        checks: list[str] = []

        # 元数据完整性（与语料同源校验）
        try:
            doc = build_document(meta, row["body"], source=f"<candidate:{candidate_id}>")
            checks.append("metadata")
        except Exception as exc:  # noqa: BLE001
            blocking.append(f"元数据/正文不合法: {exc}")
            doc = None

        # 生效区间解析 + 同 doc 已发布版本冲突
        try:
            parse_effective_range(row["body"] and meta.get("effective_range", ""))
            checks.append("effective_range")
        except VersionError:
            blocking.append(f"生效区间无法解析: {meta.get('effective_range')}")
        for other in self._published_rows(doc_id=row["doc_id"]):
            if other["version"] == row["version"] and other["candidate_id"] != candidate_id:
                continue
            other_raw = other
            if "meta_json" not in other.keys():
                other_raw = self._conn.execute(
                    "SELECT meta_json FROM doc_candidates WHERE candidate_id=?",
                    (other["candidate_id"],),
                ).fetchone()
            other_range = ""
            if other_raw is not None:
                other_range = str(
                    json.loads(other_raw["meta_json"]).get("effective_range", "")
                )
            if effective_ranges_overlap(
                str(meta.get("effective_range", "")),
                other_range,
            ):
                if supersede:
                    new_start = parse_effective_range(meta['effective_range']).start
                    old_start = parse_effective_range(other_range).start
                    if new_start and (old_start is None or new_start > old_start):
                        continue
                blocking.append(
                    f"生效区间冲突: {row['doc_id']} v{row['version']} 与已发布 v{other['version']} 区间重叠"
                )

        # 切块：发布物必须能进检索（切不出来 = 阻断，不动活动库）
        if doc is not None:
            try:
                from .chunking_config import load_chunking_config
                from .splitters import chunk_by_strategy

                chunks = chunk_by_strategy(doc, load_chunking_config().default)
                if not chunks:
                    blocking.append("切块结果为空 —— 无法进入检索")
                else:
                    checks.append("chunking")
            except Exception as exc:  # noqa: BLE001
                blocking.append(f"切块失败: {exc}")

        ok = not blocking
        with self._lock:
            self._conn.execute(
                "UPDATE doc_candidates SET status=?, reviewer=?, blocking_json=? WHERE candidate_id=?",
                (
                    "validated" if ok else "failed",
                    reviewer,
                    json.dumps(blocking, ensure_ascii=False),
                    candidate_id,
                ),
            )
            self._conn.commit()
        return {
            "ok": ok,
            "candidate_id": candidate_id,
            "doc_id": row["doc_id"],
            "version": row["version"],
            "checks": checks,
            "blocking": blocking,
            "content_hash": row["content_hash"],
            "fingerprint": row["fingerprint"],
            "reviewer": reviewer,
        }

    # --- 发布：活动快照 + 索引成套原子切换 ------------------------------

    def publish_candidate(
        self,
        candidate_id: str,
        *,
        identity: Identity,
        expected_revision: int,
        base_dir: Path | str,
        indexer: Callable[[DocumentMeta], None] | None = None,
        preserve_versions: bool = False,
        snapshot_indexer: Callable[[Path], None] | None = None,
    ) -> dict[str, Any]:
        """发布候选：合并快照 → 校验/切块/索引 → 原子切换。

        任何一步失败：旧快照原样保留（不清空全库），修订号不变。
        """
        if 'publish_config' not in identity.capabilities:
            authorize(identity, 'publish_documents')
        with self._lock:
            if self.revision != int(expected_revision):
                raise PublicationConflict(
                    f"expected_revision={expected_revision} 与当前 {self.revision} 不一致 —— "
                    "并发发布冲突，请重新拉取后发布"
                )
            row = self._candidate_row(candidate_id)
            if row is None:
                raise PublicationError("CANDIDATE_NOT_FOUND", f"候选不存在: {candidate_id}")
            if row["status"] != "validated":
                raise PublicationError(
                    "NOT_VALIDATED", "候选未通过验证 —— 未验证的候选不能发布（保存≠生效）"
                )
            meta = json.loads(row["meta_json"])
            doc = build_document(meta, row["body"], source=f"<published:{candidate_id}>")
            if 'publish_config' not in identity.capabilities and ('*' not in identity.doc_scopes and not set(doc.read_scopes) <= identity.doc_scopes):
                from ..core.identity import AccessDenied
                raise AccessDenied('SCOPE_DENIED', '无权发布该可读范围')
            if 'publish_config' not in identity.capabilities and '*' not in identity.doc_scopes:
                from ..core.identity import AccessDenied
                source = self.active_dir if self.active_dir.is_dir() and any(self.active_dir.glob('*.md')) else Path(base_dir)
                for old in load_corpus(source):
                    if old.doc_id == doc.doc_id and not set(old.read_scopes) <= identity.doc_scopes:
                        raise AccessDenied('SCOPE_DENIED', '不能替换不在当前完整维护范围内的制度')

            active_docs = [
                r
                for r in self._published_rows()
                if not int(r["retired"])
            ]
            tmp = self.active_dir.parent / f"{self.active_dir.name}.tmp-{uuid.uuid4().hex[:8]}"
            trash = self.active_dir.parent / f"{self.active_dir.name}.old-{uuid.uuid4().hex[:8]}"
            tmp.mkdir(parents=True, exist_ok=True)
            swapped = False
            try:
                if preserve_versions:
                    self._build_versioned_snapshot(tmp, base_dir, row)
                else:
                    self._build_snapshot(tmp, base_dir, active_docs, row)
                # 校验合并快照：九类完整 + 可切块（发布物进检索的前提）
                merged = load_corpus(tmp)
                from .chunking_config import load_chunking_config
                from .splitters import chunk_by_strategy

                strategy = load_chunking_config().default
                index_parts: list[str] = []
                for d in merged:
                    chunks = chunk_by_strategy(d, strategy)
                    if not chunks:
                        raise PublicationError(
                            "CHUNK_FAILED", f"切块结果为空: {d.doc_id} —— 不切换索引"
                        )
                    index_parts.append(f"{d.doc_id}:{d.version}:{d.content_hash}")
                if snapshot_indexer is not None:
                    snapshot_indexer(tmp)
                # 索引钩子：真实索引服务失败也必须保旧快照
                if indexer is not None:
                    try:
                        indexer(doc)
                    except PublicationError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        raise PublicationError(
                            "INDEX_FAILED", f"索引更新失败，旧快照保持不变: {exc}"
                        ) from exc
                index_hash = hashlib.sha256(
                    "\n".join(sorted(index_parts)).encode("utf-8")
                ).hexdigest()
                self._conn.execute(
                    "INSERT OR REPLACE INTO pub_meta(key,value) VALUES ('base_dir',?)",
                    (str(Path(base_dir).resolve()),),
                )
                # 原子切换：旧目录先挪开，新目录就位；失败回滚
                self._prepare_switch(tmp,trash)
                if self.active_dir.exists():
                    os.rename(self.active_dir, trash)
                os.rename(tmp, self.active_dir)
                swapped = True
                self._conn.execute(
                    "INSERT OR REPLACE INTO doc_active(doc_id, version, candidate_id, content_hash,"
                    " fingerprint, published_at, reviewer, retired, retired_at)"
                    " VALUES (?,?,?,?,?,?,?,?, '')",
                    (row['doc_id'], row['version'], candidate_id, row['content_hash'], row['fingerprint'], _now(), row['reviewer'], 0),
                )
                self._conn.execute("UPDATE doc_candidates SET status='published' WHERE candidate_id=?", (candidate_id,))
                self._bump_revision()
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                if swapped and self.active_dir.exists():
                    shutil.rmtree(self.active_dir)
                if trash.exists():
                    os.rename(trash,self.active_dir)
                shutil.rmtree(tmp, ignore_errors=True)
                self._switch_journal().unlink(missing_ok=True)
                raise
            shutil.rmtree(trash, ignore_errors=True)
            self._switch_journal().unlink(missing_ok=True)
            return {
                "candidate_id": candidate_id,
                "doc_id": row["doc_id"],
                "version": row["version"],
                "content_hash": row["content_hash"],
                "fingerprint": row["fingerprint"],
                "index_hash": index_hash,
                "revision": self.revision,
            }

    def retire_version(
        self, doc_id: str, version: str, *, identity: Identity,
        preserve_versions: bool = False, base_dir: Path | str | None = None,
        snapshot_indexer: Callable[[Path], None] | None = None,
    ) -> dict[str, Any]:
        """废止版本：新问答不再召回；记录保留（历史按当前授权另行处理）。"""
        if 'publish_config' not in identity.capabilities:
            authorize(identity, 'publish_documents')
        if preserve_versions:
            return self._retire_versioned(doc_id, version, identity=identity, base_dir=base_dir, snapshot_indexer=snapshot_indexer)
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM doc_active WHERE doc_id=? AND version=?",
                (doc_id, version),
            ).fetchone()
            if row is None:
                raise PublicationError(
                    "VERSION_NOT_FOUND", f"未找到已发布版本: {doc_id} v{version}"
                )
            if 'publish_config' not in identity.capabilities:
                from ..core.identity import AccessDenied
                source = self._candidate_row(row['candidate_id'])
                scopes = set(json.loads(source['meta_json'])['read_scopes'])
                if '*' not in identity.doc_scopes and not scopes <= identity.doc_scopes:
                    raise AccessDenied('SCOPE_DENIED', '无权下线该可读范围')
            self._conn.execute(
                "UPDATE doc_active SET retired=1, retired_at=? WHERE doc_id=? AND version=?",
                (_now(), doc_id, version),
            )
            self._bump_revision()
            self._conn.commit()
            active_docs = [r for r in self._published_rows() if not int(r["retired"])]
            tmp = self.active_dir.parent / f"{self.active_dir.name}.tmp-{uuid.uuid4().hex[:8]}"
            tmp.mkdir(parents=True, exist_ok=True)
            base = self._base_dir
            if base is None:
                row2 = self._conn.execute(
                    "SELECT value FROM pub_meta WHERE key='base_dir'"
                ).fetchone()
                base = Path(row2["value"]) if row2 else None
            try:
                if base is not None:
                    self._build_snapshot(tmp, base, active_docs, None)
                    if self.active_dir.exists():
                        trash = self.active_dir.parent / f"{self.active_dir.name}.old-{uuid.uuid4().hex[:8]}"
                        os.rename(self.active_dir, trash)
                        os.rename(tmp, self.active_dir)
                        shutil.rmtree(trash, ignore_errors=True)
                else:
                    shutil.rmtree(tmp, ignore_errors=True)
            except Exception:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
            return {
                "doc_id": doc_id,
                "version": version,
                "retired": True,
                "revision": self.revision,
                "note": "新问答不再召回；记录保留，历史读取按当前授权处理",
            }

    # --- 查询：版本/指纹/状态可查 ----------------------------------------

    def doc_record(self, doc_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM doc_active WHERE doc_id=? ORDER BY retired DESC LIMIT 1",
                (doc_id,),
            ).fetchone()
            if row is None:
                return None
            cand = self._conn.execute(
                "SELECT meta_json FROM doc_candidates WHERE candidate_id=?",
                (row["candidate_id"],),
            ).fetchone()
            meta = json.loads(cand["meta_json"]) if cand else {}
            return {
                "doc_id": row["doc_id"],
                "version": row["version"],
                "content_hash": row["content_hash"],
                "fingerprint": row["fingerprint"],
                "published_at": row["published_at"],
                "reviewer": row["reviewer"],
                "effective_range": meta.get("effective_range", ""),
                "read_scopes": list(meta.get("read_scopes", [])),
                "retired": bool(row["retired"]),
            }

    def snapshot_status(self) -> dict[str, Any]:
        with self._lock:
            docs = [
                {
                    "doc_id": r["doc_id"],
                    "version": r["version"],
                    "content_hash": r["content_hash"],
                    "fingerprint": r["fingerprint"],
                    "retired": bool(r["retired"]),
                }
                for r in self._published_rows()
            ]
            candidates = [
                {
                    "candidate_id": r["candidate_id"],
                    "doc_id": r["doc_id"],
                    "version": r["version"],
                    "status": r["status"],
                    "fingerprint": r["fingerprint"],
                }
                for r in self._conn.execute(
                    "SELECT candidate_id, doc_id, version, status, fingerprint FROM doc_candidates"
                )
            ]
        active = [d for d in docs if not d["retired"]]
        index_hash = hashlib.sha256(
            "\n".join(
                sorted(f"{d['doc_id']}:{d['version']}:{d['content_hash']}" for d in active)
            ).encode("utf-8")
        ).hexdigest()
        return {
            "revision": self.revision,
            "index_hash": index_hash,
            "docs": docs,
            "candidates": candidates,
        }

    # --- 内部 ------------------------------------------------------------

    _base_dir: Path | None = None

    def _candidate_row(self, candidate_id: str):
        return self._conn.execute(
            "SELECT * FROM doc_candidates WHERE candidate_id=?", (candidate_id,)
        ).fetchone()

    def _published_rows(self, doc_id: str | None = None):
        if doc_id is None:
            return list(self._conn.execute("SELECT * FROM doc_active"))
        return list(
            self._conn.execute(
                "SELECT * FROM doc_active WHERE doc_id=?", (doc_id,)
            )
        )

    def _build_versioned_snapshot(self, tmp, base_dir, new_row=None, retire=None):
        from datetime import timedelta
        from .versions import version_identity
        source = self.active_dir if self.active_dir.is_dir() and any(self.active_dir.glob('*.md')) else Path(base_dir)
        docs = load_corpus(source)
        replacement = build_document(json.loads(new_row['meta_json']), new_row['body']) if new_row else None
        if replacement:
            for old in docs:
                if old.doc_id != replacement.doc_id:
                    continue
                if old.version == replacement.version:
                    raise PublicationError('VERSION_EXISTS', '同一制度版本已存在，请使用新版本号')
                if effective_ranges_overlap(old.effective_range, replacement.effective_range):
                    new_range = parse_effective_range(replacement.effective_range)
                    old_range = parse_effective_range(old.effective_range)
                    if not new_range.start or (old_range.start and new_range.start <= old_range.start):
                        raise PublicationError('VERSION_CONFLICT', '新版本生效日需晚于被替代版本')
        found = False
        for doc in [*docs, *([replacement] if replacement else [])]:
            meta = {key: getattr(doc, key) for key in ('doc_id','version','title','category','status','effective_range','applicability_event','transition_rule')}
            meta['read_scopes'] = list(doc.read_scopes)
            if replacement and doc is not replacement and doc.doc_id == replacement.doc_id and effective_ranges_overlap(doc.effective_range, replacement.effective_range):
                old_range, new_range = parse_effective_range(doc.effective_range), parse_effective_range(replacement.effective_range)
                meta['effective_range'] = f"{old_range.start.isoformat() if old_range.start else ''}/{(new_range.start-timedelta(days=1)).isoformat()}"
            if retire == (doc.doc_id, doc.version):
                meta['status'] = 'retired'
                found = True
            safe_name = hashlib.sha256(version_identity(doc).encode()).hexdigest() + '.md'
            (tmp/safe_name).write_text('---\n'+json.dumps(meta, ensure_ascii=False)+'\n---\n'+doc.body, encoding='utf-8')
        if retire and not found:
            raise PublicationError('VERSION_NOT_FOUND', '未找到此制度版本')
        load_corpus(tmp)

    def _retire_versioned(self, doc_id, version, *, identity, base_dir, snapshot_indexer=None):
        from ..core.identity import AccessDenied
        with self._lock:
            base = Path(base_dir or self._base_dir or self.active_dir)
            source = self.active_dir if self.active_dir.is_dir() and any(self.active_dir.glob('*.md')) else base
            doc = next((d for d in load_corpus(source) if d.doc_id==doc_id and d.version==version), None)
            if doc is None:
                raise PublicationError('VERSION_NOT_FOUND', '未找到此制度版本')
            if '*' not in identity.doc_scopes and not set(doc.read_scopes)<=identity.doc_scopes:
                raise AccessDenied('SCOPE_DENIED', '无权下线此制度')
            tmp = self.active_dir.parent / f'{self.active_dir.name}.tmp-{uuid.uuid4().hex[:8]}'
            trash = self.active_dir.parent / f'{self.active_dir.name}.old-{uuid.uuid4().hex[:8]}'
            tmp.mkdir(parents=True)
            swapped = False
            try:
                self._build_versioned_snapshot(tmp, base, retire=(doc_id,version))
                if snapshot_indexer is not None:
                    snapshot_indexer(tmp)
                self._conn.execute('BEGIN IMMEDIATE')
                self._conn.execute('CREATE TABLE IF NOT EXISTS doc_retirements(doc_id TEXT,version TEXT,retired_by TEXT,retired_at TEXT,PRIMARY KEY(doc_id,version))')
                self._conn.execute('INSERT OR REPLACE INTO doc_retirements VALUES (?,?,?,?)', (doc_id,version,identity.user_id,_now()))
                self._conn.execute('UPDATE doc_active SET retired=1,retired_at=? WHERE doc_id=? AND version=?', (_now(),doc_id,version))
                self._bump_revision()
                # Journal stores the pre-transaction revision for crash recovery.
                current_revision=self.revision
                self._switch_journal().write_text(json.dumps({'revision':current_revision-1,'temporary':tmp.name,'trash':trash.name,'had_active':self.active_dir.exists()}),encoding='utf-8')
                if self.active_dir.exists():
                    os.rename(self.active_dir,trash)
                os.rename(tmp,self.active_dir)
                swapped = True
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                if swapped and self.active_dir.exists():
                    shutil.rmtree(self.active_dir)
                if trash.exists():
                    os.rename(trash,self.active_dir)
                shutil.rmtree(tmp,ignore_errors=True)
                self._switch_journal().unlink(missing_ok=True)
                raise
            shutil.rmtree(trash,ignore_errors=True)
            self._switch_journal().unlink(missing_ok=True)
            return {'doc_id':doc_id,'version':version,'retired':True,'revision':self.revision}

    def _build_snapshot(
        self,
        tmp: Path,
        base_dir: Path | str,
        active_rows: list[sqlite3.Row],
        new_row: sqlite3.Row | None,
    ) -> None:
        """合并快照：基线语料 + 已发布版本（新候选覆盖同 doc_id）。"""
        self._base_dir = Path(base_dir)
        overrides = {r["doc_id"]: r for r in active_rows}
        if new_row is not None:
            overrides[new_row["doc_id"]] = new_row
        for src in sorted(Path(base_dir).glob("*.md")):
            text = src.read_text(encoding="utf-8")
            try:
                meta, _ = parse_frontmatter(text, source=str(src))
                base_doc_id = str(meta.get("doc_id") or "")
            except Exception:  # noqa: BLE001 —— 基线里解析不了的文件原样带走
                base_doc_id = ""
            if base_doc_id and base_doc_id in overrides:
                continue  # 已发布版本覆盖基线副本
            shutil.copyfile(src, tmp / src.name)
        for doc_id, row in overrides.items():
            source = row
            if "meta_json" not in row.keys():
                # doc_active 行只存指纹 —— 正文/元数据在候选行（同一事务链）
                source = self._conn.execute(
                    "SELECT meta_json, body FROM doc_candidates WHERE candidate_id=?",
                    (row["candidate_id"],),
                ).fetchone()
            (tmp / f"{doc_id}.md").write_text(
                f"---\n{source['meta_json']}\n---\n{source['body']}",
                encoding="utf-8",
            )
