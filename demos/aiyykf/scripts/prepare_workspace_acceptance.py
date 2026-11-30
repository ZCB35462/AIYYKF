"""Zero-network oracle audit; never executes a paid acceptance run."""
from __future__ import annotations

import argparse
from contextlib import closing
import copy
import hashlib
import json
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend/src'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(suite, database, docs):
    errors, checks = [], []
    ids = [case['id'] for case in suite['cases']]
    if len(ids) != len(set(ids)):
        errors.append('duplicate case id')
    if len(ids) != 24 or not set(suite['pilot']) <= set(ids):
        errors.append('case count or pilot invalid')
    for case in suite['cases']:
        if not case.get('question') or not case.get('expected') or not case.get('identity'):
            errors.append(case['id'] + ': incomplete')
        if not set(case.get('depends_on', [])) <= set(ids):
            errors.append(case['id'] + ': unknown dependency')
        expected = case['expected']
        if case['kind'] == 'amount':
            query = "SELECT event_type,sum(amount_cent) FROM cash_events WHERE occurred_at>=? AND occurred_at<?"
            params = [expected['start'], expected['end']]
            if expected['channel']:
                query += ' AND channel=?'
                params.append(expected['channel'])
            values = dict(database.execute(query + ' GROUP BY event_type', params))
            actual = {'M01': values.get('payment', 0), 'M02': values.get('refund', 0),
                      'M03': values.get('payment', 0) - values.get('refund', 0)}[expected['metric']]
            if actual != expected['cent']:
                errors.append(f"{case['id']}: amount oracle mismatch {actual} != {expected['cent']}")
            checks.append({'id': case['id'], 'evidence': 'independent_raw_event_sql', 'cent': actual})
        elif case['kind'] == 'policy':
            doc = docs.get(expected['version'])
            if not doc or Path(doc.source_path).name != expected['file']:
                errors.append(case['id'] + ': version/source missing')
            elif any(anchor not in doc.body for anchor in expected['anchors']):
                errors.append(case['id'] + ': source anchor missing')
            checks.append({'id': case['id'], 'evidence': 'source_anchor_check', 'version': expected['version'],
                           'content_hash': doc.content_hash if doc else None})
        else:
            checks.append({'id': case['id'], 'evidence': 'manual_rubric_schema_only', 'quality_status': 'NOT_RUN'})
    return {'ok': not errors, 'errors': errors, 'checks': checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='new output file; never overwrites')
    parser.add_argument('--self-check', action='store_true', help='confirm oracle rejects deliberately wrong golds')
    args = parser.parse_args()
    suite_path = ROOT / 'eval/workspace_acceptance_v1.json'
    suite = json.loads(suite_path.read_text(encoding='utf-8'))
    from aiyykf.data.generator import generate, GeneratorConfig
    from aiyykf.knowledge.corpus import load_corpus
    from aiyykf.knowledge.versions import version_identity
    from aiyykf.core.assets import corpus_dir
    def denied(*a, **k):
        raise RuntimeError('network forbidden during acceptance preparation')
    socket.socket.connect = denied
    socket.create_connection = denied
    docs = {version_identity(doc): doc for doc in load_corpus(corpus_dir())}
    with tempfile.TemporaryDirectory(prefix='aiyykf-oracle-') as temporary:
        config = suite['dataset']
        generated = generate(GeneratorConfig(template_version=config['template'], seed=config['seed'], schema_version=config['schema']), Path(temporary))
        with closing(sqlite3.connect(generated.database_path)) as conn:
            report = audit(suite, conn, docs)
            if args.self_check:
                bad_amount = copy.deepcopy(suite)
                bad_amount['cases'][0]['expected']['cent'] += 1
                bad_policy = copy.deepcopy(suite)
                next(c for c in bad_policy['cases'] if c['kind'] == 'policy')['expected']['anchors'].append('THIS IS NOT A POLICY CLAUSE')
                if audit(bad_amount, conn, docs)['ok'] or audit(bad_policy, conn, docs)['ok']:
                    raise RuntimeError('oracle accepted a deliberate incorrect gold')
                report['oracle_negative_checks'] = 2
    report.update(suite_id=suite['suite_id'], suite_sha256=digest(suite_path), profile='zero-network-oracle-audit',
                  model_calls=0, embedding_calls=0, spend=0, spend_currency='CNY', real_quality_status='NOT_RUN',
                  counts={kind: sum(c['kind'] == kind for c in suite['cases']) for kind in sorted({c['kind'] for c in suite['cases']})},
                  source_hashes={p.name: digest(p) for p in sorted(corpus_dir().glob('*.md'))},
                  generator_sha256=digest(ROOT/'backend/src/aiyykf/data/generator.py'))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write('\n')
    print(json.dumps({k: report[k] for k in ['ok', 'errors', 'counts', 'model_calls', 'spend', 'real_quality_status']}, ensure_ascii=False))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
