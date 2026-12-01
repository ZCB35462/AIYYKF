"""Narrow deterministic boundaries between policy rules and business facts."""
import re


def is_policy_rule(question: str) -> bool:
    return bool(re.search(r'限额|上限|标准|最多|能报销|可以报销|可报销|能报多少|可报多少|流程|材料|规定|规则|条件|制度|定义|什么意思|几号发|什么时候发|发放日期', question))


def is_personal_amount(question: str) -> bool:
    # An actual record remains a data request even when a sentence also asks about rules.
    actual = bool(re.search(r'实际|已经|已报|报销了|发了|到账|领了', question))
    return ((actual or not is_policy_rule(question))
        and bool(re.search(r'我|本人|个人|(?<!其)他|她|某员工|工号|员工编号', question))
        and bool(re.search(r'报销|工资|薪资|薪酬|奖金|补贴', question))
        and bool(re.search(r'多少|几多|金额|总额|合计|到账|发了|领了', question)))


def is_business_value(question: str) -> bool:
    return (not is_policy_rule(question)
        and bool(re.search(r'报销|收款|净收|支付|退款|销售额|库存|工资|薪资|利润', question))
        and bool(re.search(r'多少|几多|金额|总额|合计|总共|本月|这个月|当月|上月|上个月|今年|去年|\d{1,2}月|\d{4}-\d{2}', question)))


def knowledge_boundary(question: str) -> dict | None:
    if is_personal_amount(question):
        return {'mode': 'unsupported', 'reason': 'personal_amount_unavailable',
            'answer': '这是个人数据查询。当前尚未接入个人报销、薪资等记录，也未建立账号与员工身份及个人数据权限的对应关系，无法计算金额。制度问答只能说明规则、材料和流程。'}
    if is_business_value(question):
        return {'mode': 'wrong_workspace', 'reason': 'business_value_request',
            'answer': '这是经营数据查询，请到经营分析确认指标、期间和数据范围。制度资料不能作为实际金额或数量的依据。'}
    return None
