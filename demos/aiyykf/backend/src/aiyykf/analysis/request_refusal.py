"""Deterministic refusal of known unsupported or unauthorized value requests."""
import re
import sqlite3
from contextlib import closing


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
