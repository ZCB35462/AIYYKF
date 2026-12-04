"""Deterministic refusal of known unsupported or unauthorized value requests."""
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

from ..core.question_intent import is_personal_amount, is_business_value


def business_today():
    return datetime.now(ZoneInfo('Asia/Shanghai')).date()


def data_request_refusal(question, identity, database_path, catalog, history=None):
    if is_personal_amount(question):
        return {'code': 'PERSONAL_AMOUNT_UNAVAILABLE',
            'answer': '当前尚未接入个人报销、薪资等明细，也未建立账号与员工身份及个人数据权限的对应关系，无法计算你的个人金额。请联系管理员确认数据接入；如需了解报销标准、材料或流程，请到制度问答。'}
    if not is_business_value(question):
        return None
    from .answer_anchor import requested_metric_ids
    from .nl_period import parse_period
    period = parse_period(question, business_today())
    metrics = requested_metric_ids(question, history or [], catalog) if catalog else set()
    if '收款' in question and not metrics:
        return {'code': 'METRIC_CLARIFICATION_REQUIRED', 'period': period,
            'answer': '你要查支付成功金额，还是扣除成功退款后的净收款？请明确统计口径；系统不会把两者当成同一个金额。'}
    if not period or not metrics or not metrics <= {'M01', 'M02', 'M03', 'M04', 'M06'}:
        return None
    # Coverage is read only within the caller's authorized published DM rows.
    from .executor import _open_readonly
    try:
        with closing(_open_readonly(database_path)) as conn:
            from ..data.dm_views import verify_published_views
            if verify_published_views(conn):
                return None
            scopes = sorted(identity.data_scopes)
            if not scopes:
                return None
            where = '' if {'*', 'CN-ALL'} & set(scopes) else ' WHERE region_code IN (' + ','.join('?' for _ in scopes) + ')'
            lo, hi = conn.execute('SELECT min(business_date),max(business_date) FROM dm_cash' + where, [] if not where else scopes).fetchone()
            predicate = (where + ' AND ' if where else ' WHERE ') + 'business_date>=? AND business_date<?'
            count = conn.execute('SELECT count(*) FROM dm_cash' + predicate,
                ([] if not where else scopes) + [period['start'], period['end']]).fetchone()[0]
    except (OSError, sqlite3.Error):
        return None
    if lo and hi and (period['start'] > hi[:10] or period['end'] <= lo[:10]):
        if period['start'] > business_today().isoformat():
            return {'code': 'REQUESTED_PERIOD_NOT_STARTED', 'period': period,
                'answer': f"所问期间为 {period['start']} 至 {period['end']}（不含结束日），该期间尚未开始。当前已授权数据覆盖 {lo[:10]} 至 {hi[:10]}；未来期间没有可确认的累计值，不能据此判断金额为零。"}
        return {'code': 'REQUESTED_PERIOD_UNAVAILABLE', 'period': period,
            'answer': f"所问期间为 {period['start']} 至 {period['end']}（不含结束日），当前已授权数据仅覆盖 {lo[:10]} 至 {hi[:10]}，没有该期间的数据，不能据此判断金额为零。请修改期间，或联系管理员补充数据。"}
    if count == 0:
        return {'code': 'REQUESTED_PERIOD_NO_EVENTS', 'period': period,
            'answer': f"所问期间 {period['start']} 至 {period['end']}（不含结束日）在当前授权范围内没有匹配的现金事件。事件缺失不代表金额为零；数据是否完整、是否已更新到该期间仍需核对，不能仅凭最早和最晚日期确认。"}
    return None


def region_names(database_path):
    try:
        with closing(sqlite3.connect(database_path.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
            return {name:code for code,name in conn.execute('SELECT region_code,region_name FROM dim_region')}
    except (OSError,sqlite3.Error):
        return {}


def request_refusal(question,identity,regions,catalog=None):
    scope=set(identity.data_scopes)
    denied=[code for name,code in regions.items() if (name in question or code in question) and code not in scope]
    if denied and not scope.intersection({'*','CN-ALL'}):
        return {'code':'REQUESTED_SCOPE_DENIED','answer':'所请求的地区不在当前账号的数据范围内，无法提供该范围数据。若要查询已授权地区，请明确指定地区和期间。'}
    # Only value requests are blocked. Definitions and explicit supported alternatives remain usable.
    if re.search(r'(?:是什么|什么意思|定义|含义|怎么定义|如何定义)',question):
        return None
    if re.search(r'(?:利润|毛利|净利)(?:额|金额)?(?:是|为|有|约|大概|总共|合计|共|多少|几|？|\?)',question):
        alternatives=('净收款','支付金额','支付成功金额','退款金额')
        if any(term in question for term in alternatives):return None
        if catalog and any('利润' in metric.name or '毛利' in metric.name or '净利' in metric.name for metric in catalog.metrics.values()):
            return None
        return {'code':'UNSUPPORTED_BUSINESS_FACT','answer':'当前数据未提供计算利润所需的成本和费用，无法给出利润金额。净收款不等于利润；若要查询收付款指标，请明确选择指标和期间。'}
    return None
