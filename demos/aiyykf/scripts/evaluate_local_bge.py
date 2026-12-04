"""Fixed development retrieval comparison using installed Ollama, no remote models."""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity, DEMO_DOC_SCOPES
from aiyykf.core.runtime_config import RuntimeConfigStore
from aiyykf.core.retrieval_settings import load_retrieval_release_state
from aiyykf.knowledge.answer import _applicable_docs, _chunks_for, answer_policy_question
from aiyykf.knowledge.corpus import load_corpus, allowed_documents
from aiyykf.knowledge.embeddings import HashEmbeddingProvider, OpenAICompatibleEmbeddingProvider
from aiyykf.knowledge.pipeline import RetrievalProfile, hybrid_retrieve, rebuild_vector_index
from aiyykf.knowledge.vector import QdrantVectorStore
from aiyykf.knowledge.versions import version_identity

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parents[1]
PARAPHRASES = [
    '身体不舒服连续休息两天，单位要求交什么凭据？',
    '急病先口头请假后，线上手续最迟什么时候补齐？',
    '已批的年休假尚未休，想取消，需要谁同意，天数会返还吗？',
    '上班漏刷考勤了，补记录的期限和每月次数是什么？',
    '普通同事五月外派，每晚住店和每天吃饭能报多少？',
    '三月出差四月交报销单，住宿补贴可以套新规吗？',
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(value, message):
    if not value:
        raise RuntimeError(message)


class CachedBGE:
    profile_id = 'openai-compatible/bge-m3'
    production_quality = True

    def __init__(self):
        self.provider = OpenAICompatibleEmbeddingProvider(base_url='http://127.0.0.1:11434/v1', api_key='ollama', model='bge-m3')
        self.cache = {}
        self.embedding_requests = 0

    def embed(self, texts):
        missing = list(dict.fromkeys(text for text in texts if text not in self.cache))
        for start in range(0, len(missing), 4):
            batch = missing[start:start + 4]
            self.embedding_requests += 1
            vectors = self.provider.embed(batch)
            check(len(vectors) == len(batch), 'embedding count mismatch')
            for text, vector in zip(batch, vectors):
                check(len(vector) == 1024 and all(math.isfinite(v) for v in vector), 'invalid embedding shape')
                self.cache[text] = vector
        return [self.cache[text] for text in texts]


def coverage(texts, anchors):
    return [a for a in anchors if not any(a in text for text in texts)]


def main():
    output = Path(tempfile.mkdtemp(prefix='bge-candidate-20261128-', dir=ROOT / 'var'))
    original = {str(p): digest(p) for p in [BASE / 'var/app_state.sqlite', BASE / 'var/retail-demo-v1/business.sqlite']}
    sources = [Path(__file__).resolve(), ROOT / 'docs/plans/49-本地BGE真实检索候选验收.md',
               BASE / 'eval/workspace_acceptance_v1.json', *sorted((BASE / 'assets/reviewed-corpus').glob('*.md')),
               *sorted((BASE / 'assets/chunking').glob('*')), *sorted((BASE / 'backend/src/aiyykf').rglob('*.py'))]
    hashes = {str(p.relative_to(ROOT)): digest(p) for p in sources if p.is_file()}
    report = {'status': 'RUNNING', 'model_calls': 0, 'remote_requests': 0, 'fee_cny': '0',
              'input_hashes': hashes, 'records': [], 'errors': [], 'model_answer_quality': 'NOT_RUN'}
    raw_open = urllib.request.urlopen
    http_counts = {'embedding': 0, 'qdrant': 0, 'metadata': 0}

    def local_only(request, *args, **kwargs):
        url = request.full_url if hasattr(request, 'full_url') else str(request)
        parsed = urlsplit(url)
        check(parsed.scheme == 'http' and parsed.hostname == '127.0.0.1', 'non-local HTTP refused')
        if parsed.port == 11434 and parsed.path in {'/v1/embeddings', '/api/tags', '/api/version'}:
            key = 'embedding' if parsed.path == '/v1/embeddings' else 'metadata'
        elif parsed.port == 6335 and (parsed.path.startswith('/collections') or parsed.path == '/readyz'):
            key = 'qdrant'
        else:
            raise RuntimeError('unapproved local endpoint')
        http_counts[key] += 1
        return raw_open(request, *args, **kwargs)

    runtime = RuntimeConfigStore(db_path=output / 'runtime.sqlite')
    load_retrieval_release_state(runtime)
    try:
        with patch.object(urllib.request, 'urlopen', side_effect=local_only), \
                patch('aiyykf.agents.model_gateway.ModelGateway.respond', side_effect=RuntimeError('dialog model forbidden')):
            models = json.load(urllib.request.urlopen('http://127.0.0.1:11434/api/tags'))['models']
            model = next(m for m in models if m['name'] == 'bge-m3:latest')
            check(model['digest'] == '7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab', 'installed model changed')
            report['model'] = {k: model[k] for k in ('name', 'digest', 'size')}
            corpus = output / 'corpus'
            shutil.copytree(BASE / 'assets/reviewed-corpus', corpus)
            docs = load_corpus(corpus)
            chunks = _chunks_for(docs)
            bge = CachedBGE()
            collection = 'bge-check-' + output.name
            vector = QdrantVectorStore(port=6335, collection=collection)
            check(vector.available(), 'isolated Qdrant unavailable')
            started = time.perf_counter()
            index = rebuild_vector_index(chunks, bge, vector)
            check(index['points'] == len(chunks) == vector.count(), 'index count mismatch')
            report['index'] = {**index, 'collection': collection, 'dim': vector.collection_dim(),
                               'seconds': round(time.perf_counter() - started, 3)}
            vector.read_only = True
            vector.embedding_profile = bge.profile_id
            suite = json.loads((BASE / 'eval/workspace_acceptance_v1.json').read_text(encoding='utf-8'))
            cases = [c for c in suite['cases'] if c['id'] in {'K01', 'K02', 'K03', 'K04', 'K05', 'K06'}]
            # Preregistered approval prerequisite is checked in addition to the existing gold anchors.
            for case in cases:
                if case['id'] == 'K03':
                    case['expected']['anchors'] = [*case['expected']['anchors'], '主管确认']
            ctx = RequestContext(identity=Identity(user_id='candidate', doc_scopes=DEMO_DOC_SCOPES['demo']), trace_id='bge-candidate')
            for variant in ('original', 'paraphrase'):
                for position, case in enumerate(cases):
                    query = case['question'] if variant == 'original' else PARAPHRASES[position]
                    expected = case['expected']
                    visible = _applicable_docs(allowed_documents(ctx, docs), case['as_of'], None)
                    pool = _chunks_for(visible)
                    by_doc = {d.doc_id: d for d in visible}
                    entry = {'id': case['id'], 'variant': variant, 'question': query, 'expected_version': expected['version'], 'arms': {}}
                    for arm, profile, provider, store in [
                        ('bm25', RetrievalProfile('E0'), None, None),
                        ('hash_hybrid', RetrievalProfile('E2'), HashEmbeddingProvider(), None),
                        ('bge_dense', RetrievalProfile('E1'), bge, vector),
                        ('bge_hybrid', RetrievalProfile('E2'), bge, vector),
                    ]:
                        before = time.perf_counter()
                        hits = hybrid_retrieve(query, pool, profile, k=5, embedding_provider=provider, vector_store=store)
                        check(all(h.chunk_id in {c.chunk_id for c in pool} for h in hits), 'retrieval escaped authorized/date pool')
                        target = [h for h in hits if version_identity(by_doc[h.doc_id]) == expected['version']]
                        entry['arms'][arm] = {'target_hit_at_5': bool(target),
                            'missing_anchors': coverage([h.text for h in target], expected['anchors']),
                            'ranking': [h.chunk_id for h in hits],
                            'seconds': round(time.perf_counter() - before, 3)}
                    packed = answer_policy_question(query, corpus, ctx=ctx, as_of=case['as_of'],
                        embedding_provider=bge, vector_store=vector, context_runtime=runtime)
                    manifest = packed.get('context_manifest') or []
                    by_chunk = {c.chunk_id: c for c in pool}
                    matched = [by_chunk[m['chunk_id']].text for m in manifest
                               if m['version_id'] == expected['version'] and m['chunk_id'] in by_chunk]
                    entry['packed'] = {'mode': packed['mode'], 'refusal_reason': packed.get('refusal_reason'),
                        'missing_anchors': coverage(matched, expected['anchors']),
                        'context_chunk_ids': [m['chunk_id'] for m in manifest]}
                    report['records'].append(entry)
                    print(json.dumps({'id': case['id'], 'variant': variant, 'bge_hybrid': entry['arms']['bge_hybrid']['missing_anchors'],
                                      'packed_missing': entry['packed']['missing_anchors']}, ensure_ascii=False), flush=True)
            restricted = RequestContext(identity=Identity(user_id='employee', doc_scopes=frozenset({'employee'})), trace_id='restricted')
            restricted_docs = _applicable_docs(allowed_documents(restricted, docs), '2026-11-25', None)
            restricted_pool = _chunks_for(restricted_docs)
            restricted_hits = hybrid_retrieve('财务费用报销和人事审批', restricted_pool, RetrievalProfile('E2'),
                embedding_provider=bge, vector_store=vector, k=5)
            check(all(h.chunk_id in {c.chunk_id for c in restricted_pool} for h in restricted_hits), 'scope escape')
            empty = RequestContext(identity=Identity(user_id='no-grants'), trace_id='empty')
            check(allowed_documents(empty, docs) == [], 'empty scope is not denied')
            early_docs = _applicable_docs(allowed_documents(ctx, docs), '2025-11-20', None)
            check(not any(d.doc_id == 'POL-LEAVE-002' for d in early_docs), 'unavailable historical version entered pool')
            check(vector.count() == index['points'], 'queries changed index count')
            report['permission_date_checks'] = True
            report['http_counts'] = http_counts
            report['embedding_requests'] = bge.embedding_requests
            report['summary'] = {arm: {'target_hit_at_5': sum(r['arms'][arm]['target_hit_at_5'] for r in report['records']),
                                      'all_anchors_at_5': sum(not r['arms'][arm]['missing_anchors'] for r in report['records']), 'total': 12}
                                 for arm in ('bm25', 'hash_hybrid', 'bge_dense', 'bge_hybrid')}
            report['packed_all_anchors'] = sum(not r['packed']['missing_anchors'] for r in report['records'])
            bar = report['summary']['bge_hybrid']
            report['status'] = 'PASS_CANDIDATE_SAMPLE' if bar['target_hit_at_5'] == bar['all_anchors_at_5'] == report['packed_all_anchors'] == 12 else 'REVIEW_REQUIRED_QUALITY_BAR'
    except Exception as exc:
        report['status'] = 'ERROR'
        report['errors'].append(type(exc).__name__)
        raise
    finally:
        report['inputs_unchanged'] = all(digest(ROOT / p) == value for p, value in hashes.items())
        report['original_files_unchanged'] = all(digest(Path(p)) == value for p, value in original.items())
        runtime.close()
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'report': str(output / 'report.json'), 'status': report['status']}, ensure_ascii=False), flush=True)
    check(report['inputs_unchanged'] and report['original_files_unchanged'], 'original inputs changed')


if __name__ == '__main__':
    main()
