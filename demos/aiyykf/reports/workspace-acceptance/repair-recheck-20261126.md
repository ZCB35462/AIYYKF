# K03与M02真实复验

日期2026-11-26（北京时间）。用户在离线修复后回复“继续”，仅授权复验K03/M02，沿用原5元共享账本。未重跑其他22题，没有自动重试或扩大额度。

结论：两题在本次真实运行中通过。K03明确保留“主管确认”和“额度退回”；M02同线程续问恢复后，正文、主结果、查询定义、保存和CSV导出一致。旧失败报告原样保留。不是同一冻结修订全24题通过，也不是所有复合查询已被证明正确。

## 真实结果

| 项目 | 请求数 | 耗时 | 本次高档计量/元 | 观察 |
|---|---:|---:|---:|---|
| K03 | 1 | 2.423秒 | 0.005596 | 明确“已批准年假开始日前撤销额度退回”，且“已审批后撤销须主管确认”；实际引用均为POL-LEAVE-002@2.0 |
| M02两轮 | 6 | 12.607秒 | 0.055766 | 第一轮2月M03=8000000分；服务端messages恢复后第二轮1月M03=10000000分；同thread，answer_result_id/facts/work_package一致 |
| 本次合计 | 7 | 15.030秒 | 0.061362 | HTTP均200、真实网关、无未知费用/网络重试 |

累计此前0.472318元 + 本次0.061362元 = **0.533680元**高档计量，65次已结算请求，reserved0、unknown0，仍低于累计5元。供应商账单NOT_RECONCILED，该数字不是账户实际扣费。

执行前核对[DeepSeek官方人民币价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，deepseek-flash官方端点不变，保守按输入2元/百万与输出8元/百万计量。实际时段/缓存优惠未用于预算预留。配置库只读加载凭据到进程，不记录或输出密钥。

## 结果证据核对

K03正文与原文“主管确认”一致，且同轮引用snippet含该条件，不是模板无依据追加。额度退回条件也有对应引用，未声称已经代操作或已把余额退回。

M02第二轮正文答1月净收款100000元，facts.M03=10000000分，query_spec.metric_ids=[M03]、期间[2026-01-01,2026-02-01)，主result_id为res-a89b43b15d9944ff。第一轮与第二轮thread均为f7e2b96efb10c6ea。

随后关闭付费路径，用同一独立runtime重新创建应用，禁止model dependency/urllib联网，重新登录隔离demo并读取messages和已存result；两接口200，保存结果仍含M03。只在隔离账号加export_analysis后导出同一result，CSV含“期间净收款”和100000金额；检查不产生模型调用，未给原demo账号扩权。

原始runner report仍为REVIEW_REQUIRED，独立verification.json记录本助手对规范原文、结果身份、恢复和导出的断言；不将自动运行退出码当成用户签字或第三方验收。

## 覆盖边界

- 本次M02模型直接在两轮分别查询M03，没有复现之前M01/M03→2月对比→最后M02的多查询顺序。该顺序由test_answer_anchor_repair.py离线脚本回归覆盖；不能说真实模型此轮证明了那条复杂轨迹。
- “刷新”在本次runner中通过服务端messages读取恢复，不是浏览器reload；随后重新应用实例读取与导出是API验证。前端真实刷新与多查询复杂组合仍需另外受控验收，未为此追加费用。
- 当前anchor选择对无法解析的问法仍有旧fallback；仅本次明确意图/期间匹配通过，不能泛化任意模糊指代。
- 原始回答仍有六段式/图表措辞，无关版本说明与制度证据相关性也未在本轮专门修复。实际模型质量是开发样例验证，不替代独立保留集和真实企业访谈。
- 本次独立runtime、HashEmbedding、无付费judge、无Qdrant改写。原活动库/账号/密钥未修改，无部署。

## 文件

真实report、逐请求usage、源指纹和runtime分别位于var/workspace-acceptance/repair-20261126-K03/、repair-20261126-M02/。后者verification.json和export-verified.csv是零费用核对证据。授权记录repair-20261126-authorization.json，控制脚本run-repair-recheck-20261126.py按单题显式执行，共享原pilot-real-20261125-1637/spend.sqlite。

旧pilot/accuracy报告费用均为当时快照，累计以共享账本及本次spend_before差额核对；没有覆写旧失败的原始report。原活动business.sqlite SHA256仍625252b5443913fe2a8c4854a4d69862a070a61894ec637a854a2936528c18eb。
