from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest


def ledger(tmp_path, cap='1'):
    from aiyykf.improvement.eval_spend import SpendLedger
    return SpendLedger(tmp_path/'spend.sqlite',cap_cny=cap,input_per_million='2',output_per_million='8',model='deepseek-flash')


def test_reservation_is_atomic_and_persists_after_restart(tmp_path):
    from aiyykf.improvement.eval_spend import SpendStopped
    budget=ledger(tmp_path)
    def reserve(_):
        try:return budget.reserve(100000,50000)
        except SpendStopped:return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids=list(pool.map(reserve,range(4)))
    assert len([i for i in ids if i])==1
    assert ledger(tmp_path).summary()['reserved_cny']=='0.6'


def test_settlement_preserves_integer_precision_and_replay_cannot_reset_cap(tmp_path):
    from aiyykf.improvement.eval_spend import SpendStopped
    budget=ledger(tmp_path)
    attempt=budget.reserve(10000,2000)
    budget.settle(attempt,{'prompt_tokens':1000,'completion_tokens':100,'total_tokens':1100})
    assert budget.summary()['metered_upper_cny']=='0.0028'
    assert budget.summary()['reserved_cny']=='0'
    with pytest.raises(SpendStopped):ledger(tmp_path,'5')
    with pytest.raises(SpendStopped):budget.settle(attempt,{'prompt_tokens':1,'completion_tokens':1})


@pytest.mark.parametrize('usage',[{}, {'prompt_tokens':0,'completion_tokens':0}, {'prompt_tokens':True,'completion_tokens':2},
    {'prompt_tokens':1001,'completion_tokens':1}, {'prompt_tokens':1,'completion_tokens':101},
    {'prompt_tokens':10,'completion_tokens':2,'total_tokens':99}])
def test_unknown_or_out_of_reservation_usage_freezes_future_spend(tmp_path,usage):
    from aiyykf.improvement.eval_spend import SpendStopped
    budget=ledger(tmp_path)
    attempt=budget.reserve(1000,100)
    with pytest.raises(SpendStopped):budget.settle(attempt,usage)
    assert budget.summary()['frozen']
    assert budget.summary()['unknown_attempts']==1
    with pytest.raises(SpendStopped):budget.reserve(1,1)


def test_gateway_admission_precedes_transport_and_failure_does_not_retry(tmp_path):
    from aiyykf.improvement.eval_spend import SpendStopped
    from aiyykf.improvement.eval_gateway import BudgetedEvalGateway
    called=[]
    def transport(payload):called.append(payload);raise TimeoutError('unknown charge')
    gateway=BudgetedEvalGateway(ledger=ledger(tmp_path),input_token_counter=lambda payload:50,
        input_limit=100,output_limit=100,transport=transport,api_key='test',base_url='https://api.deepseek.com',model='deepseek-flash')
    with pytest.raises(SpendStopped):gateway.respond([{'role':'user','content':'test'}])
    assert len(called)==1
    with pytest.raises(SpendStopped):gateway.respond([{'role':'user','content':'again'}])
    assert len(called)==1


def test_raw_missing_usage_never_becomes_free_and_oversized_prompt_never_sends(tmp_path):
    from aiyykf.improvement.eval_spend import SpendStopped
    from aiyykf.improvement.eval_gateway import BudgetedEvalGateway
    called=[]
    gateway=BudgetedEvalGateway(ledger=ledger(tmp_path),input_token_counter=lambda payload:101,input_limit=100,output_limit=100,
        transport=lambda payload:called.append(payload),api_key='test',base_url='https://api.deepseek.com',model='deepseek-flash')
    with pytest.raises(SpendStopped):gateway.respond([{'role':'user','content':'x'}])
    assert not called
    assert gateway.ledger.summary()['attempts']==0


def test_gateway_success_uses_all_payload_tokens_and_cannot_increase_output_cap(tmp_path):
    from aiyykf.improvement.eval_gateway import BudgetedEvalGateway
    seen=[]
    def counter(payload):seen.append(payload);return 50
    def transport(payload):return {'model':'deepseek-flash','choices':[{'message':{'content':'ok'},'finish_reason':'stop'}],
        'usage':{'prompt_tokens':50,'completion_tokens':10,'total_tokens':60}}
    gateway=BudgetedEvalGateway(ledger=ledger(tmp_path),input_token_counter=counter,input_limit=100,output_limit=100,
        transport=transport,api_key='test',base_url='https://api.deepseek.com',model='deepseek-flash')
    gateway.bind_turn(max_output_tokens=10000)
    reply=gateway.respond([{'role':'user','content':'x'}],[{'name':'tool','parameters':{}}])
    assert reply.content=='ok'
    assert seen[0]['max_tokens']==100 and seen[0]['tools']
    assert gateway.ledger.summary()['attempts']==1


def test_gateway_raw_missing_usage_freezes_ledger(tmp_path):
    from aiyykf.improvement.eval_spend import SpendStopped
    from aiyykf.improvement.eval_gateway import BudgetedEvalGateway
    gateway=BudgetedEvalGateway(ledger=ledger(tmp_path),input_token_counter=lambda payload:20,input_limit=100,output_limit=100,
        transport=lambda payload:{'choices':[{'message':{'content':'answer'},'finish_reason':'stop'}]},
        api_key='test',base_url='https://api.deepseek.com',model='deepseek-flash')
    with pytest.raises(SpendStopped):gateway.respond([{'role':'user','content':'x'}])
    assert gateway.ledger.summary()['unknown_attempts']==1
    assert gateway.ledger.summary()['reserved_cny']=='0.001'


def test_gateway_cannot_switch_model_after_admission_setup(tmp_path):
    from aiyykf.improvement.eval_spend import SpendStopped
    from aiyykf.improvement.eval_gateway import BudgetedEvalGateway
    called=[]
    gateway=BudgetedEvalGateway(ledger=ledger(tmp_path),input_token_counter=lambda payload:20,input_limit=100,output_limit=100,
        transport=lambda payload:called.append(payload),api_key='test',base_url='https://api.deepseek.com',model='deepseek-flash')
    gateway.model='other-expensive-model'
    with pytest.raises(SpendStopped):gateway.respond([{'role':'user','content':'x'}])
    assert not called
