"""Exercise the existing maintenance API in a new root and isolated Qdrant instance."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import urllib.request
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from aiyykf.core.dependencies import get_model_gateway
from aiyykf.core.settings import Settings
from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.knowledge.publication_index import snapshot_marker, published_vector_store
from aiyykf.knowledge.vector import QdrantVectorStore
from aiyykf.main import create_app

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parents[1]


def check(value, label):
    if not value:
        raise RuntimeError(label)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def running(root):
    settings = replace(Settings.for_test(root, dependencies_ready=True), legacy_engineering_http=False)
    app = create_app(settings)
    app.state.corpus_dir = root / 'corpus'
    app.state.business_db_path = root / 'retail-demo-v1/business.sqlite'
    app.state.dataset_id = 'retail-demo-v1'
    app.state.vector_store = QdrantVectorStore(port=6335, collection='activation-base-' + root.name)
    if app.state.runtime_config.get('embedding.provider') is None:
        app.state.runtime_config.set('embedding.provider', 'hash', updated_by='isolated-rehearsal')
    try:
        with TestClient(app) as client:
            login = client.post('/api/auth/login', json={'username': 'demo', 'password': 'demo'})
            check(login.status_code == 200, 'login failed')
            yield client, app, {'X-CSRF-Token': login.json()['csrf_token']}
    finally:
        pub = getattr(app.state, 'publication_store', None)
        if pub:
            pub._conn.close()


def activate(client, app, headers, *, request_id, provider, revision, base_url='', model='', key=''):
    payload = {'request_id': request_id, 'provider': provider, 'base_url': base_url, 'model': model,
               'api_key': key, 'expected_revision': revision}
    response = client.post('/api/admin/workspace/embedding', headers=headers, json=payload)
    check(response.status_code == 200, 'activation HTTP failed: ' + str(response.status_code) + ' ' + str(response.json().get('error', {}).get('code', '')))
    task = app.state.maintenance_store.get(response.json()['task_id'])
    return task


def verify_answer(client, app, expected_profile):
    # API forces offline dialogue; retrieval still uses the configured real embedding when present.
    response = client.get('/api/me')
    check(response.status_code == 200, 'current session missing')
    headers = {'X-CSRF-Token': response.json()['csrf_token']}
    response = client.post('/api/knowledge/ask', headers=headers, json={
        'question': '已批的年休假尚未休，想取消，需要谁同意，天数会返还吗？',
        'as_of': '2026-11-25', 'use_real_model': False})
    check(response.status_code == 200, 'retrieval answer HTTP failed')
    body = response.json()
    check(body['mode'] == 'answered', 'retrieval failed')
    text = '\n'.join(c['snippet'] for c in body['citations'])
    check('主管确认' in text and '额度退回' in text, 'lost prerequisite')
    check(all(c['doc_id'] == 'POL-LEAVE-002' for c in body['citations']), 'unrelated source')
    marker = snapshot_marker(app)
    check(marker['embedding_profile'] == expected_profile, 'active profile mismatch')
    vector = published_vector_store(app)
    check(vector.count() == marker['chunks'] == 52, 'active index count mismatch')
    return {'profile': expected_profile, 'collection': marker['collection'], 'points': vector.count(),
            'citations': len(body['citations']), 'execution_kind': body['execution_kind']}


def main():
    output = Path(tempfile.mkdtemp(prefix='embedding-activation-20261129-', dir=ROOT / 'var'))
    original = {str(p): digest(p) for p in (BASE / 'var/app_state.sqlite', BASE / 'var/retail-demo-v1/business.sqlite')}
    sources = [Path(__file__).resolve(), *sorted((BASE / 'backend/src/aiyykf').rglob('*.py')),
               *sorted((BASE / 'assets/reviewed-corpus').glob('*.md'))]
    fingerprints = {str(p.relative_to(ROOT)): digest(p) for p in sources}
    report = {'status': 'RUNNING', 'model_calls': 0, 'paid_fee_cny': '0', 'checks': [], 'input_hashes': fingerprints,
              'http_counts': {'embedding': 0, 'qdrant': 0, 'metadata': 0}}
    raw_open = urllib.request.urlopen

    def guarded(request, *args, **kwargs):
        url = request.full_url if hasattr(request, 'full_url') else str(request)
        parsed = urlsplit(url)
        check(parsed.scheme == 'http' and parsed.hostname == '127.0.0.1', 'non-local endpoint forbidden')
        if parsed.port == 11434 and parsed.path in {'/v1/embeddings', '/api/tags'}:
            key = 'metadata' if parsed.path == '/api/tags' else 'embedding'
        elif parsed.port == 6335 and (parsed.path == '/readyz' or parsed.path.startswith('/collections')):
            key = 'qdrant'
        elif parsed.port == 1:
            raise ConnectionRefusedError('deliberate unreachable embedding candidate')
        else:
            raise RuntimeError('unapproved endpoint')
        report['http_counts'][key] += 1
        return raw_open(request, *args, **kwargs)

    try:
        shutil.copytree(BASE / 'assets/reviewed-corpus', output / 'corpus')
        generate(GeneratorConfig(template_version='retail-demo-v1', seed=42, schema_version='v1'), output / 'retail-demo-v1')
        with patch.object(urllib.request, 'urlopen', side_effect=guarded), patch.dict(os.environ, {
            'AIYYKF_QDRANT_HOST': '127.0.0.1', 'AIYYKF_QDRANT_PORT': '6335',
            'AIYYKF_EMBEDDING_PROVIDER': 'hash', 'AIYYKF_MODEL_API_KEY': '', 'AIYYKF_CORPUS_PACK': 'reviewed-corpus'}):
            models = json.load(urllib.request.urlopen('http://127.0.0.1:11434/api/tags'))['models']
            model = next(m for m in models if m['name'] == 'bge-m3:latest')
            check(model['digest'] == '7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab', 'model changed')
            report['embedding_digest'] = model['digest']
            with running(output) as (client, app, headers):
                first = activate(client, app, headers, request_id='baseline', provider='hash', revision=0)
                check(first['state'] == 'published', 'baseline failed')
                report['baseline'] = verify_answer(client, app, 'hash-v1')
                baseline_store = published_vector_store(app)
                bge = activate(client, app, headers, request_id='bge-candidate', provider='auto', revision=1,
                               base_url='http://127.0.0.1:11434/v1', model='bge-m3', key='ollama')
                check(bge['state'] == 'published', 'BGE activation failed')
                report['bge'] = verify_answer(client, app, 'openai-compatible/bge-m3')
                check(report['baseline']['collection'] != report['bge']['collection'], 'collection reused')
                check(baseline_store.count() == 52, 'previous index overwritten')
                view = client.get('/api/admin/workspace/embedding').json()
                check(view['revision'] == 2 and view['model'] == 'bge-m3', 'connection and index not switched together')
                check('api_key' not in view and view['api_key_set'], 'key masking failed')
                snapshot = app.state.runtime_config.snapshot()
                old_marker = snapshot_marker(app)
                failed = activate(client, app, headers, request_id='bad-candidate', provider='auto', revision=2,
                                  base_url='http://127.0.0.1:1/v1', model='bad-candidate', key='never-send-this')
                check(failed['state'] == 'failed', 'bad candidate unexpectedly activated')
                check(app.state.runtime_config.snapshot() == snapshot and snapshot_marker(app) == old_marker,
                      'failed candidate changed active state')
                check('never-send-this' not in client.get('/api/admin/workspace/embedding').text, 'candidate secret leaked')
                report['checks'].append('real BGE candidate activated atomically; bad candidate leaves config/index unchanged')
            with running(output) as (client, app, headers):
                report['bge_after_restart'] = verify_answer(client, app, 'openai-compatible/bge-m3')
                check(report['bge_after_restart']['collection'] == report['bge']['collection'], 'restart changed collection')
                recovered = activate(client, app, headers, request_id='restore-baseline', provider='hash', revision=2)
                check(recovered['state'] == 'published', 'baseline restore failed')
                report['restored'] = verify_answer(client, app, 'hash-v1')
                check(published_vector_store(app).collection_dim() == 128, 'restored dimension mismatch')
                report['checks'].append('reopen preserves BGE, explicit hash resubmission safely restores baseline via new candidate')
                # Retrying the original ID must not switch back to its former configuration.
                same = activate(client, app, headers, request_id='bge-candidate', provider='auto', revision=1,
                                base_url='http://127.0.0.1:11434/v1', model='bge-m3', key='ollama')
                check(same['task_id'] == bge['task_id'] and snapshot_marker(app)['collection'] == report['restored']['collection'],
                      'idempotent retry reactivated former connection')
                stale = client.post('/api/admin/workspace/embedding', headers=headers, json={
                    'request_id': 'stale', 'provider': 'hash', 'base_url': '', 'model': '', 'expected_revision': 2})
                check(stale.status_code == 409, 'stale revision accepted')
            with running(output) as (client, app, _):
                report['restored_after_restart'] = verify_answer(client, app, 'hash-v1')
                check(report['restored_after_restart']['collection'] == report['restored']['collection'], 'restored selector lost')
                report['checks'].append('restored baseline survives reopening; stale revisions and retried IDs do not silently reswitch')
            report['status'] = 'PASS_ISOLATED_ACTIVATION_RESTORE'
    except Exception as exc:
        report['status'] = 'FAILED'
        report['error_type'] = type(exc).__name__
        raise
    finally:
        report['original_files_unchanged'] = all(digest(Path(p)) == h for p, h in original.items())
        report['source_fingerprints_unchanged'] = all(digest(ROOT / p) == h for p, h in fingerprints.items())
        with (output / 'report.json').open('x', encoding='utf-8') as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
        print(json.dumps({'status': report['status'], 'report': str(output / 'report.json'),
                          'original_files_unchanged': report['original_files_unchanged']}, ensure_ascii=False))
    check(report['original_files_unchanged'] and report['source_fingerprints_unchanged'], 'protection check failed')


if __name__ == '__main__':
    main()
