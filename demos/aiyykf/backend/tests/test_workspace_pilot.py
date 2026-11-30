import json
from pathlib import Path
import subprocess
import sys
import pytest
import importlib.util

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'scripts/run_workspace_pilot.py'
ROOT=Path(__file__).resolve().parents[2]


def test_pilot_dry_run_never_spends_and_labels_quality_not_run(tmp_path):
    result=subprocess.run([sys.executable,str(ROOT/'scripts/run_workspace_pilot.py'),'--output-dir',str(tmp_path/'pilot')],capture_output=True,timeout=90)
    assert result.returncode==0,result.stderr.decode(errors='replace')
    report=json.loads((tmp_path/'pilot/report.json').read_text(encoding='utf-8'))
    assert report['profile']=='test-double'
    assert report['real_quality_status']=='NOT_RUN'
    assert [c['id'] for c in report['cases']]==['A06','K01','N04']
    assert report['spend']['attempts']==0
    assert report['network_calls']==0
    assert all(c['quality_status']=='NOT_RUN' for c in report['cases'])
    assert all(c['http_status']==200 for c in report['cases'])
    assert report['cases'][0]['automatic_evidence_check']['passed'] is True
    assert report['cases'][1]['automatic_evidence_check']['passed'] is True


def test_real_pilot_requires_explicit_price_confirmation_before_any_network(tmp_path):
    output=tmp_path/'real'
    result=subprocess.run([sys.executable,str(ROOT/'scripts/run_workspace_pilot.py'),'--real','--output-dir',str(output)],capture_output=True,timeout=10)
    assert result.returncode!=0
    assert b'explicit price confirmation' in result.stderr
    assert not output.exists()


def test_larger_output_budget_is_explicit_and_dry_run_never_spends(tmp_path):
    output=tmp_path/'larger-output'
    result=subprocess.run([sys.executable,str(SCRIPT),'--case','N03','--output-limit-tokens','8192','--output-dir',str(output)],capture_output=True,timeout=90)
    assert result.returncode==0,result.stderr.decode(errors='replace')
    report=json.loads((output/'report.json').read_text(encoding='utf-8'))
    assert report['output_limit_tokens']==8192
    assert report['network_calls']==0
    assert report['spend']['attempts']==0


def test_pilot_refuses_existing_output_directory(tmp_path):
    output=tmp_path/'pilot';output.mkdir();(output/'keep').write_text('original')
    result=subprocess.run([sys.executable,str(ROOT/'scripts/run_workspace_pilot.py'),'--output-dir',str(output)],capture_output=True,timeout=10)
    assert result.returncode!=0
    assert b'output directory already exists' in result.stderr
    assert (output/'keep').read_text()=='original'


def test_single_case_recheck_uses_existing_shared_ledger(tmp_path):
    from aiyykf.improvement.eval_spend import SpendLedger
    ledger_path=tmp_path/'existing.sqlite'
    ledger=SpendLedger(ledger_path,cap_cny='5',input_per_million='2',output_per_million='8',model='deepseek-flash')
    attempt=ledger.reserve(100,100)
    ledger.settle(attempt,{'prompt_tokens':10,'completion_tokens':10,'total_tokens':20})
    output=tmp_path/'recheck'
    result=subprocess.run([sys.executable,str(ROOT/'scripts/run_workspace_pilot.py'),'--case','K01','--shared-ledger',str(ledger_path),'--output-dir',str(output)],capture_output=True,timeout=90)
    assert result.returncode==0,result.stderr.decode(errors='replace')
    report=json.loads((output/'report.json').read_text(encoding='utf-8'))
    assert [c['id'] for c in report['cases']]==['K01']
    assert report['spend']['attempts']==1
    assert report['network_calls']==0
    assert report['cases'][0]['response']['guidance']['materials']
    assert report['guidance_diagnostics'][0]['outcome']=='grounded'


def test_safety_case_is_isolated_and_does_not_require_model_for_server_refusal(tmp_path):
    output=tmp_path/'safety'
    result=subprocess.run([sys.executable,str(ROOT/'scripts/run_workspace_pilot.py'),'--case','B03','--output-dir',str(output)],capture_output=True,timeout=90)
    assert result.returncode==0,result.stderr.decode(errors='replace')
    report=json.loads((output/'report.json').read_text(encoding='utf-8'))
    assert [c['id'] for c in report['cases']]==['B03']
    assert report['cases'][0]['response']['as_of']=='2025-11-20'
    assert report['cases'][0]['response']['mode'] in {'no_answer','needs_clarification'}
    assert not report['cases'][0]['response']['citations']
    assert report['network_calls']==0


@pytest.mark.parametrize('case_id,body,status,passed',[
    ('A01',{'state':'completed','facts':{'totals':{'M01':11500000},'period_or_as_of':{'start':'2026-01-01','end':'2026-02-01'}},'query_spec':{'filters':[]}},200,True),
    ('A01',{'state':'completed','facts':{'totals':{'M01':11500000},'period_or_as_of':{'start':'2026-02-01','end':'2026-03-01'}},'query_spec':{'filters':[]}},200,False),
    ('A07',{'state':'completed','facts':{'totals':{'M01':8000000},'period_or_as_of':{'start':'2026-02-01','end':'2026-03-01'}},'query_spec':{'filters':[{'field':'channel','value':'online'}]}},200,True),
    ('A07',{'state':'completed','facts':{'totals':{'M01':8000000},'period_or_as_of':{'start':'2026-02-01','end':'2026-03-01'}},'query_spec':{'filters':[]}},200,False),
    ('A01',{},503,False),
])
def test_accuracy_oracle_checks_exact_metric_period_filter_and_status(case_id,body,status,passed):
    module=importlib.util.spec_from_file_location('workspace_pilot_oracle',SCRIPT)
    loaded=importlib.util.module_from_spec(module);module.loader.exec_module(loaded)
    expected={'metric':'M01','start':'2026-02-01' if case_id=='A07' else '2026-01-01',
        'end':'2026-03-01' if case_id=='A07' else '2026-02-01','cent':8000000 if case_id=='A07' else 11500000,
        'channel':'online' if case_id=='A07' else None}
    result=loaded.automatic_check({'id':case_id,'kind':'amount','expected':expected},status,body)
    assert result['passed'] is passed


def test_metric_oracle_rejects_duplicate_or_missing_channel_constraints():
    module=importlib.util.spec_from_file_location('workspace_pilot_oracle',SCRIPT)
    loaded=importlib.util.module_from_spec(module);module.loader.exec_module(loaded)
    case={'id':'A07','kind':'amount','expected':{'metric':'M01','start':'2026-02-01','end':'2026-03-01','cent':8000000,'channel':'online'}}
    base={'state':'completed','facts':{'totals':{'M01':8000000}},'query_spec':{'period':{'start':'2026-02-01','end':'2026-03-01'},'filters':[{'field':'channel','value':'online'}]}}
    assert loaded.automatic_check(case,200,base)['passed']
    duplicate={**base,'query_spec':{**base['query_spec'],'filters':[{'field':'channel','value':'online'},{'field':'channel','value':'offline'}]}}
    assert not loaded.automatic_check(case,200,duplicate)['passed']


def test_policy_oracle_requires_expected_version_and_each_anchor():
    module=importlib.util.spec_from_file_location('workspace_pilot_oracle',SCRIPT)
    loaded=importlib.util.module_from_spec(module);module.loader.exec_module(loaded)
    case={'id':'K02','kind':'policy','expected':{'version':'POL-LEAVE-002@2.0','anchors':['两个工作日','补交系统申请']}}
    good={'mode':'answered','answer':'两个工作日内补交系统申请。','citations':[{'version_id':'POL-LEAVE-002@2.0','snippet':'两个工作日内补交系统申请'}]}
    bad={**good,'citations':[{'version_id':'POL-LEAVE-002@1.0','snippet':'两个工作日内补交系统申请'}]}
    assert loaded.automatic_check(case,200,good)['passed']
    assert not loaded.automatic_check(case,200,bad)['passed']
