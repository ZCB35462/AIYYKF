"""Identity, sessions, scrypt accounts, authorize() (T02). App_state SQLite persist."""

from __future__ import annotations

import hashlib
import json
import hmac
import os
import secrets
import sqlite3
import threading
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class AccessDenied(Exception):
    def __init__(self, code: str = "ACCESS_DENIED", message: str = "无权访问") -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class Identity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: str
    capabilities: frozenset[str] = Field(default_factory=frozenset)
    data_scopes: frozenset[str] = Field(default_factory=frozenset)
    doc_scopes: frozenset[str] = Field(default_factory=frozenset)
    grant_revision: int = 1

    def has_capability(self, capability: str) -> bool:
        return capability in self.capabilities


def authorize(identity: Identity, capability: str, *, resource: str | None = None) -> None:
    """Raise AccessDenied unless capability and (optional) scope match."""
    if not identity.has_capability(capability):
        raise AccessDenied("ACCESS_DENIED", f"缺少能力: {capability}")

    if resource is None:
        return

    if ":" not in resource:
        raise AccessDenied("INVALID_RESOURCE", "资源标识无效")
    kind, _, scope = resource.partition(":")
    if kind == "dataset":
        if scope not in identity.data_scopes and "*" not in identity.data_scopes:
            raise AccessDenied("SCOPE_DENIED", f"无数据范围: {scope}")
    elif kind == "doc":
        if scope not in identity.doc_scopes and "*" not in identity.doc_scopes:
            raise AccessDenied("SCOPE_DENIED", f"无文档范围: {scope}")


#: K01 冻结：演示账号的文档授权映射。K01 起空 doc_scopes = 默认拒绝，
#: 演示账号必须有**显式**授权 —— 既不静默失权，也不重开「空范围=全库」。
#: 词表见 knowledge/corpus.py 的 READ_SCOPE_VOCABULARY；`*` 是显式全库授权。
#: 映射变化必须显式修改这里与 tests/test_m0_knowledge_scope.py 的冻结记录。
#:
#: P3-A（2026-11-10，按 reports/enterprise-p0/doc-permissions.md）：
#: 演示账号**显式授予新 scope 且不再使用 `*`** —— tech/legal/security 进入
#: 词表后，原 `*` 账号改为九词显式枚举（广度不变：`*` 与全词表枚举在
#: allowed_documents 等价，因为无 read_scopes 的文档两者都不可读；枚举的
#: 优势是可审计、且未知 scope 默认拒绝而非随 `*` 放行）。ops_east/ops_west
#: 保持 employee+ops —— 区域运营无 tech/legal/security 需求，权限分化可见。
#: H1-A：统一演示账号 demo —— 显式九 scope 全集（禁止 `*`）。
#: 旧账号（ops_east/ops_west/content_editor/technical_reviewer/permission_admin）
#: **仅测试夹具**（E2E/权限测试依赖，不得删除），UI 不再展示。
DEMO_DOC_SCOPES: dict[str, frozenset[str]] = {
    "demo": frozenset(
        {"employee", "manager", "hr", "ops", "finance", "warehouse", "tech", "legal", "security"}
    ),
    "ops_east": frozenset({"employee", "ops"}),
    "ops_west": frozenset({"employee", "ops"}),
    "content_editor": frozenset(
        {"employee", "manager", "hr", "ops", "finance", "warehouse", "tech", "legal", "security"}
    ),
    "technical_reviewer": frozenset(
        {"employee", "manager", "hr", "ops", "finance", "warehouse", "tech", "legal", "security"}
    ),
    "permission_admin": frozenset(
        {"employee", "manager", "hr", "ops", "finance", "warehouse", "tech", "legal", "security"}
    ),
}

#: K01 一次性授权迁移的 app_meta 标记键（迁移只做一次）。
DOC_GRANT_MIGRATION_KEY = "k01_doc_grant_migration"


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    salt = bytes.fromhex(salt_hex)
    expected = bytes.fromhex(digest_hex)
    actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return hmac.compare_digest(actual, expected)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    user_id TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    capabilities TEXT NOT NULL,
    data_scopes TEXT NOT NULL,
    doc_scopes TEXT NOT NULL,
    grant_revision INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    csrf_token TEXT NOT NULL,
    grant_revision INTEGER NOT NULL,
    FOREIGN KEY (user_id) REFERENCES accounts(user_id)
);
CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS threads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id TEXT NOT NULL UNIQUE,
    user_id TEXT NOT NULL,
    workspace TEXT NOT NULL,
    title TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '',
    dataset_id TEXT NOT NULL DEFAULT '',
    access_json TEXT NOT NULL DEFAULT '',
    error_code TEXT,
    retryable INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_threads_user ON threads(user_id, id DESC);
"""


def _encode_set(values: frozenset[str] | set[str]) -> str:
    return ",".join(sorted(values))


def _decode_set(raw: str) -> frozenset[str]:
    if not raw:
        return frozenset()
    return frozenset(x for x in raw.split(",") if x)


class AccountStore:
    """SQLite-backed accounts/sessions (app_state.sqlite).

    **线程安全**：本 store 全程只开一条连接，而 FastAPI 的同步端点跑在
    anyio 线程池里 —— 同一个连接被多个线程同时用，sqlite3 会抛
    "InterfaceError: bad parameter or other API misuse"，
    或者让 row["col"] 取到半截数据（"IndexError: tuple index out of range"）。

    2026-11-08 实测复现：
    - 8 线程 × 200 次 identity_for_session -> 532 次异常
      （InterfaceError 312 + IndexError 220）
    - 同 6 个查询并发打到 HTTP 层 -> 5 个失败（403/500/401）
    - 同 6 个查询串行 -> 6 个全部 200

    所以这里用一把 RLock 把所有连接访问串行化 ——
    **不是**改成 thread-local 连接（那会让 sessions 表分裂成多份，
    登录态互相看不见）。用 RLock 而不是 Lock：identity_for_session
    会调 get_session / _load_identity / revoke_session，是重入的。
    """

    def __init__(self, db_path: Path | str | None = None) -> None:
        self._db_path = Path(db_path) if db_path else None
        self._conn: sqlite3.Connection | None = None
        # 连接是进程级共享资源 —— 所有访问都必须持锁。
        self._lock = threading.RLock()
        if self._db_path is not None:
            self._open(self._db_path)

    def _open(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            # 轻量迁移：已有 threads 表补 dataset_id 列
            cols = {r[1] for r in self._conn.execute("PRAGMA table_info(threads)")}
            if "dataset_id" not in cols:
                self._conn.execute(
                    "ALTER TABLE threads ADD COLUMN dataset_id TEXT NOT NULL DEFAULT ''"
                )
            # P01 幂等迁移：旧 threads 表补 access_json；旧数据留空串，不回填假权限。
            if "access_json" not in cols:
                self._conn.execute(
                    "ALTER TABLE threads ADD COLUMN access_json TEXT NOT NULL DEFAULT ''"
                )
            # P7-E 幂等迁移：补失败归因列（可空、向后兼容，旧数据保持 NULL）。
            if "error_code" not in cols:
                self._conn.execute("ALTER TABLE threads ADD COLUMN error_code TEXT")
            if "retryable" not in cols:
                self._conn.execute("ALTER TABLE threads ADD COLUMN retryable INTEGER")
            self._conn.commit()

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("AccountStore has no db_path (in-memory not supported for persist)")
        return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def seed_demo_accounts(self) -> None:
        # H1-A：演示入口只用 demo/demo；其余账号**仅测试夹具**
        # （E2E/权限测试依赖，不得删除），UI 不再展示。
        demo = {
            "demo": ("demo", {"CN-ALL"}),
            "ops_east": ("demo-ops-east", {"CN-EAST"}),
            "ops_west": ("demo-ops-west", {"CN-WEST"}),
            "content_editor": ("demo-content", set()),
            "technical_reviewer": ("demo-tech", set()),
            "permission_admin": ("demo-admin", {"*"}),
        }
        with self._lock:
            conn = self._require_conn()
            for user_id, (password, data_scopes) in demo.items():
                caps = _expand_caps(user_id)
                # K01：新账号直接带**显式**文档授权（DEMO_DOC_SCOPES 冻结映射）。
                # 空 doc_scopes 自 K01 起是默认拒绝，不再等于全库。
                conn.execute(
                    """
                    INSERT INTO accounts(user_id, password_hash, capabilities, data_scopes, doc_scopes, grant_revision)
                    VALUES (?,?,?,?,?,1)
                    ON CONFLICT(user_id) DO NOTHING
                    """,
                    (
                        user_id,
                        hash_password(password),
                        _encode_set(frozenset(caps)),
                        _encode_set(frozenset(data_scopes)),
                        _encode_set(DEMO_DOC_SCOPES[user_id]),
                    ),
                )
            # L5-2：存量库能力补授（只增不减）—— 演示夹具账号的能力随
            # _expand_caps 演进（如 technical_reviewer += view_documents）；
            # ON CONFLICT DO NOTHING 不会更新旧行，这里做并集同步。
            for user_id in demo:
                row = conn.execute(
                    "SELECT capabilities FROM accounts WHERE user_id=?", (user_id,)
                ).fetchone()
                if row is None:
                    continue
                columns = {r[1] for r in conn.execute('PRAGMA table_info(accounts)')}
                if 'admin_managed' in columns and conn.execute('SELECT admin_managed FROM accounts WHERE user_id=?', (user_id,)).fetchone()[0]:
                    continue
                stored_caps = _decode_set(row["capabilities"])
                merged = stored_caps | _expand_caps(user_id)
                if merged != stored_caps:
                    conn.execute(
                        "UPDATE accounts SET capabilities=? WHERE user_id=?",
                        (_encode_set(frozenset(merged)), user_id),
                    )
            conn.execute(
                "INSERT OR REPLACE INTO app_meta(key,value) VALUES ('seeded_at', datetime('now'))"
            )
            # K01：存量库一次性显式授权迁移（ON CONFLICT DO NOTHING 插入的
            # 老账号 doc_scopes 为空，不迁移就会静默失权）。
            self._migrate_legacy_doc_grants(conn)
            conn.commit()

    def _migrate_legacy_doc_grants(self, conn: sqlite3.Connection) -> None:
        """K01 一次性显式授权迁移（存量库），记录旧/新 grant_revision。

        老 seed 用 ON CONFLICT DO NOTHING 插入了 doc_scopes='' 的演示账号 ——
        空范围在 K01 之前被当全库，改默认拒绝后这些账号会**静默失权**。
        这里把它们迁移到 DEMO_DOC_SCOPES 的显式授权，并且：

        * 只改 doc_scopes + grant_revision —— 不动 data_scopes/密码/能力，
          不重置用户活动库（threads/sessions/业务数据原样）；
        * 一次性 —— 迁移记录（app_meta）已存在就整体跳过，之后被 revoke
          的账号不会因重新 seed 被重新授权（不重开撤权）；
        * 只迁移「范围为空」的存量行 —— 已显式授权的不重复修订。
        """
        row = conn.execute(
            "SELECT value FROM app_meta WHERE key=?", (DOC_GRANT_MIGRATION_KEY,)
        ).fetchone()
        if row is not None:
            return
        record: list[dict] = []
        for user_id, scopes in DEMO_DOC_SCOPES.items():
            acc = conn.execute(
                "SELECT doc_scopes, grant_revision FROM accounts WHERE user_id=?",
                (user_id,),
            ).fetchone()
            if acc is None:
                continue
            current = _decode_set(acc["doc_scopes"])
            old_rev = int(acc["grant_revision"])
            if current:
                # 已显式授权（如 content_editor 的 *）：不重复修订
                record.append(
                    {
                        "user_id": user_id,
                        "old_grant_revision": old_rev,
                        "new_grant_revision": old_rev,
                        "doc_scopes": sorted(current),
                        "migrated": False,
                    }
                )
                continue
            new_rev = old_rev + 1
            conn.execute(
                "UPDATE accounts SET doc_scopes=?, grant_revision=? WHERE user_id=?",
                (_encode_set(scopes), new_rev, user_id),
            )
            record.append(
                {
                    "user_id": user_id,
                    "old_grant_revision": old_rev,
                    "new_grant_revision": new_rev,
                    "doc_scopes": sorted(scopes),
                    "migrated": True,
                }
            )
        conn.execute(
            "INSERT OR REPLACE INTO app_meta(key,value) VALUES (?,?)",
            (DOC_GRANT_MIGRATION_KEY, json.dumps(record, ensure_ascii=False, sort_keys=True)),
        )

    def _load_identity(self, user_id: str) -> Identity | None:
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                "SELECT * FROM accounts WHERE user_id=?", (user_id,)
            ).fetchone()
            if row is None or ('enabled' in row.keys() and not row['enabled']):
                return None
            return Identity(
                user_id=row["user_id"],
                capabilities=_decode_set(row["capabilities"]),
                data_scopes=_decode_set(row["data_scopes"]),
                doc_scopes=_decode_set(row["doc_scopes"]),
                grant_revision=row["grant_revision"],
            )

    # ---- threads（/history 本人问答记录） ------------------------------------

    def current_grant_revision(self, user_id: str) -> int | None:
        """当前权限修订（历史访问依赖核验用；账号不存在 → None）。"""
        identity = self._load_identity(user_id)
        return identity.grant_revision if identity is not None else None

    def _derive_thread_access(self, user_id: str, workspace: str) -> "ThreadAccess | None":
        """调用方未提供依赖时的最小合成（P01 过渡，失败关闭）：

        - analysis：不依赖文档；数据范围以**记录时身份 scope** 为上界，
          dataset 可用性在恢复时另行核验 → 合成可核验依赖，同权限可读。
        - knowledge 等：document_keys 尚未登记（K02/K04 未接线），依赖不全
          必须失败关闭 → 返回 None，落空串。
        """
        from .history_access import ThreadAccess  # 局部导入，避免循环依赖

        if workspace != "analysis":
            return None
        account = self._load_identity(user_id)
        if account is None:
            return None
        return ThreadAccess(
            schema_version=1,
            grant_revision=account.grant_revision,
            data_scopes=sorted(account.data_scopes),
            document_keys=[],
            dependencies_complete=True,
        )

    def record_thread(
        self,
        *,
        thread_id: str,
        user_id: str,
        workspace: str,
        title: str,
        question: str,
        answer: str,
        state: str,
        dataset_id: str = "",
        access: "ThreadAccess | None" = None,
        error_code: str | None = None,
        retryable: bool | None = None,
    ) -> None:
        """access：本次记录的访问依赖（C04/K02 提供）；缺省时按 _derive_thread_access
        合成或落空串（空串=旧不可核验数据，读取时失败关闭）。"""
        if access is None:
            access = self._derive_thread_access(user_id, workspace)
        access_json = access.model_dump_json() if access is not None else ""
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO threads(thread_id, user_id, workspace, title, question, answer, state, dataset_id, access_json, error_code, retryable)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(thread_id) DO UPDATE SET
                    answer=excluded.answer, state=excluded.state, dataset_id=excluded.dataset_id,
                    access_json=excluded.access_json, error_code=excluded.error_code, retryable=excluded.retryable
                """,
                (
                    thread_id,
                    user_id,
                    workspace,
                    title,
                    question,
                    answer,
                    state,
                    dataset_id,
                    access_json,
                    error_code,
                    None if retryable is None else int(bool(retryable)),
                ),
            )
            conn.commit()

    def list_threads(self, user_id: str, limit: int = 50) -> list[dict]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                """
                SELECT thread_id, user_id, workspace, title, question, state, dataset_id, access_json,
                       error_code, retryable, created_at
                FROM threads WHERE user_id=? ORDER BY id DESC LIMIT ?
                """,
                (user_id, int(limit)),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_thread(self, thread_id: str, user_id: str) -> dict | None:
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                """
                SELECT thread_id, user_id, workspace, title, question, answer, state, dataset_id, access_json,
                       error_code, retryable, created_at
                FROM threads WHERE thread_id=? AND user_id=?
                """,
                (thread_id, user_id),
            ).fetchone()
            return dict(row) if row else None

    def verify_login(self, username: str, password: str) -> Identity | None:
        # scrypt 校验很慢，**放在锁外面** —— 不然并发登录会互相排队。
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                "SELECT password_hash FROM accounts WHERE user_id=?", (username,)
            ).fetchone()
            stored = row["password_hash"] if row else None
        if stored is None or not verify_password(password, stored):
            return None
        return self._load_identity(username)

    def create_session(self, identity: Identity) -> "Session":
        session = Session(
            session_id=secrets.token_urlsafe(32),
            user_id=identity.user_id,
            csrf_token=secrets.token_urlsafe(24),
            grant_revision=identity.grant_revision,
        )
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                "INSERT INTO sessions(session_id, user_id, csrf_token, grant_revision) VALUES (?,?,?,?)",
                (session.session_id, session.user_id, session.csrf_token, session.grant_revision),
            )
            conn.commit()
        return session

    def get_session(self, session_id: str | None) -> "Session | None":
        if not session_id:
            return None
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id=?", (session_id,)
            ).fetchone()
            if row is None:
                return None
            return Session(
                session_id=row["session_id"],
                user_id=row["user_id"],
                csrf_token=row["csrf_token"],
                grant_revision=row["grant_revision"],
            )

    def identity_for_session(self, session_id: str | None) -> Identity | None:
        session = self.get_session(session_id)
        if not session:
            return None
        current = self._load_identity(session.user_id)
        if not current or current.grant_revision != session.grant_revision:
            self.revoke_session(session_id)
            return None
        return current

    def revoke_session(self, session_id: str | None) -> None:
        if not session_id:
            return
        with self._lock:
            conn = self._require_conn()
            conn.execute("DELETE FROM sessions WHERE session_id=?", (session_id,))
            conn.commit()

    def revoke_user_grants(self, user_id: str) -> None:
        with self._lock:
            conn = self._require_conn()
            current = self._load_identity(user_id)
            if not current:
                return
            conn.execute(
                """
                UPDATE accounts
                SET capabilities='', data_scopes='', doc_scopes='', grant_revision=grant_revision+1
                WHERE user_id=?
                """,
                (user_id,),
            )
            conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            conn.commit()


class Session:
    def __init__(self, session_id: str, user_id: str, csrf_token: str, grant_revision: int) -> None:
        self.session_id = session_id
        self.user_id = user_id
        self.csrf_token = csrf_token
        self.grant_revision = grant_revision


def _expand_caps(user_id: str) -> set[str]:
    base = {
        # H1-A：统一演示账号 —— 覆盖演示所需全部能力（代码实际常量名）：
        # 分析/历史/反馈/文档/评测/权限/后台（含只读）。旧账号仅测试夹具。
        "demo": {
            "run_analysis",
            "view_history",
            "submit_feedback",
            "view_own_feedback",
            "review_feedback",
            "edit_documents",
            "view_documents",
            "preview_corpus",
            "view_technical_meta",
            "run_evaluations",
            "manage_identities",
            "manage_grants",
            "publish_config",
        },
        "ops_east": {
            "run_analysis",
            "view_history",
            "submit_feedback",
            "view_own_feedback",
        },
        "ops_west": {
            "run_analysis",
            "view_history",
            "submit_feedback",
            "view_own_feedback",
        },
        "content_editor": {"edit_documents", "view_documents", "preview_corpus"},
        "technical_reviewer": {
            "review_feedback",
            "view_technical_meta",
            "run_evaluations",
            # L5-2：只读看文档目录是评审的合理需求（仍无编辑/发布能力）
            "view_documents",
        },
        "permission_admin": {
            "manage_identities",
            "manage_grants",
            "view_technical_meta",
            "publish_config",
            "review_feedback",
        },
    }
    return set(base.get(user_id, set()))
