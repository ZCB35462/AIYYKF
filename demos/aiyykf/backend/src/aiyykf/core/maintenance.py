"""Durable single-process maintenance tasks; no active business data lives here."""
import hashlib
import json
import threading
import uuid

from .state_db import state_connection


class MaintenanceError(ValueError):
    pass


class MaintenanceStore:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        with state_connection(path, write=True) as conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS maintenance_tasks(
                task_id TEXT PRIMARY KEY,kind TEXT NOT NULL,owner TEXT NOT NULL,request_id TEXT NOT NULL,
                request_hash TEXT NOT NULL,state TEXT NOT NULL,phase TEXT NOT NULL,
                payload_json TEXT NOT NULL,report_json TEXT NOT NULL DEFAULT '{}',revision INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(kind,owner,request_id))''')
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS maintenance_active ON maintenance_tasks(kind) WHERE state IN ('queued','running')")

    def recover(self, publication=None):
        with state_connection(self.path, write=True) as conn:
            if publication is not None:
                published={r['candidate_id'] for r in publication.snapshot_status()['candidates'] if r['status']=='published'}
                for row in conn.execute("SELECT * FROM maintenance_tasks WHERE kind='document' AND state IN ('queued','running')").fetchall():
                    payload=json.loads(row['payload_json'])
                    if payload.get('candidate_id') in published:
                        report={'ok':True,'message':'制度已发布（启动时核验恢复）','local_searchable':True}
                        conn.execute("UPDATE maintenance_tasks SET state='published',phase='published',report_json=?,revision=revision+1 WHERE task_id=?",(json.dumps(report,ensure_ascii=False),row['task_id']))
            conn.execute("UPDATE maintenance_tasks SET state='interrupted',phase='interrupted',revision=revision+1 WHERE state IN ('queued','running')")

    @staticmethod
    def _view(row):
        return {**dict(row), 'payload': json.loads(row['payload_json']), 'report': json.loads(row['report_json'])} if row else None

    def get(self, task_id):
        with state_connection(self.path) as conn:
            return self._view(conn.execute('SELECT * FROM maintenance_tasks WHERE task_id=?', (task_id,)).fetchone())

    def list(self, kind):
        with state_connection(self.path) as conn:
            return [self._view(r) for r in conn.execute('SELECT * FROM maintenance_tasks WHERE kind=? ORDER BY rowid DESC LIMIT 100', (kind,))]

    def create(self, kind, owner, request_id, payload, *, state='queued'):
        request_content = {k: v for k, v in payload.items() if k not in {'base', 'base_revision'}}
        fingerprint = hashlib.sha256(json.dumps(request_content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.lock, state_connection(self.path, write=True) as conn:
            existing = conn.execute('SELECT * FROM maintenance_tasks WHERE kind=? AND owner=? AND request_id=?', (kind, owner, request_id)).fetchone()
            if existing:
                if existing['request_hash'] != fingerprint:
                    raise MaintenanceError('同一请求编号已对应其他内容，请重新提交')
                return self._view(existing), False
            if state == 'queued' and conn.execute("SELECT 1 FROM maintenance_tasks WHERE kind=? AND state IN ('queued','running')", (kind,)).fetchone():
                raise MaintenanceError('已有同类任务执行中，请等待完成或取消')
            task_id = 'task-' + uuid.uuid4().hex
            conn.execute('INSERT INTO maintenance_tasks(task_id,kind,owner,request_id,request_hash,state,phase,payload_json) VALUES (?,?,?,?,?,?,?,?)',
                (task_id, kind, owner, request_id, fingerprint, state, state, json.dumps(payload, ensure_ascii=False)))
        return self.get(task_id), True

    def update(self, task_id, *, payload=None, phase=None):
        with self.lock, state_connection(self.path, write=True) as conn:
            if payload is not None:
                conn.execute('UPDATE maintenance_tasks SET payload_json=?,revision=revision+1 WHERE task_id=?', (json.dumps(payload, ensure_ascii=False), task_id))
            if phase:
                conn.execute("UPDATE maintenance_tasks SET phase=?,state='running',revision=revision+1 WHERE task_id=? AND state IN ('queued','running','draft','interrupted','failed')", (phase, task_id))

    def finish(self, task_id, state, report):
        with self.lock, state_connection(self.path, write=True) as conn:
            updated = conn.execute("UPDATE maintenance_tasks SET state=?,phase=?,report_json=?,revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE task_id=? AND state IN ('queued','running')",
                (state, state, json.dumps(report, ensure_ascii=False), task_id))
            return updated.rowcount == 1

    def cancel(self, task_id):
        with self.lock, state_connection(self.path, write=True) as conn:
            conn.execute("UPDATE maintenance_tasks SET state='cancelled',phase='cancelled',revision=revision+1 WHERE task_id=? AND state IN ('queued','running','ready','draft','interrupted','failed') AND phase!='publishing'", (task_id,))

    @staticmethod
    def public(task):
        return {k: task[k] for k in ('task_id', 'kind', 'owner', 'state', 'phase', 'report', 'revision', 'created_at', 'updated_at')}
