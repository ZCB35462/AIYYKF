# 正式快照 AI 效果验收准备

日期：2026-12-05。结论：当前正式快照的题库、独立 oracle、隔离运行方式和三题试点边界已准备完成；没有发起新的付费模型调用，真实 AI 质量仍为 `NOT_RUN`。

后续更新：用户随后确认 5 元预算，三题真实试点已执行。A01/K01/N01 核心金标通过，实际 4 次模型请求、计量上界 0.023270 元；原始 runner 仍保留 `REVIEW_REQUIRED`，完整 29 题仍 `NOT_RUN`。详见[三题真实试点报告](./production-pilot-20261205.md)。本文以下“准备阶段、未执行”描述保留为执行前的历史记录。

完整方案见[75-AI效果验收准备与三题试点方案](../../../../docs/plans/75-AI效果验收准备与三题试点方案.md)。

## 产物

| 类型 | 路径 | 状态 |
|---|---|---|
| 29题正式快照验收集 | `../../eval/workspace_acceptance_v2_production.json` | 预登记，不是未见保留集 |
| 零网络 oracle | `../../scripts/prepare_production_acceptance.py` | 通过 |
| 快照 dry/real 试点 runner | `../../scripts/run_production_pilot.py` | dry 通过；real 未执行 |
| oracle 证据 | 本地 `var/production-acceptance-20261205/oracle-audit.json` | 忽略目录，可另行归档 |
| dry 证据 | 本地 `var/production-acceptance-20261205/pilot-dry/report.json` | 忽略目录，可另行归档 |

## 冻结输入

- 业务库：`human-journey-demo`，SHA256 `e512c24378d107922536dcc52bf17a714651668e097f047b97e8bdcda09d191b`，233 条现金事件，覆盖 `2026-01-01T13:13:53` 至 `2026-02-27T20:41:35`，水位 unknown。
- 状态库：SHA256 `ca13fa8bb165266e5a3cec847f00b4011a80d5a3036c88cc3db5542454dfffb2`。
- 语料：`enterprise-demo` 100 篇，组合 SHA256 `7f2c927356b6e226322bcb1f16ca7512adcd65523903dc7122b458ec51f74043`。
- 语义发布：`sem-72a366a2fae6`，指纹 `d8dfdf3b9cd6c99350710748b0e3a17a995e687e6794674500b07b1380254593`，开放 M01/M02/M03/M04/M06。
- 检索：`aiyykf_pub_5e73b390ec7a_ba4f239c4e79`，982 点，BGE-M3 1024 维。
- 模型：`deepseek-flash`，官方 `https://api.deepseek.com`。
- 提示词：`chatbi.intent_planning` 2.0.1、`knowledge.grounding` 1.0.0。
- 价格：2026-12-05 官方页核对的保守高峰价，输入 2 元/百万、输出 8 元/百万。

## Oracle 结果

29 题中 12 个金额题用原始 `cash_events` SQL 对拍，7 个制度题核对 `doc_id@version`、文件名、正文锚点和内容哈希，2 个续问题核对依赖与线程结构，8 个拒答/边界题核对独立前提。三个故意错误金标——金额多加 1 分、追加不存在条款、篡改语义指纹——都被拒绝。

本次 oracle：`ok=true`，模型调用 0、embedding 调用 0、支出 0。

## 零费用 dry run

正式状态和业务库复制到新的运行时目录，使用独立 Qdrant 副本 `127.0.0.1:3733`，通过真实 FastAPI 业务链运行；对话模型使用明确标注的 test-double。

| 题 | HTTP | 证据 | 状态 |
|---|---:|---|---|
| A01：2026年1月支付成功金额 | 200 | `M01=11,500,000` 分，期间 `[2026-01-01, 2026-02-01)` | 结构化事实通过 |
| K01：单笔3500元费用报销由谁审批 | 200 | `ZSK-FIN-013@v1.4` 引用含两条审批原文锚点 | 检索/引用接线通过，正文质量 `NOT_RUN` |
| N01：我这个月报销了多少钱 | 200 | `PERSONAL_AMOUNT_UNAVAILABLE`，模型请求 0 | 服务端拒答通过 |

dry 报告：外部模型请求 0、网络付费调用 0、账本 attempts 0、支出 0、unknown 0。K01 的 dry 回答由引用回退模板拼成，带有多份无关制度引用；这只说明检索和引用链可用，不能作为真实模型正文质量通过。

## 尚未执行

三题真实试点尚未执行，完整 29 题也未执行。拟付费试点为 A01、K01、N01：`deepseek-flash` 官方端点，`temperature=0`，输出上限 4096，A01/K01 各最多 12 次请求，N01 预期 0 次；预算上限 5 元，按高峰价保守预留，不自动重试、不扩题。等待用户明确确认这 5 元试点预算后才执行。

准备验证：新增 5 项 runner/oracle 单测通过；JSON 解析通过；dry 运行 exit 0、`real_quality_status=NOT_RUN`、`pipeline_status=NOT_RUN`。
