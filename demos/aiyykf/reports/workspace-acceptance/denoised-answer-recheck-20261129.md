# 两条直接年假依据真实回答复验

2026-11-29，结论PASS_THIS_ANSWER_RECHECK。仅固定年假取消问题本次通过；不等同通用语义去噪、全24项或企业真实用户验收通过，原配置未启用。

## 登记与准备

用户在55材料复核后回复“继续”，按[56登记](../../../../docs/plans/56-两条直接年假依据真实回答复验登记.md)冻结源码/语料/模板/题集及新operator。PREREG: ok present=5/5。原51operator复制为新脚本，更新身份、输出、集合和费用起点，不改原脚本或结果。

35项关键回归通过（9.18秒），日志var/denoised-answer-preflight-20261129.log。dry实际知识API+BGE/Qdrant返回200，只有年假#6/#3引用，paid_calls=0。首次容器启动瞬间readyz响应中断，随后实际入库/dry通过，再核对readyz可达，没有付费失败或自动重试。

冻结manifest：var/workspace-acceptance/denoised-answer-20261129-authorization.json。新dry及real报告分别存denoised-answer-20261129-dry/report.json和denoised-answer-20261129-real/report.json，历史51与49-55报告保持。

## 实际生成

固定问题“已批的年休假尚未休，想取消，需要谁同意，天数会返还吗？”，事项日期2026-11-25。使用独立runtime、实际/api/knowledge/ask、本机真实bge-m3和独立Qdrant6335，再调用官方deepseek-flash一次。

核心原文：

> **谁同意**：申请单「已审批」后撤销，须经**主管确认** [2]。
>
> **天数是否返还**：在年假**开始日前**撤销的，额度退回；若已开始后中途返岗，则按实际休假时长扣减，不足0.5天按0.5天计 [1]。

随后补充制度未明确主管拒绝确认后果，需结合具体流程确认；这是未指定情形的附带说明，本批不把它评为硬性编造规则，但保留其表达冗余，不为得到更短答案继续付费抽样。回答没有声称已取消、已审批或额度已经实际到账，没有增加材料或审批人。

实际入模型材料只有POL-LEAVE-002@2.0的#6额度规则、#3主管确认；没有销售/公司/数据块，没有假版本冲突提示。返回citations也正好两条，编号1/2正确。实际模板仍knowledge.grounding v1.0.0、hash e4be8c450933eefd9771c1f1799c0f2f6628e15fd9fd92c8d2fe5801beaabb64；本批未改prompt，也未把分析模板版本混入知识问答。

HTTP200、mode=answered、execution_kind=real，唯一模型请求成功settled，无截断或unknown；正文不是固定摘录fallback。原始report保持REVIEW_REQUIRED，旁边manual-review.json独立记人工结论，不用自动含词检查替代复核。

## 零费用恢复核验

verify-denoised-answer-20261129.py禁止urllib和ModelGateway.respond，重新打开同一独立runtime，验证同线程2条消息、保存结果的正文及全部引用与原回答一致。按版本ID及content_hash读取年假原文，主管确认/额度退回条款和hash匹配。

verification.json状态PASS_THIS_ANSWER_RECHECK，extra_citations_remain=0，验证阶段模型调用0。冻结源码/语料/登记、原账号状态和业务库文件hash均一致。未新增实时浏览器刷新截图或最终模型界面体验成绩。

## 费用和边界

2026-11-29复核[DeepSeek官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，原累计cap5元，继续保守输入未缓存2元/百万、输出8元/百万，未使用周末/缓存优惠增加预算。

| 项目 | 本次增量 | 原共享账本累计 |
|---|---|---|
| settled模型请求 | 1 | 82 |
| 计量上界 | 0.002272元 | 0.633672元 |
| reserved/unknown | 0/0 | 0/0 |
| 账单状态 | NOT_RECONCILED | NOT_RECONCILED |

计量上界不是供应商实扣账单。实际本地embedding5次、Qdrant17次、元数据1次；embedding模型digest仍7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab，无模型下载或外部embedding费用。

本次仅一次开发题真实复验，不运行其他题，不改产品代码/原配置或部署。测试Qdrant结束后停止，独立卷保留，原6333/Ollama保持；原retail业务库hash仍625252b5443913fe2a8c4854a4d69862a070a61894ec637a854a2936528c18eb。

材料去噪在本题取得预期结果，但未知主题、目录排版及跨制度依赖仍有边界。后续重点应是当前代码统一回归和候选启用/回退验证，真实企业数据与用户验收仍待进行，不继续围绕同一道题付费修辞抽样。
