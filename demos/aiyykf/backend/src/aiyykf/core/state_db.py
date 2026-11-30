"""Short SQLite transactions for application state; no business database writes."""

from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


@contextmanager
def state_connection(path: Path | str, *, write: bool = False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=15)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        if write:
            conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            if write:
                conn.commit()
        except Exception:
            conn.rollback()
            raise


def initialize_state(path: Path | str) -> None:
    """Additive, restart-safe migration. Legacy text never acquires fabricated evidence."""
    path = Path(path)
    with state_connection(path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        migrated = "app_meta" in tables and conn.execute("SELECT 1 FROM app_meta WHERE key='state_schema_b'").fetchone()
        account_columns = {r[1] for r in conn.execute("PRAGMA table_info(accounts)")}
        if migrated and ("accounts" not in tables or "explicit_conditions_json" in account_columns):
            return
        has_legacy = "threads" in tables and conn.execute("SELECT 1 FROM threads LIMIT 1").fetchone()
        if has_legacy:
            backup = path.with_name(path.name + ".pre-b.sqlite")
            try:
                with backup.open("xb"):
                    pass
            except FileExistsError:
                try:
                    with closing(sqlite3.connect(backup.resolve().as_uri() + "?mode=ro", uri=True)) as target:
                        valid = target.execute("PRAGMA quick_check").fetchone()[0] == "ok"
                        valid = valid and target.execute("SELECT 1 FROM sqlite_master WHERE name='threads'").fetchone()
                        if not valid:
                            raise RuntimeError("migration backup is not valid")
                except sqlite3.Error as exc:
                    raise RuntimeError("migration backup is not valid") from exc
            else:
                with closing(sqlite3.connect(backup)) as target:
                    conn.backup(target)
    with state_connection(path, write=True) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
        if "accounts" in tables:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(accounts)")}
            for name, definition in (("preferences_json", "TEXT NOT NULL DEFAULT '{}'"),
                                     ("preferences_revision", "INTEGER NOT NULL DEFAULT 0"),
                                     ("explicit_conditions_json", "TEXT NOT NULL DEFAULT '[]'")):
                if name not in cols:
                    conn.execute(f"ALTER TABLE accounts ADD COLUMN {name} {definition}")
        if conn.execute("SELECT 1 FROM app_meta WHERE key='state_schema_b'").fetchone():
            return
        statements = [
            """CREATE TABLE IF NOT EXISTS messages (
                message_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES threads(thread_id),
                turn_id TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                content TEXT NOT NULL, result_id TEXT, status TEXT NOT NULL,
                access_json TEXT NOT NULL, dependencies_json TEXT NOT NULL DEFAULT '{}',
                legacy INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(thread_id,turn_id,role))""",
            "CREATE INDEX IF NOT EXISTS messages_thread ON messages(thread_id,created_at,message_id)",
            """CREATE TABLE IF NOT EXISTS query_results (
                result_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES threads(thread_id),
                user_id TEXT NOT NULL, workspace TEXT NOT NULL, snapshot_json TEXT NOT NULL,
                access_json TEXT NOT NULL, dependencies_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
            "CREATE INDEX IF NOT EXISTS results_user ON query_results(user_id,created_at)",
            """CREATE TABLE IF NOT EXISTS feedback (
                feedback_id TEXT PRIMARY KEY, submitter_id TEXT NOT NULL, revision INTEGER NOT NULL,
                status TEXT NOT NULL, payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
            "CREATE INDEX IF NOT EXISTS feedback_owner ON feedback(submitter_id,created_at)",
            """CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY, ts REAL NOT NULL, action TEXT NOT NULL,user_id TEXT NOT NULL,
                trace_id TEXT NOT NULL,outcome TEXT NOT NULL,safe_details_json TEXT NOT NULL)""",
            "CREATE INDEX IF NOT EXISTS audit_actor ON audit_events(user_id,ts)",
        ]
        for statement in statements:
            conn.execute(statement)
        if "threads" in tables:
            for role, column in (("user", "question"), ("assistant", "answer")):
                conn.execute(f"""INSERT OR IGNORE INTO messages
                    (message_id,thread_id,turn_id,role,content,status,access_json,legacy,created_at)
                    SELECT 'legacy:'||id||':{role}',thread_id,'legacy:'||id,?,{column},state,
                           access_json,1,created_at FROM threads""", (role,))
        conn.execute("INSERT INTO app_meta(key,value) VALUES ('state_schema_b','1')")
