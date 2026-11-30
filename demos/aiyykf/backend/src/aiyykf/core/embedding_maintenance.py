"""Build first, then atomically enable one embedding connection and index selector."""
import hashlib
import json
import logging
import shutil
from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace

from .runtime_config import resolve_embedding_settings,validate_embedding_overrides
from .state_db import state_connection
from .identity import AccessDenied


def embedding_revision(runtime):
    return int(runtime.get('maintenance.embedding_revision') or 0)


def candidate_values(runtime, values):
    current=resolve_embedding_settings(runtime)
    config={name:values.get(name) if values.get(name) is not None else getattr(current,name) for name in ('provider','base_url','model','api_key')}
    validate_embedding_overrides(config)
    if config['provider']!='hash' and bool(config['base_url'])!=bool(config['model']):
        raise ValueError('检索服务地址与模型名称需要同时填写')
    return config


def run_embedding_task(app,store,runtime,tasks,task_id,config,actor):
    from ..knowledge.pipeline import _app_corpus_dir,INDEX_FINGERPRINT_KEY,INDEX_COUNTS_KEY,INDEX_LAST_ERROR_KEY
    from ..knowledge.publication_index import snapshot_index_builder,corpus_signature,MARKER
    temporary=Path(store._db_path).parent/'maintenance-data'/task_id
    try:
        if tasks.get(task_id)['state']!='queued':return
        tasks.update(task_id,phase='building_index')
        source=Path(_app_corpus_dir(app))
        signature=corpus_signature(source)
        temporary.mkdir(parents=True)
        for file in source.glob('*.md'):shutil.copyfile(file,temporary/file.name)
        overrides=runtime.snapshot()
        overrides.update({'embedding.'+k:v for k,v in config.items()})
        proxy=SimpleNamespace(snapshot=lambda:overrides,get=runtime.get)
        snapshot_index_builder(app,proxy,source)(temporary)
        marker=json.loads((temporary/MARKER).read_text(encoding='utf-8'))
        marker['corpus_signature']=signature
        task=tasks.get(task_id)
        with tasks.lock,state_connection(store._db_path,write=True) as conn:
            latest=store._load_identity(actor.user_id)
            if not latest or latest.grant_revision!=actor.grant_revision or 'publish_config' not in latest.capabilities:
                raise AccessDenied()
            if corpus_signature(Path(_app_corpus_dir(app)))!=signature:
                raise ValueError('制度资料已变化，请重新构建')
            row=conn.execute("SELECT value FROM runtime_config WHERE key='maintenance.embedding_revision'").fetchone()
            revision=int(row[0]) if row else 0
            if revision!=task['payload']['expected_revision']:
                raise ValueError('检索连接已变化，请刷新重试')
            if tasks.get(task_id)['state']!='running':return
            updates={'embedding.'+key:value for key,value in config.items()}
            updates.update({'purpose.embedding.'+key:value for key,value in config.items()})
            updates.update({'maintenance.embedding_index':json.dumps(marker),'maintenance.embedding_revision':str(revision+1),
                INDEX_FINGERPRINT_KEY:marker['fingerprint'],INDEX_COUNTS_KEY:json.dumps({'chunks':marker['chunks'],'points':marker['chunks'] if marker['mode']=='vector' else None})})
            for key,value in updates.items():
                conn.execute('INSERT OR REPLACE INTO runtime_config(key,value,is_secret,updated_by,updated_at) VALUES (?,?,?,?,?)',
                    (key,value,int(key.endswith('.api_key')),actor.user_id,datetime.now(timezone.utc).isoformat()))
            conn.execute('DELETE FROM runtime_config WHERE key=?',(INDEX_LAST_ERROR_KEY,))
            report={'ok':True,'message':'检索连接和索引已启用','local_searchable':True,'index_mode':marker['mode']}
            conn.execute("UPDATE maintenance_tasks SET state='published',phase='published',report_json=?,revision=revision+1 WHERE task_id=?",(json.dumps(report,ensure_ascii=False),task_id))
        app.state.audit.record(action='maintenance.embedding.activate',user_id=actor.user_id,trace_id=task_id,outcome='success',safe_details={'index_mode':marker['mode']})
    except Exception:
        logging.getLogger('aiyykf.maintenance').exception('embedding candidate failed')
        tasks.finish(task_id,'failed',{'ok':False,'message':'检索候选未启用，原连接与索引保持不变；请检查连接后重试'})
    finally:
        if temporary.exists():
            assert temporary.resolve().parent==(Path(store._db_path).parent/'maintenance-data').resolve()
            shutil.rmtree(temporary)
