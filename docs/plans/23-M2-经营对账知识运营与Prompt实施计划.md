# 23 M2 经营对账、知识运营与 Prompt 运营 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** M1 本地双 DM 闭环通过后，分别交付一项可核对的营销净收款专题、一份可发布/废止的 Markdown 业务文档、轻量 Prompt 候选对照；U11 只按目标岗位需求实施。
**Architecture:** 对账复用同一受控查询/权限/版本，知识资产复用现有切片/检索/体检/反馈，Prompt 运营复用 M0 模板登记与发布服务。三块分别验收，不建立第二个 Agent 运行时、通用工作流平台或生产写回。
**Tech Stack:** Python 3.12、SQLite、Qdrant（无服务时明确未运行）、React/TypeScript、pytest/Vitest/Playwright；Markdown 首版，真实模型需要预算。
**Spec:** [11 U09/U10/U11/U13、AC17/18/23—26](<./11-AI数据应用产品化改进总计划.md>)、[19 总包](<./19-全项目细化实施路线与验收总包.md>)、[16 对标](<./16-GitHub同类项目对标与产品能力优化建议.md>)。

## Global Constraints
- 经营专题与差额必须来自已发布 DM 与独立权威对照，参考源无权或不可比不输出完整差额。贡献是统计贡献，不说成因果/ROI。
- 知识文档先 Markdown，数据源/元数据/权限/版本/切块/索引候选→验证→发布→废止；索引失败保持活动快照，不清空全库。
- 指标公式权威在既有目录，知识文档只引用并解释；不把文档文本、问法反馈或 Prompt 业务配置当程序授权。
- Prompt 只管理真实三类模板，固定依赖同题对照、脱敏预览、评测门禁与回滚，失败不得替换当前。
- U11 与外部数据库均为条件独立项；不做实时链、自动生产补数或完整运维平台。

## Review Focus
1. 参考报表期间/口径不同仍给净差：O01 可比性与独立核对拒绝。
2. 文档发布新版本失败却半更新索引：O02 原子候选发布/回滚。
3. 文档同篇两条条款或旧事件版本答不全：O03 纯检索/打包/生成分段诊断。
4. Prompt 候选保存后误影响活动请求，文档恶意内容覆盖安全规则：O04 版本/注入回归。
5. 迟到退款补跑把历史数据覆写且重复计数：O05 隔离候选、幂等和归属期间测试（仅 U11 决定执行时）。

## 文件责任与分项发布
| 工作包 | 主要现有入口 | 新文件/测试建议 |
|---|---|---|
| O01 经营专题/对账 | analysis/compare.py、api/analysis.py、frontend/src/features/analysis/AnalysisPage.tsx、frontend/src/features/admin/DataScenariosPage.tsx | analysis/reconciliation.py、backend/tests/test_m2_reconciliation.py、frontend/tests/probe-reconcile.spec.ts |
| O02 文档生命周期 | knowledge/corpus.py、versions.py、chunking_config.py、api/knowledge.py | knowledge/publication.py、backend/tests/test_m2_document_release.py |
| O03 知识诊断台 | knowledge/answer.py、pipeline.py、improvement/retrieval_attribution.py、frontend/src/features/admin/DocumentsMetricsPage.tsx、frontend/src/features/knowledge/KnowledgePage.tsx | backend/tests/test_m2_knowledge_diagnostics.py、frontend/tests/probe-knowledge-diagnostics.spec.ts |
| O04 Prompt 运营 | agents/prompt_assets.py（14 创建）、core/releases.py、frontend/src/features/admin/AgentConfigPage.tsx | backend/tests/test_m2_prompt_release.py、frontend/src/features/admin/promptPreview.test.ts |
| O05 U11 可选运维 | data/transform.py、data/worker.py、core/data_products.py | backend/tests/test_m2_late_refund_rerun.py、reports/u11/acceptance.md |

### Task O01: 营销净收款专题与可比对账
**Interfaces:** reconcile(primary_run,reference,ctx)->{comparable,delta_cents,explained,unexplained,evidence}; reference 必须有来源/期间/范围/版本/单位/批次/权限；无对应明细单据不声称单据级对账。
- [ ] Step 1：backend/tests/test_m2_reconciliation.py 固定同口径差额零、历史跨期退款差额可追到规则、口径不同拒绝、无权参考源拒绝、不同水位限制严格对账、未知差额不编原因；合成营销窗口无可靠成本时不称 ROI。
- [ ] Step 2：python -m pytest -q tests/test_m2_reconciliation.py，记录当前没有独立 reference 对账时的红灯。
- [ ] Step 3：复用 20 的结构化运行结果/口径/DM 来源完成概览→可比性→渠道/地区统计贡献→差异核对→待核查假设；前端显示事实/推断/建议标记，不输出因果推断。
- [ ] Step 4：跑 tests/test_m2_reconciliation.py tests/test_compare_periods.py tests/test_cross_module_link.py；服务可用时 probe-reconcile.spec.ts 核实际金额、口径与限制。仅 O01 通过可宣称经营专题成果。

### Task O02: Markdown 文档候选/发布/废止
**Interfaces:** create_document_candidate(source,metadata,identity)->candidate_id；validate_candidate(candidate_id)->校验文档/授权/日期/切块/索引；publish_candidate(candidate_hash)->活动版本与索引成套切换；retire_version(doc_id,version_id)->不可进入新问答，历史仍按当前授权处理。
- [ ] Step 1：test_m2_document_release.py 用合成 Markdown 测导入权限、元数据不完整、生效区间冲突、候选未发布不可搜、切块失败/索引失败保旧快照、发布后新问答适用新版本、历史事件仍可读授权旧版、废止后新问题不召回。
- [ ] Step 2：python -m pytest -q tests/test_m2_document_release.py；记录导入/发布缺失红灯，旧九类语料 tests/test_corpus.py 保持绿。
- [ ] Step 3：复用版本/体检/反馈资产构建候选快照，原文/片段预览不修改活动库；发布和索引原子切换并记录正文 hash/审核人/生效范围；首批只提供一份端到端完整文档，其余知识包按独立审核逐批加。
- [ ] Step 4：运行 tests/test_m2_document_release.py tests/test_corpus.py tests/test_knowledge_health_gate.py tests/test_knowledge_ask_api.py；报告当前活动与候选 doc/index hash，失败发布不改变当前。

### Task O03: 纯检索诊断与生成试答分离
**Interfaces:** diagnose_retrieval(question,ctx,profile)->授权候选+排名/过滤+版本指纹；trial_answer(question,ctx,profile)->打包清单+引用/事实支持+未回答材料；两个流程共用已发布 profile，但纯检索不发模型请求。
- [ ] Step 1：test_m2_knowledge_diagnostics.py 测漏召回、召回但丢块、打包全但回答缺必需事实、过期/越权片段、表格条件和恶意文档；前端只显示真实 Markdown 标题/行段，不假称 PDF 页码。
- [ ] Step 2：python -m pytest -q tests/test_m2_knowledge_diagnostics.py tests/test_retrieval_attribution.py；现有 A17 功能先复核，缺诊断台接口才补红灯。
- [ ] Step 3：后台原文/切块联动、过滤条件和有效期一屏对照；分开“检索测试”（无模型费用）与“生成试答”（实际 provider、权限/预算门禁）；修订候选不直接改活动索引。
- [ ] Step 4：运行 tests/test_m2_knowledge_diagnostics.py tests/test_knowledge_answer_completeness.py tests/test_retrieval_switch.py；front npm test -- --run；仅服务/预算准备好才跑真实试答 E2E。

### Task O04: 轻量 Prompt/Context 候选对照和回滚
**Interfaces:** preview(candidate,authorized_context)->脱敏组装输出/变量错误；compare(current,candidate,frozen_cases,deps)->逐用例差异；publish/rollback(candidate_hash)->实际运行模板指纹。
- [ ] Step 1：test_m2_prompt_release.py 用缺失/错型/未知变量、无权文档、模板注入、候选保存不生效、同题对照固定其它依赖、金标隔离、失败发布不替换、回滚指纹准确等用例。
- [ ] Step 2：python -m pytest -q tests/test_m2_prompt_release.py tests/test_m0_prompt_contract.py，记录真实缺口；测试替身结果不冒称真实模型质量。
- [ ] Step 3：AgentConfigPage 显示活动/候选/版本 diff、脱敏预览、固定依赖对照、确定性 hard gate 与发布/回滚；沿用 ReleaseService，不构建通用 Prompt 工作流。
- [ ] Step 4：运行 tests/test_m2_prompt_release.py tests/test_release.py tests/test_eval_isolation.py；frontend npm test -- --run && npm run build；真实模型用例只有预算确认后分别记录费用/Token/延迟。

### Task O05: U11 轻量数据运维证据（条件可选）
**Interfaces:** rerun_affected_periods(events,window,caliber)->隔离候选批次；来源水位、到达时间、归属期间、输入/输出行数、质量、发布状态入台账。只作用合成数据，绝不执行外部生产补数。
- [ ] Step 1：先确认目标岗位需要数据工程专项且 M1 已稳；未确认本任务状态 NOT IN SCOPE，不作为 M2 阻断。
- [ ] Step 2：test_m2_late_refund_rerun.py 模拟迟到退款归属历史支付期、重复投递、失败重跑、质量阻断和后续补跑，断言旧活动批次不受失败影响且净额不重复。
- [ ] Step 3：运行测试红灯；只在 data/transform.py、data/worker.py 和已有批次结构加日期区间候选加工与发布证据，不造通用任务平台。
- [ ] Step 4：跑 tests/test_m2_late_refund_rerun.py tests/test_data_worker.py tests/test_warehouse_layers.py；写 reports/u11/acceptance.md，未做时不在简历声称增量数仓。

## 分项验收与交付
M2 中 O01、O02+O03、O04 分别过 AC17/18/23/24/25/26；新 RAG 验收建议冻结 20 问（10 事实/两条款、4 历史、3 无答案、3 权限），真实模型需先预算。M2 未通过不否定已验收的 M1 本地切片；失败/未运行需在作品集明示。
