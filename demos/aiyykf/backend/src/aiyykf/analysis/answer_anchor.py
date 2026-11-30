"""Select an executed answer result from explicit user intent, never model numbers."""
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from .nl_period import parse_period


def requested_metric_ids(question,history,catalog):
    def matches(text):
        found=set()
        for mid,metric in catalog.metrics.items():
            terms=[metric.name,*metric.aliases]
            if re.search(r'(?<![A-Za-z0-9])'+re.escape(mid)+r'(?![A-Za-z0-9])',text) or any(t and t in text for t in terms):
                found.add(mid)
        # Canonical shorter labels also appear in names (退款 vs 成功退款金额).
        for term,mid in [('净收款','M03'),('退款','M02'),('支付金额','M01')]:
            if term in text:found.add(mid)
        return found
    wanted=matches(question)
    if wanted:return wanted
    if re.search(r'换成|改成|同月|那|呢',question):
        for message in reversed(history or []):
            if message.get('role')=='user':
                wanted=matches(message.get('content',''))
                if wanted:return wanted
    return set()


def select_answer_anchor(final,store,fact_ids,question,history,catalog):
    fallback=store.get(fact_ids[-1]) if fact_ids and fact_ids[-1] in store else next(reversed(store.values()),None)
    if catalog is None:return fallback
    wanted=requested_metric_ids(question,history,catalog)
    if not wanted:return fallback
    period=parse_period(question,datetime.now(ZoneInfo('Asia/Shanghai')).date())
    matches=[]
    for observation in final.get('observations') or []:
        if observation.get('tool')!='query_metrics' or observation.get('status')!='ok':continue
        try:data=json.loads(observation.get('summary') or '{}')
        except (ValueError,TypeError):continue
        spec=data.get('spec') or {};result=store.get(data.get('result_id'))
        if result is None or not wanted<=set(spec.get('metric_ids') or []):continue
        actual=spec.get('period') or {}
        if period and any(actual.get(k)!=period[k] for k in ('start','end')):continue
        matches.append(result)
    return matches[-1] if matches else None
