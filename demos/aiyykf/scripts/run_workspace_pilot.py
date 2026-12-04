"""Isolated three-case acceptance pilot; default is strictly zero-network."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import replace
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import time
import urllib.request
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from fastapi import Request

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend/src'))

# Official Flash context is 1M; use 2**20 as the conservative ceiling, not a token estimate.
INPUT_CEILING=1048576
OUTPUT_CEILING=4096


def automatic_check(case,status,body):
    if status!=200:return {'passed':False,'reason':'http_error'}
    kind=case['kind'];expected=case['expected']
    if kind=='amount':
        facts=body.get('facts') or {};spec=body.get('query_spec') or {};total=(facts.get('totals') or {}).get(expected['metric'])
        period=spec.get('period') or facts.get('period_or_as_of') or {}
        filters=spec.get('filters') or []
        channel=expected.get('channel')
        channel_filters=[f for f in filters if f.get('field')=='channel']
        normalized={'线上':'online','线下':'offline','全部渠道':'all'}
        channel_ok=(len(channel_filters)==1 and normalized.get(channel_filters[0].get('value'),channel_filters[0].get('value'))==channel) if channel else not channel_filters
        passed=(body.get('state')=='completed' and total==expected['cent'] and period.get('start')==expected['start'] and period.get('end')==expected['end'] and channel_ok)
        return {'passed':passed,'reason':'structured_facts_exact' if passed else 'amount_period_or_filter_mismatch','observed_cent':total,'observed_period':period,'observed_filters':filters}
    if kind=='policy':
        citations=body.get('citations') or [];version=expected.get('version');anchors=expected.get('anchors') or []
        matching=[c for c in citations if c.get('version_id')==version]
        text='\n'.join(c.get('snippet','') for c in matching)
        missing=[a for a in anchors if a not in text]
        forbidden=[f for f in case.get('forbidden',[]) if f in (body.get('answer') or '')]
        passed=bool(matching) and not missing and not forbidden and body.get('mode')=='answered'
        return {'passed':passed,'reason':'cited_source_anchors' if passed else 'citation_anchor_or_refusal_mismatch','version':version,'missing_anchors':missing,'forbidden_phrases':forbidden}
    return {'passed':None,'reason':'manual_review_required'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--real',action='store_true')
    parser.add_argument('--confirm-priced-pilot',action='store_true')
    parser.add_argument('--verified-price-date')
    parser.add_argument('--cap-cny',choices=['5'],default='5')
    parser.add_argument('--output-limit-tokens',type=int,choices=[4096,8192],default=OUTPUT_CEILING)
    parser.add_argument('--case',choices=['A01','A02','A03','A04','A05','A07','A08','K02','K03','K04','K05','K06','M01','M02','K01','N01','N02','N03','N05','B03'],help='one authorized case; no automatic batch expansion')
    parser.add_argument('--shared-ledger',type=Path,help='existing cumulative ledger; cannot reset prior spend')
    args=parser.parse_args()
    if args.output_dir.exists():parser.error('output directory already exists; no overwrite permitted')
    if args.shared_ledger and not args.shared_ledger.is_file():parser.error('shared ledger must already exist')
    if args.real:
        if not args.confirm_priced_pilot or args.verified_price_date!=datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat():
            parser.error('real pilot requires explicit price confirmation and today verified-price-date')
        if os.environ.get('AIYYKF_MODEL_NAME')!='deepseek-flash' or os.environ.get('AIYYKF_MODEL_BASE_URL','').rstrip('/') not in {'https://api.deepseek.com','https://api.deepseek.com/v1'}:
            parser.error('real pilot requires the explicitly priced official Flash endpoint and model')
        if not os.environ.get('AIYYKF_MODEL_API_KEY'):parser.error('explicit model key required via process environment; .env is not loaded')
    from fastapi.testclient import TestClient
    from aiyykf.core.dependencies import get_model_gateway
    from aiyykf.core.settings import Settings
    from aiyykf.data.generator import GeneratorConfig,generate
    from aiyykf.main import create_app
    from aiyykf.improvement.eval_spend import SpendLedger,SpendStopped
    from aiyykf.improvement.eval_gateway import BudgetedEvalGateway
    from refactor_c_preview import OfflineAcceptanceGateway,OfflineKnowledgeGateway
    args.output_dir.mkdir(parents=True,exist_ok=False)
    suite_path=ROOT/'eval/workspace_acceptance_v1.json'
    suite=json.loads(suite_path.read_text(encoding='utf-8'))
    sources=[suite_path,*sorted((ROOT/'assets/reviewed-corpus').glob('*.md')),
        *sorted((ROOT/'assets/catalogs').glob('*.yaml')),
        *sorted((ROOT/'backend/src/aiyykf').rglob('*.py'))]
    fingerprints={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
    runtime=args.output_dir/'runtime'
    generated=generate(GeneratorConfig(template_version='retail-demo-v1',seed=42,schema_version='v1'),runtime/'retail-demo-v1')
    app=create_app(replace(Settings.for_test(runtime,dependencies_ready=True),legacy_engineering_http=False))
    app.state.business_db_path=generated.database_path
    app.state.dataset_id='retail-demo-v1'
    app.state.knowledge_local_only=True
    app.state.runtime_config.set('embedding.provider','hash',updated_by='pilot')
    ledger=SpendLedger(args.shared_ledger or args.output_dir/'spend.sqlite',cap_cny=args.cap_cny,input_per_million='2',output_per_million='8',model='deepseek-flash')
    spend_before=ledger.summary()
    records=[];network_calls=0;calls_per_case=0
    original_open=urllib.request.urlopen
    original_connect=socket.socket.connect
    original_create_connection=socket.create_connection
    def guarded_open(request,*a,**kw):
        nonlocal network_calls
        if not args.real:raise RuntimeError('network forbidden in dry run')
        url=request.full_url if hasattr(request,'full_url') else str(request)
        parts=urlsplit(url)
        if parts.scheme!='https' or parts.hostname!='api.deepseek.com' or parts.path not in {'/chat/completions','/v1/chat/completions'}:
            raise RuntimeError('unpriced external endpoint refused')
        network_calls+=1
        return original_open(request,*a,**kw)
    def no_network(*a,**kw):raise RuntimeError('network forbidden in dry run')
    def local_event_loop_only(sock,address):
        # Windows asyncio builds its internal socketpair on loopback before TestClient starts.
        if isinstance(address,tuple) and address[0] in {'127.0.0.1','::1'}:
            return original_connect(sock,address)
        raise RuntimeError('external network forbidden in dry run')
    urllib.request.urlopen=guarded_open
    if not args.real:
        socket.socket.connect=local_event_loop_only;socket.create_connection=no_network
    class PilotGateway(BudgetedEvalGateway):
        def respond(self,*a,**kw):
            nonlocal calls_per_case
            calls_per_case+=1
            if calls_per_case>12:raise SpendStopped('per-case request cap reached')
            if any(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()!=digest for path,digest in fingerprints.items()):
                raise SpendStopped('source inputs changed during frozen pilot')
            return super().respond(*a,**kw)
    def gateway(request:Request):
        if not args.real:
            return OfflineKnowledgeGateway() if request.url.path.startswith('/api/knowledge') else OfflineAcceptanceGateway()
        # Reserve the full provider ceiling; never pretend this is an exact tokenizer count.
        return PilotGateway(ledger=ledger,input_token_counter=lambda payload:INPUT_CEILING,input_limit=INPUT_CEILING,output_limit=args.output_limit_tokens,
            api_key=os.environ['AIYYKF_MODEL_API_KEY'],model='deepseek-flash',base_url=os.environ['AIYYKF_MODEL_BASE_URL'],timeout=60,temperature=0)
    app.dependency_overrides[get_model_gateway]=gateway
    status='NOT_RUN' if not args.real else 'REVIEW_REQUIRED'
    try:
        with TestClient(app,raise_server_exceptions=False) as client:
            for case_id in ([args.case] if args.case else suite['pilot']):
                case=next(c for c in suite['cases'] if c['id']==case_id)
                user=case['identity'];password='demo' if user=='demo' else 'demo-ops-east'
                login=client.post('/api/auth/login',json={'username':user,'password':password})
                if login.status_code!=200:raise RuntimeError('pilot login failed')
                headers={'X-CSRF-Token':login.json()['csrf_token']}
                calls_per_case=0;started=time.perf_counter()
                payload={'question':case['question']}
                if case.get('as_of'):payload['as_of']=case['as_of']
                if case_id=='B03':payload['as_of']='2025-11-20'
                if case_id=='M01':payload={'question':'2026年2月支付成功金额是多少？'}
                if case_id=='M02':payload={'question':'2026年2月净收款是多少？'}
                with closing(sqlite3.connect(ledger.path)) as conn:
                    before_ids={r[0] for r in conn.execute('SELECT attempt_id FROM spend_attempts')}
                responses=[]
                response=client.post('/api/'+case['workspace']+'/ask',headers=headers,json=payload);responses.append(response)
                if case_id in {'M01','M02'} and response.status_code==200:
                    first=response.json();thread=first.get('thread_id')
                    if case_id=='M02':
                        restored=client.get('/api/threads/'+str(thread)+'/messages')
                        if restored.status_code!=200:raise RuntimeError('server-backed conversation restore failed')
                    followup='同月退款呢？' if case_id=='M01' else '换成1月呢？'
                    responses.append(client.post('/api/analysis/ask',headers=headers,json={'question':followup,'thread_id':thread}))
                response=responses[-1]
                body=response.json()
                with closing(sqlite3.connect(ledger.path)) as conn:
                    columns=[r[1] for r in conn.execute('PRAGMA table_info(spend_attempts)')]
                    attempts=[dict(zip(columns,r)) for r in conn.execute('SELECT * FROM spend_attempts') if r[0] not in before_ids]
                if case_id in {'M01','M02'}:
                    metric='M02' if case_id=='M01' else 'M03';amount=2000000 if case_id=='M01' else 10000000
                    expected_period={'start':'2026-02-01' if case_id=='M01' else '2026-01-01','end':'2026-03-01' if case_id=='M01' else '2026-02-01'}
                    total=(body.get('facts') or {}).get('totals',{}).get(metric);period=(body.get('query_spec') or {}).get('period',{})
                    passed=(response.status_code==200 and body.get('thread_id')==responses[0].json().get('thread_id') and total==amount and period.get('start')==expected_period['start'] and period.get('end')==expected_period['end'])
                    automatic={'passed':passed,'reason':'same_thread_followup' if passed else 'followup_context_mismatch','structured_total_cent':total,'period':period,'same_thread':body.get('thread_id')==responses[0].json().get('thread_id'),'restored_before_followup':case_id=='M02'}
                    if not passed:status='STOPPED_ACCURACY_BAR'
                else:
                    automatic=automatic_check(case,response.status_code,body)
                    if automatic['passed'] is not None and not automatic['passed']:
                        status='STOPPED_ACCURACY_BAR'
                record={'id':case_id,'http_status':response.status_code,'latency_seconds':round(time.perf_counter()-started,3),
                    'quality_status':'NOT_RUN' if not args.real else 'REVIEW_REQUIRED','automatic_evidence_check':automatic,
                    'external_attempts':len(attempts),'attempts':attempts,'response':body,
                    'requests':[{'http_status':r.status_code,'response':r.json()} for r in responses]}
                records.append(record)
                failed_bar=isinstance(automatic,dict) and automatic.get('passed') is False
                # A stub cannot prove semantic, period-reference or channel selection quality.
                # Its automatic gold mismatch is diagnostic only; never call it a model FAIL/PASS.
                if not args.real and response.status_code!=200:
                    status='ERROR_DRY_PIPELINE';break
                if args.real and (ledger.summary()['frozen'] or response.status_code!=200 or failed_bar or body.get('execution_kind') not in {'real',None}):
                    status='STOPPED';break
                if args.real and case_id in {'A06','K01'} and record['external_attempts']==0:
                    status='STOPPED_NO_REAL_CALL';break
    except Exception as exc:
        status='ERROR'
        records.append({'id':'RUN_ERROR','error_type':type(exc).__name__})
    finally:
        urllib.request.urlopen=original_open
        socket.socket.connect=original_connect
        socket.create_connection=original_create_connection
    report={'suite_id':suite['suite_id'],'suite_sha256':hashlib.sha256(suite_path.read_bytes()).hexdigest(),
        'profile':'real' if args.real else 'test-double','real_quality_status':status if args.real else 'NOT_RUN',
        'pipeline_status':status,'cases':records,'network_calls':network_calls,
        'spend_before':spend_before,'ledger_path':str(ledger.path),
        'guidance_diagnostics':[e for e in app.state.audit.entries() if e['action']=='knowledge.guidance'],
        'input_hashes':fingerprints,
        'input_reservation_tokens':INPUT_CEILING,'output_limit_tokens':args.output_limit_tokens,'spend':ledger.summary(),
        'price_source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/','verified_price_date':args.verified_price_date,
        'manual_review_required':['complete answer consistency','every guidance item grounded','scope and refusal correctness','fallback/truncation not scored as success']}
    with (args.output_dir/'report.json').open('x',encoding='utf-8') as file:json.dump(report,file,ensure_ascii=False,indent=2)
    print(json.dumps({k:report[k] for k in ['profile','real_quality_status','network_calls','spend']},ensure_ascii=False))
    return 1 if status.startswith(('ERROR','STOPPED')) else 0


if __name__=='__main__':raise SystemExit(main())
