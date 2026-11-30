"""Fixed role templates and explicit scopes, with revision and session revocation."""
import re
import sqlite3
from contextlib import closing

from .identity import AccessDenied, authorize, hash_password, _encode_set
from .state_db import state_connection
from ..knowledge.corpus import READ_SCOPE_VOCABULARY

BASE = {'view_history', 'submit_feedback', 'view_own_feedback'}
ROLES = {
    'business': BASE | {'run_analysis'},
    'content': BASE | {'edit_documents', 'view_documents', 'publish_documents', 'review_document_feedback'},
    'system': BASE | {'run_analysis', 'publish_config', 'manage_identities', 'manage_grants', 'view_technical_meta', 'review_feedback', 'edit_documents', 'view_documents'},
}


def initialize_accounts(store):
    with store._lock:
        conn = store._require_conn()
        columns = {r[1] for r in conn.execute('PRAGMA table_info(accounts)')}
        if 'enabled' not in columns:
            backup=store._db_path.with_name(store._db_path.name+'.pre-e.sqlite')
            try:
                with backup.open('xb'):
                    pass
            except FileExistsError:
                with closing(sqlite3.connect(backup.resolve().as_uri()+'?mode=ro',uri=True)) as saved:
                    if saved.execute('PRAGMA quick_check').fetchone()[0]!='ok' or not saved.execute("SELECT 1 FROM sqlite_master WHERE name='accounts'").fetchone():
                        raise RuntimeError('E migration backup is invalid')
            else:
                with closing(sqlite3.connect(backup)) as saved:
                    conn.backup(saved)
        for name, definition in [('enabled', 'INTEGER NOT NULL DEFAULT 1'), ('admin_managed', 'INTEGER NOT NULL DEFAULT 0'), ('role_template', "TEXT NOT NULL DEFAULT ''")]:
            if name not in columns:
                conn.execute(f'ALTER TABLE accounts ADD COLUMN {name} {definition}')
        conn.execute("INSERT OR REPLACE INTO app_meta(key,value) VALUES ('state_schema_e_accounts','1')")
        conn.commit()


def list_accounts(store):
    with store._lock:
        rows = store._require_conn().execute('SELECT user_id,enabled,role_template,data_scopes,doc_scopes,grant_revision,capabilities FROM accounts ORDER BY user_id').fetchall()
        result = []
        for r in rows:
            item = dict(r)
            caps = item.pop('capabilities').split(',')
            item.update(enabled=bool(r['enabled']), data_scopes=list(filter(None, r['data_scopes'].split(','))), doc_scopes=list(filter(None, r['doc_scopes'].split(','))))
            item['role_template'] = r['role_template'] or ('system' if 'manage_identities' in caps else 'content' if 'edit_documents' in caps else 'business')
            result.append(item)
        return result


def save_account(store, actor, user_id, *, role, data_scopes, doc_scopes, enabled=True, password=None, expected_revision=None, allowed_regions=()):
    authorize(actor, 'manage_identities')
    authorize(actor, 'manage_grants')
    if role not in ROLES or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{2,47}', user_id):
        raise ValueError('账号需3至48位字母数字或下划线；请选择有效角色')
    if not set(doc_scopes) <= READ_SCOPE_VOCABULARY or not set(data_scopes) <= set(allowed_regions):
        raise ValueError('范围不在当前可分配列表中')
    if user_id == actor.user_id and (not enabled or role != 'system'):
        raise ValueError('不能停用自己或移除自己的系统管理角色')
    if password is not None and len(password) < 8:
        raise ValueError('初始密码至少8位')
    password_hash = hash_password(password) if password else None
    with store._lock, state_connection(store._db_path, write=True) as conn:
        existing = conn.execute('SELECT * FROM accounts WHERE user_id=?', (user_id,)).fetchone()
        if existing:
            if expected_revision != existing['grant_revision']:
                raise ValueError('账号已被其他管理员修改，请刷新后重试')
            if (not enabled or role != 'system') and 'manage_identities' in existing['capabilities'].split(','):
                others = conn.execute("SELECT capabilities FROM accounts WHERE user_id!=? AND enabled=1", (user_id,)).fetchall()
                if not any('manage_identities' in r['capabilities'].split(',') and 'manage_grants' in r['capabilities'].split(',') for r in others):
                    raise ValueError('至少保留一个启用的系统管理员')
            conn.execute('UPDATE accounts SET capabilities=?,data_scopes=?,doc_scopes=?,enabled=?,admin_managed=1,role_template=?,grant_revision=grant_revision+1 WHERE user_id=?',
                (_encode_set(frozenset(ROLES[role])), _encode_set(frozenset(data_scopes)), _encode_set(frozenset(doc_scopes)), int(enabled), role, user_id))
            if password_hash:
                conn.execute('UPDATE accounts SET password_hash=? WHERE user_id=?', (password_hash, user_id))
            conn.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
        else:
            if expected_revision is not None or not password_hash:
                raise ValueError('新增账号需要初始密码；更新账号需刷新列表')
            conn.execute('INSERT INTO accounts(user_id,password_hash,capabilities,data_scopes,doc_scopes,enabled,admin_managed,role_template) VALUES (?,?,?,?,?,?,1,?)',
                (user_id, password_hash, _encode_set(frozenset(ROLES[role])), _encode_set(frozenset(data_scopes)), _encode_set(frozenset(doc_scopes)), int(enabled), role))
    return next(row for row in list_accounts(store) if row['user_id'] == user_id)
