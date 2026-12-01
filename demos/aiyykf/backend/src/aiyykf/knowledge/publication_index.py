"""A publication owns its vector collection; its directory is the switch point."""
import hashlib
import json
import os
import uuid
import time
from pathlib import Path

from .pipeline import build_index_material, rebuild_vector_index, compute_index_fingerprint, _app_corpus_dir
from .vector import QdrantVectorStore

MARKER = '.search-index.json'


def snapshot_index_builder(app, runtime, final_path, *, timeout_seconds=120):
    def build(snapshot):
        from ..core.runtime_config import resolve_embedding_settings
        from .embeddings import get_embedding_provider
        material = build_index_material(snapshot, runtime=runtime)
        provider = get_embedding_provider(settings=resolve_embedding_settings(runtime))
        local = bool(getattr(app.state, 'knowledge_local_only', False))
        factory = getattr(app.state, 'publication_vector_factory', None)
        namespace = hashlib.sha256(str(Path(final_path).resolve()).encode()).hexdigest()[:12]
        collection = f'aiyykf_pub_{namespace}_{uuid.uuid4().hex[:12]}'
        vector = None if local else (factory(collection) if factory else QdrantVectorStore(
            host=os.environ.get('AIYYKF_QDRANT_HOST') or '127.0.0.1', port=int(os.environ.get('AIYYKF_QDRANT_PORT') or 6333), collection=collection))
        if vector is not None and not vector.available():
            raise RuntimeError('向量库不可用，发布未切换；请修复连接后重试')
        if vector is not None:
            result = rebuild_vector_index(material['chunks'], provider, vector,
                deadline=time.monotonic() + max(float(timeout_seconds), 1.0))
            if result['points'] != len(material['chunks']):
                raise RuntimeError('候选索引点数与切块数不一致')
        fingerprint = compute_index_fingerprint(pack_id=str(Path(final_path).resolve()), docs=material['docs'], chunking_fp=material['chunking_fp'], embedding_profile=provider.profile_id)
        marker = {'mode': 'local' if local else 'vector', 'collection': collection if not local else None,
            'fingerprint': fingerprint, 'chunks': len(material['chunks']), 'embedding_profile': provider.profile_id,
            'vector_key_schema': 'document_version'}
        (Path(snapshot)/MARKER).write_text(json.dumps(marker), encoding='utf-8')
    return build


def snapshot_marker(app):
    source=Path(_app_corpus_dir(app))
    runtime=getattr(app.state,'runtime_config',None)
    override=runtime.get('maintenance.embedding_index') if runtime else None
    if override:
        candidate=json.loads(override)
        if candidate.get('corpus_signature')==corpus_signature(source):
            return candidate
    path = source/MARKER
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def published_vector_store(app):
    marker = snapshot_marker(app)
    if not marker or marker['mode'] == 'local':
        return None
    store = QdrantVectorStore(host=os.environ.get('AIYYKF_QDRANT_HOST') or '127.0.0.1',
        port=int(os.environ.get('AIYYKF_QDRANT_PORT') or 6333), collection=marker['collection'])
    store.read_only = True
    store.embedding_profile = marker['embedding_profile']
    store.versioned_keys = marker.get('vector_key_schema') == 'document_version'
    return store


def corpus_signature(path):
    digest=hashlib.sha256()
    for file in sorted(Path(path).glob('*.md')):
        digest.update(file.name.encode())
        digest.update(file.read_bytes())
    return digest.hexdigest()


def record_snapshot_index(app, runtime):
    marker = snapshot_marker(app)
    if marker and marker['mode']=='vector':
        from .pipeline import INDEX_FINGERPRINT_KEY, INDEX_COUNTS_KEY, INDEX_LAST_ERROR_KEY
        runtime.set(INDEX_FINGERPRINT_KEY, marker['fingerprint'], updated_by='publication')
        runtime.set(INDEX_COUNTS_KEY, json.dumps({'chunks':marker['chunks'],'points':marker['chunks']}), updated_by='publication')
        runtime.clear(INDEX_LAST_ERROR_KEY)
