"""Build a separate startup index and enable its selector only after verification."""
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import uuid
import os

STATUS_KEY = 'knowledge.index.startup_status'


def repair_startup_index(app, runtime, provider, vector, material, marker=None):
    from .pipeline import (compute_index_fingerprint, INDEX_COUNTS_KEY, INDEX_FINGERPRINT_KEY,
        INDEX_LAST_BUILT_KEY, INDEX_LAST_ERROR_KEY, _app_corpus_dir)
    from .publication_index import snapshot_index_builder, corpus_signature, MARKER
    from ..core.state_db import state_connection

    fingerprint = compute_index_fingerprint(pack_id=material['pack_id'], docs=material['docs'],
        chunking_fp=material['chunking_fp'], embedding_profile=provider.profile_id)
    stored = runtime.get(INDEX_FINGERPRINT_KEY)
    try:
        points = vector.count()
    except Exception:
        points = None
    missing = points is None and getattr(vector, 'collection_exists', lambda: None)() is False
    if missing:
        points = 0
    observation = {'fingerprint': fingerprint, 'stored_fingerprint': stored,
        'chunks': len(material['chunks']), 'points_before': points, 'collection': vector.collection}

    def record(reason, **extra):
        report = {**observation, 'rebuilt': False, 'reason': reason, **extra}
        encoded = json.dumps(report, sort_keys=True)
        if runtime.get(STATUS_KEY) != encoded:
            runtime.set(STATUS_KEY, encoded, updated_by='index-self-heal')
        return report

    if points is None:
        return record('point_count_unknown')
    expected = marker.get('fingerprint') if marker else stored
    if expected == fingerprint and points == len(material['chunks']):
        return record('fingerprint_match')
    reason = 'collection_missing' if missing else 'fingerprint_changed' if expected != fingerprint else 'count_mismatch'
    baseline = runtime.snapshot()
    source = Path(_app_corpus_dir(app))
    signature = corpus_signature(source)
    inputs = hashlib.sha256(json.dumps({'fingerprint': fingerprint, 'signature': signature,
        'runtime': {k:v for k,v in baseline.items() if k != STATUS_KEY}}, sort_keys=True).encode()).hexdigest()
    try:
        previous = json.loads(baseline.get(STATUS_KEY) or '{}')
    except (ValueError, TypeError):
        previous = {}
    if previous.get('reason') == 'candidate_not_enabled' and previous.get('attempt_fingerprint') == inputs:
        return {**previous, 'reason': 'previous_candidate_failed'}
    candidate = Path(runtime._db_path).parent / 'maintenance-data' / ('startup-' + uuid.uuid4().hex)
    candidate.mkdir(parents=True, exist_ok=False)
    try:
        for file in source.glob('*.md'):
            shutil.copy2(file, candidate / file.name)
        frozen = SimpleNamespace(snapshot=lambda: dict(baseline), get=lambda key: baseline.get(key))
        timeout = float(os.environ.get('AIYYKF_INDEX_REBUILD_TIMEOUT_SECONDS') or 120)
        snapshot_index_builder(app, frozen, source, timeout_seconds=timeout)(candidate)
        selector = json.loads((candidate / MARKER).read_text(encoding='utf-8'))
        selector['corpus_signature'] = signature
        if selector['mode'] != 'vector' or selector['chunks'] != len(material['chunks']) or selector['fingerprint'] != fingerprint:
            raise ValueError('Candidate index identity differs from requested material')
        tasks = getattr(app.state, 'maintenance_store', None)
        lock = tasks.lock if tasks else nullcontext()
        with lock, state_connection(runtime._db_path, write=True) as conn:
            current = dict(conn.execute('SELECT key,value FROM runtime_config'))
            if current != baseline or corpus_signature(Path(_app_corpus_dir(app))) != signature:
                raise ValueError('Index inputs changed while building the candidate')
            revision = int(baseline.get('maintenance.embedding_revision') or 0)
            result = {**observation, 'rebuilt': True, 'reason': reason,
                'candidate_collection': selector['collection'], 'points': selector['chunks']}
            updates = {'maintenance.embedding_index': json.dumps(selector),
                'maintenance.embedding_revision': str(revision + 1), INDEX_FINGERPRINT_KEY: fingerprint,
                INDEX_COUNTS_KEY: json.dumps({'chunks': selector['chunks'], 'points': selector['chunks']}),
                INDEX_LAST_BUILT_KEY: datetime.now(timezone.utc).isoformat(timespec='seconds'),
                STATUS_KEY: json.dumps(result, sort_keys=True)}
            for key, value in updates.items():
                conn.execute('INSERT OR REPLACE INTO runtime_config(key,value,is_secret,updated_by,updated_at) VALUES (?,?,0,?,?)',
                    (key, value, 'index-self-heal', datetime.now(timezone.utc).isoformat()))
            conn.execute('DELETE FROM runtime_config WHERE key=?', (INDEX_LAST_ERROR_KEY,))
        return result
    except Exception as exc:
        report = record('candidate_not_enabled', trigger=reason, error_type=type(exc).__name__,
            candidate=candidate.name, attempt_fingerprint=inputs)
        (candidate / 'failure.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        return report
