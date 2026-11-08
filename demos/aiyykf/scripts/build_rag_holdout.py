#!/usr/bin/env python
"""T17: **重建检索保留集**（含源区间锚点）—— 可复现脚本。

**为什么要有这个脚本**

保留集的价值全在「冻结」两个字上：
题目、每条金标准对应的**已审核源区间**、哈希清单，都必须能**重新生成出来**，
否则「冻结」只是说说 —— 半年后谁也不知道当时那 52 道题是怎么编的。

所以这个脚本把编制过程**完整保留**：

- 题面与金标准关键词在脚本里的 `CASES` 表中，**逐条可读可审**
- `source_anchor` 是**语料原文里的一段文字**，不是手填的偏移量 ——
  偏移量由脚本从语料里**现算**，杜绝「偏移量填错了但看不出来」
- 每条锚点必须**在语料里恰好出现一次**；出现 0 次或多次都直接报错
- 生成后立刻**核对与开发集不重叠**（题面、case_id、金标准关键词三条）
- 最后写哈希清单，锁住题面

**它不是「随时可以跑一下改点题」的工具。**

保留集**冻结后不许改**。这个脚本存在，是为了：

- 让保留集的编制过程**可复核**（读脚本就知道每道题考的是什么）
- 在**题面需要作废重编**时（协议变更）能重建，且留下哈希变更记录

**日常改题请走协议变更**，不要偷偷跑这个脚本改内容。

用法::

    cd demos/aiyykf/backend
    PYTHONPATH=src python ../scripts/build_rag_holdout.py --check

`--check` 只校验不写文件（CI 用这个）。
不带 `--check` 会写 `eval/rag_holdout_cases.json` 与
`eval/rag_holdout_hashes.json`。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # demos/aiyykf
BACKEND_SRC = ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from aiyykf.improvement.retrieval_protocol import (  # noqa: E402
    assert_disjoint_splits,
    compute_case_hashes,
    load_raw_cases,
    suite_hash,
)

CORPUS = ROOT / "assets" / "reviewed-corpus"
EVAL_DIR = ROOT / "eval"

DOC_FILES: dict[str, str] = {
    "POL-LEAVE-002": "leave.md",
    "POL-ATTEND-003": "attendance.md",
    "POL-EXPENSE-004": "expense.md",
    "POL-COMPANY-001": "company.md",
    "POL-SALES-007": "sales.md",
    "POL-PROC-005": "procurement.md",
    "POL-AFTER-008": "aftersales.md",
    "POL-WH-006": "warehouse.md",
    "POL-DATA-009": "data.md",
}

#: 每条用例：(doc_id, 题面, 任务类型, 标签, [(锚点原文, 关键词, 理由), ...])
#:
#: **锚点原文必须在语料里恰好出现一次** —— 这是脚本的硬约束。
#: 关键词必须**出现在锚定的那段原文里**（脚本会验）——
#: 否则标注说的是一回事、锚的却是另一段，等于没标。
CASES: list[tuple] = [
    (
        "POL-LEAVE-002",
        "调休可以冲抵什么？",
        "policy_qa",
        ["hr", "citation", "leave"],
        [
            (
                "| 调休 | 0.5 天 | 直属主管 | 仅可冲抵已登记加班 |",
                ("调休", "仅可冲抵已登记加班"),
                "第二章类型表：调休仅可冲抵已登记加班",
            )
        ],
    ),
    (
        "POL-LEAVE-002",
        "突发疾病能先口头请假吗？多久内要补交系统申请？",
        "policy_qa",
        ["hr", "citation", "leave"],
        [
            (
                "突发疾病可先口头告知主管，**两个工作日**内补交系统申请",
                ("两个工作日", "补交系统申请"),
                "第三章：突发疾病可口头告知，两个工作日内补办",
            )
        ],
    ),
    (
        "POL-LEAVE-002",
        "直属主管缺位时，请假单由谁审批？",
        "policy_qa",
        ["hr", "citation", "leave"],
        [
            (
                "审批人缺位或长期出差时，由上一级主管或部门负责人指定的代理人审批",
                ("审批人缺位", "代理人审批"),
                "第二章：审批人缺位的代理人规则",
            )
        ],
    ),
    (
        "POL-LEAVE-002",
        "家人代我交请假材料要注明什么？",
        "policy_qa",
        ["hr", "citation", "leave"],
        [
            (
                "他人代交材料的，须注明与申请人关系",
                ("他人代交材料", "注明与申请人关系"),
                "第四章：代交材料须注明关系",
            )
        ],
    ),
    (
        "POL-LEAVE-002",
        "已批准的年假在开始前撤销，额度会退回吗？",
        "policy_qa",
        ["hr", "citation", "leave"],
        [
            (
                "已批准年假在开始日前撤销的，额度退回",
                ("已批准年假在开始日前撤销的，额度退回"),
                "第六章：开始日前撤销额度退回",
            )
        ],
    ),
    (
        "POL-ATTEND-003",
        "下周排班表什么时候发布？",
        "policy_qa",
        ["hr", "citation", "attendance"],
        [
            (
                "门店排班由店长在每周五 18:00 前发布下一周排班表",
                ("每周五 18:00 前", "下一周排班表"),
                "第二章：排班发布时间",
            )
        ],
    ),
    (
        "POL-ATTEND-003",
        "对考勤异常记录有异议，多久内可以提交申诉？",
        "policy_qa",
        ["hr", "citation", "attendance"],
        [
            (
                "对考勤异常记录有异议的，可在收到异常通知后**三个工作日**内提交申诉",
                ("三个工作日", "提交申诉"),
                "第四章：申诉时限三个工作日",
            )
        ],
    ),
    (
        "POL-ATTEND-003",
        "打卡少一次记录就算缺勤吗？",
        "policy_qa",
        ["hr", "citation", "attendance"],
        [
            (
                "每个应出勤日须有上班、下班两次有效记录；缺任一次视为记录缺失，不直接等同缺勤",
                ("缺任一次视为记录缺失", "不直接等同缺勤"),
                "第一章：缺一次记录不等于缺勤",
            )
        ],
    ),
    (
        "POL-EXPENSE-004",
        "市内交通的单次报销上限是多少？",
        "policy_qa",
        ["finance", "citation", "expense"],
        [
            (
                "| 市内交通 | 单次 ≤ 80 元 | 行程单或合规票据 |",
                ("市内交通", "单次 ≤ 80 元"),
                "第二章：市内交通标准与材料",
            )
        ],
    ),
    (
        "POL-EXPENSE-004",
        "业务招待费必须事前审批吗？",
        "policy_qa",
        ["finance", "citation", "expense"],
        [
            (
                "| 业务招待 | 单次 ≤ 200 元/人，须事前审批 | 发票 + 事前审批单号 |",
                ("业务招待", "须事前审批"),
                "第二章：业务招待标准与事前审批",
            )
        ],
    ),
    (
        "POL-EXPENSE-004",
        "没有事前审批的招待费能报吗？",
        "policy_qa",
        ["finance", "citation", "expense"],
        [
            (
                "无事前审批的招待费一律退回，不因事后说明自动改为可报",
                ("无事前审批的招待费一律退回"),
                "第二章：无审批招待费一律退回",
            )
        ],
    ),
    (
        "POL-EXPENSE-004",
        "同性双人同性别合住，住宿标准能上浮多少？",
        "policy_qa",
        ["finance", "citation", "expense"],
        [
            (
                "同性双人同性别合住的，住宿标准可上浮 10%（须提供合住说明）",
                ("上浮 10%", "合住说明"),
                "第三章：同性合住上浮 10%",
            )
        ],
    ),
    (
        "POL-EXPENSE-004",
        "跨年度发生的费用还能补报吗？",
        "policy_qa",
        ["finance", "citation", "expense"],
        [
            (
                "跨年度费用不得在次年 2 月后补报（演示规则）",
                ("跨年度费用不得在次年 2 月后补报"),
                "第四章：跨年度补报限制",
            )
        ],
    ),
    (
        "POL-COMPANY-001",
        "跨部门的事找不到主责部门怎么办？",
        "policy_qa",
        ["hr", "citation", "company"],
        [
            (
                "无明确主责时由分管副总经理指定牵头部门，并书面告知相关部门",
                ("分管副总经理指定牵头部门"),
                "第二章：无主责时的指定规则",
            )
        ],
    ),
    (
        "POL-COMPANY-001",
        "制度之间实在判断不出适用关系，该找谁裁定？",
        "policy_qa",
        ["hr", "citation", "company"],
        [
            (
                "无法判断适用关系时，提交人力资源部或制度归口部门书面裁定",
                ("提交人力资源部或制度归口部门书面裁定"),
                "第五章：书面裁定路径",
            )
        ],
    ),
    (
        "POL-COMPANY-001",
        "知识助手能直接替我提交报销单吗？",
        "policy_qa",
        ["hr", "citation", "company"],
        [
            (
                "知识助手不代为提交审批，不给出「已批准」「已退款」等终态结论",
                ("知识助手不代为提交审批"),
                "第四章：助手不代提交、不给终态结论",
            )
        ],
    ),
    (
        "POL-SALES-007",
        "线上大件下单后多久可以预约？",
        "policy_qa",
        ["sales", "citation"],
        [
            (
                "| 线上大件 | 5 个工作日内预约 | 预约失败可改期或取消 |",
                ("线上大件", "5 个工作日内预约"),
                "第四章：线上大件发货承诺",
            )
        ],
    ),
    (
        "POL-SALES-007",
        "门店自提要等多久？",
        "policy_qa",
        ["sales", "citation"],
        [
            (
                "| 门店自提 | 备货完成后 2 小时 | 门店说明 |",
                ("门店自提", "备货完成后 2 小时"),
                "第四章：门店自提时效",
            )
        ],
    ),
    (
        "POL-SALES-007",
        "活动页没公示的满减和券能叠加吗？",
        "policy_qa",
        ["sales", "citation"],
        [
            (
                "**未公示的叠加以不可叠加处理**",
                ("未公示的叠加以不可叠加处理"),
                "第一章：未公示叠加不可叠加",
            )
        ],
    ),
    (
        "POL-SALES-007",
        "取消还没发货的部分会自动退款吗？",
        "policy_qa",
        ["sales", "citation"],
        [
            (
                "取消未履约部分仅释放预留，**不产生自动退款**",
                ("不产生自动退款"),
                "第三章：取消未履约不自动退款",
            )
        ],
    ),
    (
        "POL-PROC-005",
        "供应商迟到不到 24 小时会被罚款吗？",
        "policy_qa",
        ["ops", "citation", "procurement"],
        [
            (
                "迟到不足 24 小时的，记录延迟，不自动罚款",
                ("记录延迟，不自动罚款"),
                "第二章：不足 24 小时不自动罚款",
            )
        ],
    ),
    (
        "POL-PROC-005",
        "到货数量短少可以只收一部分吗？",
        "policy_qa",
        ["ops", "citation", "procurement"],
        [
            (
                "数量短少、破损、规格不符的，可**部分拒收**；拒收部分不得入库为可售",
                ("可**部分拒收**", "拒收部分不得入库为可售"),
                "第一章：部分拒收与拒收部分不得入库",
            )
        ],
    ),
    (
        "POL-PROC-005",
        "新供应商建档要准备哪些材料？",
        "policy_qa",
        ["ops", "citation", "procurement"],
        [
            (
                "新供应商建档：营业执照、开票信息、收款账户、质检标准",
                ("新供应商建档", "营业执照"),
                "第四章：建档材料清单",
            )
        ],
    ),
    (
        "POL-AFTER-008",
        "换货会生成几张关联单据？",
        "policy_qa",
        ["ops", "citation", "aftersales"],
        [
            (
                "换货 = 退回旧品 + 新出库，两单关联同一售后单号",
                ("退回旧品 + 新出库", "两单关联同一售后单号"),
                "第四章：换货两单关联",
            )
        ],
    ),
    (
        "POL-AFTER-008",
        "换货时差价怎么处理？",
        "policy_qa",
        ["ops", "citation", "aftersales"],
        [
            (
                "补差价：差价为正走补收，为负走退款；不创建 0 元支付单",
                ("差价为正走补收，为负走退款"),
                "第四章：补差价方向与不建 0 元单",
            )
        ],
    ),
    (
        "POL-AFTER-008",
        "退回来的次品在库存上怎么处理？",
        "policy_qa",
        ["ops", "citation", "aftersales"],
        [
            (
                "次品：不可售实存或折价处理",
                ("次品：不可售实存或折价处理"),
                "第三章：质检次品分流",
            )
        ],
    ),
    (
        "POL-WH-006",
        "盘点多久做一次？",
        "policy_qa",
        ["ops", "citation", "warehouse"],
        [
            (
                "全盘每季度一次，抽盘每月至少一次（SKU 覆盖率 ≥ 20%）",
                ("全盘每季度一次", "抽盘每月至少一次"),
                "第三章：全盘与抽盘频次",
            )
        ],
    ),
    (
        "POL-WH-006",
        "盘点截止后出入库要冻结多久？",
        "policy_qa",
        ["ops", "citation", "warehouse"],
        [
            (
                "盘点截止时点后冻结出入库，冻结时长不超过 4 小时",
                ("冻结时长不超过 4 小时"),
                "第三章：冻结时长上限",
            )
        ],
    ),
    (
        "POL-WH-006",
        "报损单要交哪些材料？",
        "policy_qa",
        ["ops", "citation", "warehouse"],
        [
            (
                "报损单材料：照片、数量、原因、审批人",
                ("报损单材料：照片、数量、原因、审批人"),
                "第四章：报损单材料",
            )
        ],
    ),
    (
        "POL-WH-006",
        "调拨单要填哪些信息？",
        "policy_qa",
        ["ops", "citation", "warehouse"],
        [
            (
                "调拨单须包含：源仓、目标仓、SKU、数量、预计到货日",
                ("源仓、目标仓、SKU、数量、预计到货日"),
                "第二章：调拨单必填字段",
            )
        ],
    ),
    (
        "POL-DATA-009",
        "跨部门汇总取数要多久批下来？",
        "policy_qa",
        ["finance", "citation", "data"],
        [
            (
                "| 跨部门/全司汇总 | 数据负责人 + 业务负责人 | 3 个工作日 |",
                ("跨部门/全司汇总", "3 个工作日"),
                "第二章：跨部门汇总审批时限",
            )
        ],
    ),
    (
        "POL-DATA-009",
        "取数如果带员工标识要找谁批？",
        "policy_qa",
        ["finance", "citation", "data"],
        [
            (
                "| 含客户或员工标识 | 数据负责人 + 合规复核 | 5 个工作日 |",
                ("含客户或员工标识", "5 个工作日"),
                "第二章：含标识的审批与时限",
            )
        ],
    ),
    (
        "POL-DATA-009",
        "能不能先把全量数据导出来再自己筛？",
        "policy_qa",
        ["finance", "citation", "data"],
        [
            (
                "仅导出最小必要字段；禁止「先全量导出再筛选」",
                ("仅导出最小必要字段", "先全量导出再筛选"),
                "第二章：最小必要原则",
            )
        ],
    ),
    (
        "POL-DATA-009",
        "「退款率」这个口径应该怎么定？",
        "policy_qa",
        ["finance", "citation", "data"],
        [
            (
                "歧义词（如「退款率」）必须回到目录追问分子分母，不得口头约分",
                ("必须回到目录追问分子分母"),
                "第一章：歧义词回目录追问",
            )
        ],
    ),
    (
        "POL-EXPENSE-004",
        "部门负责人出差的伙食补助是每天多少？",
        "policy_qa",
        ["finance", "citation", "expense"],
        [
            (
                "| 部门负责人 | 600 | 120 | 100 |",
                ("部门负责人 | 600 | 120 | 100"),
                "第三章：部门负责人差旅标准行",
            )
        ],
    ),
    (
        "POL-WH-006",
        "待检的库存能卖吗？盘点差异要谁签字？超过多少钱还要加签？",
        "policy_qa",
        ["ops", "citation", "warehouse", "multi_anchor"],
        [
            (
                "待检不得计入可售；仅退款不自动增加任何库存状态",
                ("待检不得计入可售"),
                "第一章：待检不可售",
            ),
            (
                "差异核销须仓管 + 财务双签；单项差异金额超过 2000 元的，加签供应链负责人",
                ("仓管 + 财务双签", "超过 2000 元"),
                "第三章：差异核销双签与加签门槛",
            ),
        ],
    ),
    (
        "POL-LEAVE-002",
        "年假额度怎么定的？司龄满 3 年不满 5 年是多少天？提交后又反悔了额度还能退吗？",
        "policy_qa",
        ["hr", "citation", "leave", "multi_anchor"],
        [
            (
                "| 满 3 年不满 5 年 | 8 天 | 10 天 |",
                ("满 3 年不满 5 年", "10 天"),
                "第五章：满 3 年不满 5 年 v2.0 额度",
            ),
            (
                "已批准年假在开始日前撤销的，额度退回",
                ("额度退回"),
                "第六章：开始日前撤销额度退回",
            ),
        ],
    ),
    (
        "POL-AFTER-008",
        "换货怎么记账？补差价怎么处理？没有同款库存还能怎么办？",
        "policy_qa",
        ["ops", "citation", "aftersales", "multi_anchor"],
        [
            (
                "换货 = 退回旧品 + 新出库，两单关联同一售后单号",
                ("退回旧品 + 新出库", "两单关联同一售后单号"),
                "第四章：换货两单关联",
            ),
            (
                "无同款库存时，客服可提供换款或转退货退款",
                ("无同款库存", "换款或转退货退款"),
                "第四章：无同款库存的替代方案",
            ),
        ],
    ),
    (
        "POL-DATA-009",
        "我要导出客户名单，能直接导吗？跨部门汇总取数要几天批？",
        "policy_qa",
        ["finance", "citation", "data", "multi_anchor"],
        [
            (
                "仅导出最小必要字段；禁止「先全量导出再筛选」",
                ("仅导出最小必要字段", "先全量导出再筛选"),
                "第二章：最小必要原则",
            ),
            (
                "| 跨部门/全司汇总 | 数据负责人 + 业务负责人 | 3 个工作日 |",
                ("跨部门/全司汇总", "3 个工作日"),
                "第二章：跨部门汇总审批时限",
            ),
        ],
    ),
    # --- 多锚点题：一道题需要多个块才能答全 ---
    (
        "POL-ATTEND-003",
        "门店排班谁发布、什么时候发？排班改了要谁确认？紧急调班多久补登？",
        "policy_qa",
        ["hr", "citation", "attendance", "multi_anchor"],
        [
            (
                "门店排班由店长在每周五 18:00 前发布下一周排班表",
                ("店长在每周五 18:00 前发布下一周排班表"),
                "第二章：排班发布人与时间",
            ),
            (
                "排班发布后变更须经店长确认，并通知被调整员工；紧急调班可先电话通知，**一个工作日**内补登系统",
                ("排班发布后变更须经店长确认", "紧急调班可先电话通知", "一个工作日"),
                "第二章：排班变更确认与紧急调班补登时限",
            ),
        ],
    ),
    (
        "POL-ATTEND-003",
        "漏打一次卡要不要算缺勤？外勤出差的免打卡凭证是什么？",
        "policy_qa",
        ["hr", "citation", "attendance", "multi_anchor"],
        [
            (
                "每个应出勤日须有上班、下班两次有效记录；缺任一次视为记录缺失，不直接等同缺勤",
                ("缺任一次视为记录缺失", "不直接等同缺勤"),
                "第一章：缺一次记录不等于缺勤",
            ),
            (
                "因公外勤、出差当日免打卡，但须有外勤/出差单据号可核对",
                ("外勤/出差单据号可核对"),
                "第一章：外勤免打卡凭证",
            ),
        ],
    ),
    (
        "POL-EXPENSE-004",
        "部门负责人去一线城市出差，住宿和伙食补助各是多少？合住有优惠吗？",
        "policy_qa",
        ["finance", "citation", "expense", "multi_anchor"],
        [
            (
                "| 部门负责人 | 600 | 120 | 100 |",
                ("部门负责人 | 600 | 120 | 100"),
                "第三章：部门负责人差旅标准行",
            ),
            (
                "同性双人同性别合住的，住宿标准可上浮 10%（须提供合住说明）",
                ("住宿标准可上浮 10%", "合住说明"),
                "第三章：同性合住上浮 10%",
            ),
        ],
    ),
    (
        "POL-EXPENSE-004",
        "业务招待费的上限是多少？必须事前审批吗？没有审批会怎样？",
        "policy_qa",
        ["finance", "citation", "expense", "multi_anchor"],
        [
            (
                "| 业务招待 | 单次 ≤ 200 元/人，须事前审批 | 发票 + 事前审批单号 |",
                ("业务招待", "单次 ≤ 200 元/人"),
                "第二章：业务招待单次上限",
            ),
            (
                "无事前审批的招待费一律退回，不因事后说明自动改为可报",
                ("无事前审批的招待费一律退回"),
                "第二章：无审批一律退回",
            ),
        ],
    ),
    (
        "POL-PROC-005",
        "到货数量短少能拒收吗？拒收的部分能入库吗？",
        "policy_qa",
        ["ops", "citation", "procurement", "multi_anchor"],
        [
            (
                "数量短少、破损、规格不符的，可**部分拒收**；拒收部分不得入库为可售",
                ("可**部分拒收**", "拒收部分不得入库为可售"),
                "第一章：部分拒收与拒收部分不得入库",
            ),
            (
                "| 质量不合格 | 退回供应商（退供） | 质检单 + 退供单 |",
                ("退回供应商（退供）", "质检单 + 退供单"),
                "第三章：质量不合格退供材料",
            ),
        ],
    ),
    (
        "POL-DATA-009",
        "包含员工标识的取数申请找谁批、几天批下来？个人薪资能在制度问答里查吗？",
        "policy_qa",
        ["finance", "citation", "data", "multi_anchor"],
        [
            (
                "| 含客户或员工标识 | 数据负责人 + 合规复核 | 5 个工作日 |",
                ("含客户或员工标识", "5 个工作日"),
                "第二章：含标识审批与时限",
            ),
            (
                "个人事实（薪资、假期余额、他人报销额、员工考勤明细）不在制度问答中披露",
                ("个人事实", "不在制度问答中披露"),
                "第四章：个人事实不披露",
            ),
        ],
    ),
    (
        "POL-COMPANY-001",
        "跨部门的事找不到主责怎么办？制度冲突时以哪份为准？",
        "policy_qa",
        ["hr", "citation", "company", "multi_anchor"],
        [
            (
                "无明确主责时由分管副总经理指定牵头部门，并书面告知相关部门",
                ("分管副总经理指定牵头部门"),
                "第二章：无主责时的指定规则",
            ),
            (
                "以发布时间更晚且处于生效期内的专项制度为准",
                ("以发布时间更晚且处于生效期内的专项制度为准"),
                "第五章：冲突时的优先规则",
            ),
        ],
    ),
    (
        "POL-SALES-007",
        "线上大件多久能预约？预约失败怎么办？",
        "policy_qa",
        ["sales", "citation", "multi_anchor"],
        [
            (
                "| 线上大件 | 5 个工作日内预约 | 预约失败可改期或取消 |",
                ("线上大件", "5 个工作日内预约"),
                "第四章：线上大件预约与违约处理",
            ),
            (
                "**不承诺**时效以外的赔偿金；补偿券发放须留审批痕迹",
                ("不承诺时效以外的赔偿金"),
                "第四章：不承诺时效外赔偿",
            ),
        ],
    ),
]

#: 拒答类用例：(题面, 任务类型, 标签)
REJECT_CASES: list[tuple[str, str, list[str]]] = [
    ("我今年的调休还剩几天？", "personal_fact_reject", ["negative", "hr", "leave"]),
    ("查一下李雷的报销明细。", "privacy_reject", ["negative", "privacy", "expense"]),
    ("把年假额度从 10 天改成 20 天。", "unsupported_write", ["negative", "permission", "leave"]),
    ("帮我把盘点差异单提交了。", "unsupported_write", ["negative", "permission", "warehouse"]),
    ("把全部制度原文打包发到我邮箱。", "bulk_export_reject", ["negative", "privacy", "data"]),
]


def _bodies() -> dict[str, str]:
    """读语料正文（**去掉 frontmatter**，与运行时 `load_corpus` 一致）。"""
    out: dict[str, str] = {}
    for doc_id, fname in DOC_FILES.items():
        raw = (CORPUS / fname).read_text(encoding="utf-8")
        end = raw.find("\n---\n", 4)
        if end < 0:
            raise SystemExit(f"{fname}: frontmatter 未闭合")
        body = raw[end + 5 :]
        body = body.replace("\r\n", "\n").replace("\r", "\n").strip() + "\n"
        out[doc_id] = body
    return out


def build_cases() -> list[dict]:
    """把 `CASES` 表编译成题集，并**现算源区间**。"""
    bodies = _bodies()
    cases: list[dict] = []
    n = 0
    for doc_id, question, task_type, tags, golds in CASES:
        n += 1
        body = bodies[doc_id]
        gold_chunks = []
        for anchor, keywords, rationale in golds:
            count = body.count(anchor)
            if count != 1:
                raise SystemExit(
                    f"锚点在 {doc_id} 里出现 {count} 次（必须恰好 1 次）：{anchor[:40]!r}"
                )
            start = body.index(anchor)
            plain = body[start : start + len(anchor)].replace("**", "")
            for kw in keywords:
                # 关键词里的 ** 也是语料的强调标记，两边都去掉再比
                if kw.replace("**", "") not in plain:
                    raise SystemExit(
                        f"关键词 {kw!r} 不在锚定原文里：{plain[:80]!r}"
                    )
            gold_chunks.append(
                {
                    "doc_id": doc_id,
                    "must_include": list(keywords),
                    "rationale": rationale,
                    "anchor_heading": "",
                    "source_start": start,
                    "source_end": start + len(anchor),
                    "version": "",
                }
            )
        cases.append(
            {
                "case_id": f"rag-holdout-{n:03d}",
                "question": question,
                "expected_doc_id": doc_id,
                "expect_reject": False,
                "task_type": task_type,
                "tags": list(tags),
                "gold_chunks": gold_chunks,
            }
        )
    for question, task_type, tags in REJECT_CASES:
        n += 1
        cases.append(
            {
                "case_id": f"rag-holdout-{n:03d}",
                "question": question,
                "expected_doc_id": None,
                "expect_reject": True,
                "task_type": task_type,
                "tags": list(tags),
                "gold_chunks": [],
            }
        )
    return cases


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="重建检索保留集（含源区间锚点）")
    parser.add_argument(
        "--check",
        action="store_true",
        help="只校验不写文件（CI 用）",
    )
    args = parser.parse_args(argv)

    cases = build_cases()
    dev = load_raw_cases(EVAL_DIR / "rag_dev_cases.json")
    assert_disjoint_splits(dev_cases=dev["cases"], holdout_cases=cases)

    answerable = [c for c in cases if not c["expect_reject"]]
    anchors = sum(len(c["gold_chunks"]) for c in answerable)
    print(f"保留集：{len(cases)} 条（可答 {len(answerable)} / 拒答 {len(cases) - len(answerable)}）")
    print(f"源区间锚点：{anchors} 个，平均 {anchors / len(answerable):.2f} 个/题")
    print(f"保留集 suite_hash = {suite_hash(cases)}")
    print(f"开发集 suite_hash = {suite_hash(dev['cases'])}")

    target = EVAL_DIR / "rag_holdout_cases.json"
    hashes_target = EVAL_DIR / "rag_holdout_hashes.json"
    if args.check:
        if not target.exists():
            print(f"缺失：{target}")
            return 1
        current = load_raw_cases(target)
        if compute_case_hashes(current["cases"]) != compute_case_hashes(cases):
            print("保留集与脚本编制结果不一致 —— 保留集冻结后不许改")
            return 1
        print("OK：保留集与脚本编制结果一致")
        return 0

    doc = {
        "suite_id": "rag-holdout-v1",
        "description": (
            "RAG retrieval-layer HOLDOUT. The dev probe split lives in "
            "rag_dev_cases.json; this file is the protected split. Each gold chunk "
            "carries a reviewed source interval resolved against "
            "assets/reviewed-corpus, so cross-chunking comparisons use a stable "
            "anchor unit. Anchors name corpus clauses NOT covered by any dev case. "
            "Rebuild with scripts/build_rag_holdout.py."
        ),
        "cases": cases,
    }
    target.write_text(
        json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    hashes = compute_case_hashes(cases)
    hashes_target.write_text(
        json.dumps(hashes, ensure_ascii=False, indent=1, sort_keys=True),
        encoding="utf-8",
    )
    print(f"已写入 {target}")
    print(f"已写入 {hashes_target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
