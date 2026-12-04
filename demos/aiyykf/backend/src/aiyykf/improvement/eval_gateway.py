"""Opt-in eval gateway; no production wiring or automatic paid execution."""
import json
import time
import urllib.request

from ..agents.model_gateway import ModelGateway,ModelReply
from .eval_spend import SpendStopped,count


class BudgetedEvalGateway(ModelGateway):
    def __init__(self,*,ledger,input_token_counter,input_limit,output_limit,transport=None,**kwargs):
        super().__init__(**kwargs)
        if self.model!=ledger.model or self.stream or self._test_double or self.offline:
            raise SpendStopped('explicit matching non-stream model required')
        if not callable(input_token_counter) or min(count(input_limit),count(output_limit))<=0:
            raise SpendStopped('provider-compatible full-payload token counter and ceilings required')
        self._admitted_endpoint=self.base_url
        self.ledger=ledger
        self.input_token_counter=input_token_counter
        self.input_limit=input_limit
        self.output_limit=output_limit
        self.transport=transport or self._transport

    def _transport(self,payload):
        request=urllib.request.Request(self.base_url.rstrip('/')+'/chat/completions',data=json.dumps(payload).encode(),
            headers={'Content-Type':'application/json','Authorization':'Bearer '+self.api_key},method='POST')
        with urllib.request.urlopen(request,timeout=self.timeout) as response:
            return json.loads(response.read())

    def respond(self,messages,tool_schemas=None,*,deadline=None):
        if self.model!=self.ledger.model or self.base_url!=self._admitted_endpoint:
            raise SpendStopped('model or endpoint changed after pricing admission')
        if self.offline or self.is_stub:
            return super().respond(messages,tool_schemas,deadline=deadline)
        if self.stream:
            raise SpendStopped('stream fallback is disabled in paid eval')
        if deadline is not None and time.monotonic()>=deadline:
            raise SpendStopped('deadline reached before request')
        if self.request_budget is not None:self.request_budget.require()
        payload={**self._sampling_params(),'model':self.model,'messages':messages,'max_tokens':self.output_limit,'stream':False}
        if tool_schemas:payload['tools']=[{'type':'function','function':tool} for tool in tool_schemas]
        tokens=count(self.input_token_counter(payload))
        if tokens>self.input_limit:
            raise SpendStopped('prompt exceeds preflight token ceiling')
        attempt=self.ledger.reserve(self.input_limit,self.output_limit)
        started=time.perf_counter()
        try:
            body=self.transport(payload)
            self.ledger.settle(attempt,body.get('usage'))
        except BaseException as exc:
            self.ledger.unknown(attempt)
            if isinstance(exc,SpendStopped):raise
            raise SpendStopped('request failed; charge unknown, no retry permitted') from exc
        choice=(body.get('choices') or [{}])[0]
        message=choice.get('message') or {}
        finish=choice.get('finish_reason') or ''
        reply=ModelReply(content=message.get('content'),tool_calls=message.get('tool_calls') or [],model=body.get('model') or self.model,
            usage=body['usage'],finish_reason=finish,truncated=finish=='length',latency_ms=(time.perf_counter()-started)*1000)
        self._record_call(reply,duration_ms=reply.latency_ms)
        if not reply.ok or reply.truncated:
            # Known usage remains charged; failed pilot must not continue automatically.
            self.ledger.unknown(attempt)
            raise SpendStopped('incomplete response; paid eval stopped')
        return reply
