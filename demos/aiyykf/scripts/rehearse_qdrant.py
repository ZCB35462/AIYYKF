"""Live Qdrant checks on port 6335, an isolated container/volume only."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from aiyykf.core.runtime_config import RuntimeConfigStore
from aiyykf.core.settings import Settings
from aiyykf.knowledge.embeddings import HashEmbeddingProvider
from aiyykf.knowledge.pipeline import _dense_ranked, build_index_material
from aiyykf.knowledge.publication_index import published_vector_store, snapshot_marker
from aiyykf.knowledge.vector import QdrantVectorStore
from aiyykf.main import create_app


SOURCE = Path(__file__).resolve().parents[1]
PORT = 6335


def check(value, label):
    if not value:
        raise RuntimeError(label)


def files_hash(directory):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file()}


@contextmanager
def running(root):
    with patch.dict(os.environ, {'AIYYKF_QDRANT_HOST': '127.0.0.1', 'AIYYKF_QDRANT_PORT': str(PORT),
                                 'AIYYKF_EMBEDDING_PROVIDER': 'hash'}), \
            patch('aiyykf.agents.model_gateway.ModelGateway.respond', side_effect=RuntimeError('model forbidden')):
        app = create_app(Settings(root=root))
        app.state.corpus_dir = root / 'assets/reviewed-corpus'
        app.state.vector_store = QdrantVectorStore(port=PORT, collection='rehearsal-base-' + root.name)
        try:
            with TestClient(app) as client:
                check(client.get('/health/live').status_code == 200, 'liveness')
                auth = client.post('/api/auth/login', json={'username': 'demo', 'password': 'demo'})
                check(auth.status_code == 200, 'login')
                yield client, app, {'X-CSRF-Token': auth.json()['csrf_token']}
        finally:
            pub = getattr(app.state, 'publication_store', None)
            if pub:
                pub._conn.close()


def search_checks(app):
    vector = published_vector_store(app)
    marker = snapshot_marker(app)
    check(vector is not None and vector.available(), 'published real vector connection')
    check(vector.count() == marker['chunks'], 'published count mismatch')
    material = build_index_material(app.state.publication_store.active_dir, runtime=app.state.runtime_config)
    provider = HashEmbeddingProvider()
    allowed = [c for c in material['chunks'] if 'POL-VECTOR-CHECK' in c.doc_id]
    check(allowed, 'published test document missing')
    trace = []
    request = vector._req
    def spy(method, path, body=None):
        trace.append((method, path))
        return request(method, path, body)
    with patch.object(vector, '_req', side_effect=spy):
        found = _dense_ranked('原始凭证提交申请', allowed, provider, vector_store=vector)
    check(found and all(cid in {c.chunk_id for c in allowed} for cid, _ in found), 'allowed chunk filter')
    check(any(path.endswith('/points/search') for _, path in trace), 'dense search never contacted Qdrant')
    check(all(method == 'GET' or (method == 'POST' and path.endswith('/points/search')) for method, path in trace), 'query wrote published index')
    check(not vector.search(provider.embed(['原始凭证'])[0], allowed_ids=[]), 'empty permissions returned points')
    return {'collection': marker['collection'], 'points': vector.count(), 'http_search_observed': True,
            'authorized_chunk_count': len(allowed), 'mutating_requests': 0}


def publish(client, app, headers, name, *, fail=False):
    payload = {'request_id': name, 'doc_id': name, 'title': name, 'category': 'company',
               'effective_start': '2026-01-01', 'read_scopes': ['employee'],
               'source': '# 申请核对\n提交申请时必须提供原始凭证。'}
    draft = client.post('/api/admin/workspace/documents', headers=headers, json=payload)
    check(draft.status_code == 200, 'draft failed')
    task = draft.json()['task_id']
    response = client.post(f'/api/admin/workspace/documents/{task}/publish', headers=headers)
    check(response.status_code == 200, 'publish request failed')
    check(app.state.maintenance_store.get(task)['state'] == ('failed' if fail else 'published'), 'publish task unexpected state')


def paging_check(root):
    vector = QdrantVectorStore(port=PORT, collection='rehearsal-scroll-' + root.name)
    vector.ensure_collection(dim=2)
    vector.upsert([(f'old-{i}', [1.0, 0.0], {}) for i in range(1005)])
    check(vector.count() == 1005, 'paging initial count')
    calls = []
    req = vector._req
    def spy(method, path, body=None):
        if path.endswith('/points/scroll'):
            calls.append(body)
            check(len(calls) <= 3, 'scroll repeated page')
        return req(method, path, body)
    with patch.object(vector, '_req', side_effect=spy):
        check(len(vector._stale_keys(set())) == 1005, 'paging skipped points')
    check(len(calls) == 2 and 'offset' in calls[1], 'real pagination not exercised')
    vector.replace_all([('retained', [0.0, 1.0], {})])
    check(vector.count() == 1, 'stale points not removed')
    vector.replace_all([('retained', [0.0, 1.0], {})])
    check(vector.count() == 1, 'stable IDs duplicated points')
    return {'pages': len(calls), 'initial_points': 1005, 'final_points': 1}


def setup(root):
    shutil.copytree(SOURCE / 'assets/reviewed-corpus', root / 'assets/reviewed-corpus')
    runtime = RuntimeConfigStore(db_path=root / 'var/app_state.sqlite')
    runtime.set('embedding.provider', 'hash', updated_by='rehearsal')
    runtime.close()
    report = {'status': 'RUNNING', 'root': str(root), 'port': PORT, 'embedding_profile': 'hash-v1',
              'semantic_quality': 'NOT_RUN', 'model_calls': 0, 'checks': []}
    try:
        report['paging'] = paging_check(root)
        report['checks'].append('real two-page scan and stale replacement, stable ids')
        with running(root) as (client, app, headers):
            check(not app.state.runtime_config.get('knowledge.index.last_error'), 'startup indexing failed')
            publish(client, app, headers, 'POL-VECTOR-CHECK')
            first = snapshot_marker(app)
            first_store = published_vector_store(app)
            old_count = first_store.count()
            report['search'] = search_checks(app)
            publish(client, app, headers, 'POL-VECTOR-CHECK-SECOND')
            second = snapshot_marker(app)
            check(second['collection'] != first['collection'], 'publication reused active collection')
            check(first_store.count() == old_count, 'new publication modified former collection')
            before = files_hash(app.state.publication_store.active_dir)
            bad = QdrantVectorStore(port=PORT, collection='rehearsal-unavailable')
            with patch.object(bad, 'available', return_value=False), \
                    patch.object(app.state, 'publication_vector_factory', create=True, new=lambda name: bad):
                publish(client, app, headers, 'POL-VECTOR-CHECK-FAILED', fail=True)
            check(snapshot_marker(app) == second, 'failed publication switched marker')
            check(files_hash(app.state.publication_store.active_dir) == before, 'failed publication modified corpus')
            report['search'] = search_checks(app)
            report['checks'].append('real collection-per-publication switch and unavailable-candidate rollback')
        with running(root) as (_, app, _headers):
            check(snapshot_marker(app)['collection'] == report['search']['collection'], 'restart lost collection selector')
            report['search_after_app_restart'] = search_checks(app)
        report['checks'].append('application reopen keeps published collection and searches real Qdrant')
        report['status'] = 'AWAITING_QDRANT_RESTART'
    except Exception:
        report['status'] = 'FAILED'
        raise
    finally:
        (root / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')


def verify(root):
    report = json.loads((root / 'report.json').read_text(encoding='utf-8'))
    check(report['status'] == 'AWAITING_QDRANT_RESTART', 'setup did not pass')
    with running(root) as (_, app, _headers):
        check(snapshot_marker(app)['collection'] == report['search']['collection'], 'container restart selector drift')
        report['search_after_qdrant_restart'] = search_checks(app)
    report['status'] = 'PASSED'
    report['checks'].append('after Docker container restart, persisted vector points and application selector still match')
    (root / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')


def outage(root):
    report = json.loads((root / 'report.json').read_text(encoding='utf-8'))
    check(not QdrantVectorStore(port=PORT).available(), 'outage needs stopped rehearsal container')
    before = files_hash(root / 'var/active-corpus')
    with running(root) as (client, app, headers):
        check(snapshot_marker(app)['collection'] == report['search']['collection'], 'outage selector changed')
        publish(client, app, headers, 'POL-VECTOR-CHECK-REAL-OUTAGE', fail=True)
        check(files_hash(root / 'var/active-corpus') == before, 'outage replaced active corpus')
    report['checks'].append('actual stopped Qdrant rejects publication and preserves active corpus/selector')
    (root / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--verify-root', type=Path)
    parser.add_argument('--outage-root', type=Path)
    args = parser.parse_args()
    if args.verify_root or args.outage_root:
        output = (args.verify_root or args.outage_root).resolve()
        check(output.parent == SOURCE.parents[1] / 'var' and output.name.startswith('qdrant-rehearsal-20261128-'), 'invalid root')
        (verify if args.verify_root else outage)(output)
    else:
        output = Path(tempfile.mkdtemp(prefix='qdrant-rehearsal-20261128-', dir=SOURCE.parents[1] / 'var'))
        setup(output)
    print(json.dumps({'report': str(output / 'report.json')}, ensure_ascii=False))
