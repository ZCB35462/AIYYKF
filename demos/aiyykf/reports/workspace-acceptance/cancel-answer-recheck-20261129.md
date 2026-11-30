# 取消年假同义问法真实回答复验

2026-11-29，结论PASS_THIS_ANSWER_RECHECK。核心问题和引用本次通过；另保留无关引用及表达冗余问题，不宣称制度问答全部收尾或候选已上线。

## 执行范围

按[51预登记](../../../../docs/plans/51-取消年假同义问法真实回答复验预登记.md)，只问一次：

> 已批的年休假尚未休，想取消，需要谁同意，天数会返还吗？

事项日期2026-11-25，独立demo账号状态/seed42业务数据/复制语料。使用实际/api/knowledge/ask、本机Ollama bge-m3的1024维embedding、独立Qdrant6335新集合，以及官方deepseek-flash对话模型，不是把离线摘录当真实生成。

本批没有改产品源码、原模型配置或语料；新登记和执行脚本先冻结，结束时全部输入hash及原账号/业务库hash核对一致。

## 付费前检查

登记检查PREREG: ok present=5/5，关键条件/预算/网关回归27 passed（7.29秒）。实际API零费用演练HTTP200、两条条件引用完整、paid_calls=0；使用真实本地embedding5请求、Qdrant17请求和本地模型元数据1请求，未调用DeepSeek。

首次准备脚本漏导入create_app，干运行在建应用前报NameError，无embedding或付费调用。修正后重新使用verified授权manifest和新目录，不覆盖初次诊断；这不是付费失败后重试。正式付费只执行一次。

新冻结文件：var/workspace-acceptance/cancel-answer-20261129-verified-authorization.json。成功干运行：cancel-answer-20261129-verified-dry/report.json。实际运行：cancel-answer-20261129-verified-real/report.json。

## 实际结果

真实回答的核心原文：

> 已批年假、尚未开始前取消：须**主管确认** [2]；额度**退回** [1]。

回答还说明开始后中途返岗按实际时长扣减，并明确知识助手不代提交。没有声称已取消、已审批或额度已实际到账，没有编额外材料/审批人。

| 检查 | 本次结果 |
|---|---|
| 实际响应 | HTTP200、mode=answered、execution_kind=real |
| 对话模型 | 官方deepseek-flash，1次实际chat/completions请求 |
| 本地检索 | bge-m3 digest7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab；52块/52点、1024维 |
| 入模型材料 | 保存的实际user材料同时含主管确认和额度退回 |
| 引用1 | POL-LEAVE-002@2.0，#6开始日前撤销额度退回 |
| 引用2 | POL-LEAVE-002@2.0，#3已审批撤销须主管确认 |
| 模板 | knowledge.grounding v1.0.0，hash e4be8c450933eefd9771c1f1799c0f2f6628e15fd9fd92c8d2fe5801beaabb64 |
| 费用状态 | 唯一请求已settled，reserved/unknown=0，没有截断或预算冻结 |

本题不是analysis提示v2.0.1评测，不把不同工作区模板版本混淆。生成正文与摘录fallback固定格式不同；预算网关成功返回、usage已结算、实际模型调用1次，人工核对为真实生成而非错误后回退摘录。

## 保存与原文核验

verify-cancel-answer-20261129.py重新打开本次runtime，禁止urllib请求和ModelGateway.respond。确认同线程2条消息、保存结果的正文与全部引用和原回答一致；使用版本ID及content_hash打开年假原文，两条规则和hash相符。检查全部冻结输入、原账号库和业务库hash一致。

verification.json与manual-review.json分别保存结构检查和人工结论，验证阶段模型请求0。原始report保持REVIEW_REQUIRED，不拿自动词面检查替代人工语义结论。没有实时浏览器刷新或剪贴板交互的新成绩。

## 费用

2026-11-29复核[DeepSeek官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，沿用原累计5元账本，继续保守按输入未缓存2元/百万、输出8元/百万，不使用周末或缓存优惠增加额度。

| 项目 | 本次 | 累计 |
|---|---|---|
| settled付费请求 | 1 | 81 |
| 计量上界 | 0.006842元 | 0.631400元 |
| reserved/unknown | 0/0 | 0/0 |
| 账单状态 | NOT_RECONCILED | NOT_RECONCILED |

计量上界不是供应商实扣账单。实际本地embedding5次、Qdrant17次、模型元数据1次均不走付费外部接口。最多2次网关调用限制未触及，没有付费重试或后续扩题。

## 未解决事项

回答仍返回5条引用，其中年假2条直接支持核心问题，公司办理责任1条支持“不代提交”，另有销售取消/数据取数审批资料不必要。附带“仅见某版本/无法比较”等模板化说明也可进一步精简。本批如实保留，不为去掉噪声继续付费抽样。

50批材料已通过12个开发样本，当前真实回答只新增这1题。已知同义问题用于修复和复验，非独立盲测；不能推断企业全部资料、边界问题和最终答案都通过。原配置未切换，候选未上线。下一步宜处理无关引用收敛，再制定正式运行配置的候选启用/回退验证。

独立测试Qdrant容器完成后停止，原6333及Ollama保持。原retail业务库SHA256仍625252b5443913fe2a8c4854a4d69862a070a61894ec637a854a2936528c18eb，未部署。
