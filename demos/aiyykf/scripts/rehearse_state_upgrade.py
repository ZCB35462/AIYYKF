"""Rehearse upgrades on private copies; never opens source databases for writing."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from aiyykf.core.history_access import ThreadAccess, parse_thread_access
from aiyykf.knowledge.corpus import REQUIRED_CATEGORIES
from aiyykf.main import create_app_factory


SOURCE = Path(__file__).resolve().parents[1]


def check(condition, label):
    if not condition:
        raise RuntimeError(label)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def copy_db(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open('xb'):
        pass
    deadline = time.monotonic() + 30
    def progress(*_):
        if time.monotonic() > deadline:
            raise TimeoutError('database snapshot timed out')
    with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as src:
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst, pages=128, progress=progress)
            check(dst.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'snapshot integrity')


def rows(path, table, columns='*'):
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        name = '"' + table.replace('"', '""') + '"'
        return conn.execute(f'SELECT {columns} FROM {name} ORDER BY rowid').fetchall()


def tables(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def close_app(app):
    publication = getattr(app.state, 'publication_store', None)
    if publication is not None:
        publication._conn.close()


@contextmanager
def running(root):
    # Exercise production migrations/lifespan; Qdrant and paid models are separate acceptance items.
    with patch.dict(os.environ, {'AIYYKF_ROOT': str(root)}), \
            patch('aiyykf.knowledge.pipeline.startup_index_self_heal', return_value=None), \
            patch('aiyykf.agents.model_gateway.ModelGateway.respond', side_effect=RuntimeError('model forbidden')):
        app = create_app_factory()
        app.state.knowledge_local_only = True
        if (root / 'assets/reviewed-corpus').is_dir():
            app.state.corpus_dir = root / 'assets/reviewed-corpus'
        try:
            with TestClient(app) as client:
                check(client.get('/health/live').status_code == 200, 'application liveness')
                yield client, app
        finally:
            close_app(app)


def attach_session(client, app):
    identity = app.state.account_store._load_identity('demo')
    session = app.state.account_store.create_session(identity)
    client.cookies.set('session', session.session_id)
    check(client.get('/api/me').status_code == 200, 'session authentication')
    return identity, {'X-CSRF-Token': session.csrf_token}


def snapshot_tree(root, destination):
    destination.mkdir()
    for item in root.iterdir():
        if item.is_dir():
            shutil.copytree(item, destination / item.name)
        elif item.suffix == '.sqlite':
            copy_db(item, destination / item.name)
        elif not item.name.endswith(('-wal', '-shm', '-journal')):
            shutil.copy2(item, destination / item.name)


def preserved_legacy(before, after):
    stable = ['sessions', 'threads', 'runtime_config', 'few_shot']
    for name in stable:
        if name in tables(before):
            check(rows(before, name) == rows(after, name), 'legacy rows changed: ' + name)
    columns = 'user_id,password_hash,data_scopes,doc_scopes,grant_revision'
    check(rows(before, 'accounts', columns) == rows(after, 'accounts', columns), 'legacy account identity changed')
    old_caps = dict(rows(before, 'accounts', 'user_id,capabilities'))
    new_caps = dict(rows(after, 'accounts', 'user_id,capabilities'))
    check(all(set(c.split(',')) <= set(new_caps[u].split(',')) for u, c in old_caps.items()), 'capabilities lost')


def main():
    output = Path(tempfile.mkdtemp(prefix='state-rehearsal-20261127-', dir=SOURCE.parents[1] / 'var'))
    source_db = SOURCE / 'var/app_state.sqlite'
    source_business = SOURCE / 'var/retail-demo-v1/business.sqlite'
    source_hashes = {p: digest(p) for p in (source_db, source_business)}
    root = output / 'upgraded'
    root.mkdir()
    # Fresh roots keep selectors and any future writes inside the rehearsal directory.
    original = output / 'original.sqlite'
    copy_db(source_db, original)
    copy_db(original, root / 'var/app_state.sqlite')
    check(not any(k == 'maintenance.active' for k, in rows(original, 'runtime_config', 'key')),
          'source has a managed dataset pointer: explicitly map it before rehearsal')
    copy_db(source_business, root / 'var/retail-demo-v1/business.sqlite')
    shutil.copytree(SOURCE / 'assets/reviewed-corpus', root / 'assets/reviewed-corpus')
    db = root / 'var/app_state.sqlite'
    legacy_threads = len(rows(original, 'threads'))
    report = {'status': 'RUNNING', 'source_accounts': len(rows(original, 'accounts')),
              'source_threads': legacy_threads, 'source_sessions': len(rows(original, 'sessions')),
              'source_publication_present': (SOURCE / 'var/knowledge_publication.sqlite').exists(),
              'checks': [], 'model_calls': 0, 'qdrant': 'NOT_RUN', 'readiness': 'NOT_RUN'}
    report['legacy_history_missing_dependencies'] = sum(
        not (access and access.dependencies_complete)
        for raw, in rows(original, 'threads', 'access_json')
        for access in [parse_thread_access(raw)])
    try:
        with running(root) as (client, app):
            preserved_legacy(original, db)
            check(len(rows(db, 'messages')) == 2 * legacy_threads, 'legacy message count')
            check(not rows(db, 'query_results'), 'legacy fabricated results')
            check(all(r[0] is None and r[1] == 1 for r in rows(db, 'messages', 'result_id,legacy')),
                  'legacy evidence flags')
            with closing(sqlite3.connect(db)) as conn:
                existing = conn.execute('SELECT s.session_id FROM sessions s JOIN accounts a USING(user_id) WHERE s.grant_revision=a.grant_revision LIMIT 1').fetchone()
            check(existing is not None, 'no valid legacy session to verify')
            client.cookies.set('session', existing[0])
            check(client.get('/api/me').status_code == 200, 'existing session no longer authenticates')
            identity, headers = attach_session(client, app)
            check(client.get('/api/threads').status_code == 200, 'history listing')
            if legacy_threads:
                check(all((db.with_name(db.name + suffix)).is_file() for suffix in ('.pre-e.sqlite', '.pre-b.sqlite')),
                      'migration backup missing')
            report['checks'].append('legacy accounts/config/sessions/history preserved; no invented evidence')
            access = ThreadAccess(grant_revision=identity.grant_revision, data_scopes=['CN-EAST'], dependencies_complete=True)
            thread = app.state.conversation_store.append_turn(identity=identity, workspace='analysis',
                question='recovery rehearsal', answer='verified amount', response={'state': 'completed', 'facts': {'totals': {'M01': 10000}}},
                access=access, turn_id='recovery-turn', result_id='recovery-result')
            app.state.preference_service.set_preference(identity, 'chart_type', 'bar', expected_revision=0)
            app.state.feedback_service.submit_feedback(identity, 'recovery-result', 'answer', 'recovery rehearsal')
            draft = client.post('/api/admin/workspace/documents', headers=headers, json={
                'request_id': 'recovery-document', 'doc_id': 'POL-RECOVERY', 'version': '1.0',
                'title': 'Recovery rehearsal', 'category': REQUIRED_CATEGORIES[0], 'effective_start': '2026-01-01',
                'read_scopes': ['employee'], 'source': '# Recovery\nKeep the original receipt.'})
            check(draft.status_code == 200, 'document draft')
            task_id = draft.json()['task_id']
            published = client.post(f'/api/admin/workspace/documents/{task_id}/publish', headers=headers)
            check(published.status_code == 200, 'document publish response')
            check(app.state.maintenance_store.get(task_id)['state'] == 'published', 'document publish task')
            app.state.maintenance_store.create('data', 'demo', 'interrupted-recovery', {})
        backup_hashes = {suffix: digest(db.with_name(db.name + suffix)) for suffix in ('.pre-e.sqlite', '.pre-b.sqlite')}
        with running(root) as (client, app):
            attach_session(client, app)
            history = app.state.conversation_store.read(thread, app.state.account_store._load_identity('demo'))
            check(len(history['messages']) == 2 and history['messages'][-1]['result_id'] == 'recovery-result', 'new result restart')
            check(len(rows(db, 'messages')) == legacy_threads * 2 + 2, 'duplicate migration')
            check(app.state.preference_service.list_mine(app.state.account_store._load_identity('demo'))['chart_type'] == 'bar', 'preference restart')
            check(app.state.maintenance_store.list('data')[0]['state'] == 'interrupted', 'interrupted task recovery')
            check(any(d['doc_id'] == 'POL-RECOVERY' for d in client.get('/api/admin/workspace/documents').json()['documents']), 'published text restart')
        check(all(digest(db.with_name(db.name + s)) == value for s, value in backup_hashes.items()), 'backup overwritten on restart')
        report['checks'].append('restart preserves results/preferences/documents; interrupted tasks stay interrupted; backups unchanged')
        snapshot = output / 'modern-snapshot'
        snapshot_tree(root / 'var', snapshot)
        assets_snapshot = output / 'modern-assets'
        shutil.copytree(root / 'assets', assets_snapshot)
        restored = output / 'modern-restored'
        restored.mkdir()
        snapshot_tree(snapshot, restored / 'var')
        shutil.copytree(assets_snapshot, restored / 'assets')
        for name in tables(db):
            check(rows(db, name) == rows(restored / 'var/app_state.sqlite', name), 'modern restoration differs: ' + name)
        for name in tables(root / 'var/knowledge_publication.sqlite'):
            check(rows(root / 'var/knowledge_publication.sqlite', name) == rows(restored / 'var/knowledge_publication.sqlite', name), 'publication restoration')
        source_docs = {p.name: digest(p) for p in (root / 'var/active-corpus').iterdir() if p.is_file()}
        check(source_docs == {p.name: digest(p) for p in (restored / 'var/active-corpus').iterdir() if p.is_file()}, 'published snapshot files')
        with running(restored) as (client, app):
            identity, _ = attach_session(client, app)
            check(app.state.conversation_store.read(thread, identity)['messages'][-1]['result_id'] == 'recovery-result', 'restored result')
            check(any(d['doc_id'] == 'POL-RECOVERY' for d in client.get('/api/admin/workspace/documents').json()['documents']), 'restored publication')
        report['checks'].append('modern snapshot restored into a new root and reopened with results and published document')
        probe = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--probe-root', str(restored)], capture_output=True, timeout=45)
        check(probe.returncode == 0, 'independent process restoration probe')
        report['checks'].append('independent Python process opens restored application and reads persisted result/document')
        for suffix in ('.pre-e.sqlite', '.pre-b.sqlite'):
            saved = db.with_name(db.name + suffix)
            check(rows(saved, 'threads') == rows(original, 'threads'), 'migration backup history')
            check(rows(saved, 'runtime_config') == rows(original, 'runtime_config'), 'migration backup config')
            legacy = output / ('legacy-restored-' + suffix[5])
            copy_db(saved, legacy / 'var/app_state.sqlite')
            with running(legacy):
                preserved_legacy(original, legacy / 'var/app_state.sqlite')
                check(len(rows(legacy / 'var/app_state.sqlite', 'messages')) == legacy_threads * 2, 'restored legacy migration')
        report['checks'].append('actual E/B migration backups restored into new roots and migrated again')
        for suffix in ('.pre-e.sqlite', '.pre-b.sqlite'):
            broken = output / ('broken-' + suffix[5])
            broken_db = broken / 'var/app_state.sqlite'
            copy_db(original, broken_db)
            broken_db.with_name(broken_db.name + suffix).write_bytes(b'invalid rehearsal backup')
            before = rows(broken_db, 'threads')
            try:
                with running(broken):
                    raise AssertionError('corrupt backup accepted')
            except (RuntimeError, sqlite3.Error) as exc:
                check('backup' in str(exc).lower() or isinstance(exc, sqlite3.Error), 'unexpected refusal')
            check(rows(broken_db, 'threads') == before and 'messages' not in tables(broken_db), 'failed upgrade lost history')
        report['checks'].append('corrupt E/B backup blocks migration and preserves old history')
        report['status'] = 'PASSED'
    except Exception:
        report['status'] = 'FAILED'
        raise
    finally:
        report['original_files_unchanged'] = all(digest(p) == value for p, value in source_hashes.items())
        if not report['original_files_unchanged']:
            report['status'] = 'FAILED'
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        check(report['original_files_unchanged'], 'original source changed during rehearsal')
        print(json.dumps({'status': report['status'], 'report': str(output / 'report.json')}, ensure_ascii=False))


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--probe-root':
        probe_root = Path(sys.argv[2]).resolve()
        check(probe_root.is_relative_to(SOURCE.parents[1] / 'var') and probe_root.parent.name.startswith('state-rehearsal-'), 'probe root outside rehearsal')
        with running(probe_root) as (client, app):
            who, _ = attach_session(client, app)
            check(app.state.conversation_store.read('recovery-turn', who)['messages'][-1]['result_id'] == 'recovery-result', 'process result read')
            check(any(d['doc_id'] == 'POL-RECOVERY' for d in client.get('/api/admin/workspace/documents').json()['documents']), 'process publication read')
    else:
        main()
