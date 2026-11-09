# M2 验收摘要（reports/m2/acceptance.md）

- 生成时间（UTC）：2026-11-09T15:21:53.687Z（Asia/Shanghai 2026-11-09 23:2x）
- 计划依据：docs/plans/23-M2-经营对账知识运营与Prompt实施计划.md（主仓只读参考）Task O01–O05；[19 总包] 分项验收（O01/O02+O03/O04 → AC17/18/23/24/25/26）
- 执行人：docs-d0（task-31）；worktree `.agents/worktrees/governed-dm-implementation`（分支 governed-dm-implementation）
- **整体结论：O01–O04 全部通过（逐条实测命令/退出码/通过数见 §3）**；O05（U11 批次补跑/血缘）为条件项，**NOT RUN**（原因见 §5）。全量回归唯一红项仍是 2 条已知环境性失败（tests/test_data_worker.py，master 同样失败）。按事实源「有红即 fail」策略，docs/FACTS.json 的 overall 维持 `fail`，唯一原因即该 2 条。
- 范围声明：本轮未调用付费模型、未读 .env、未 git 提交；不得对外宣称真实数据库接入、生产规模、真模型成绩或因果/ROI 结论。

## 1. 环境与指纹

| 项 | 值 | 采集方式 |
|---|---|---|
| git_commit | `910be06`（M2 四包提交：798e60b O02 / 25bf560 O01 / d0d0ab9 O04 / 910be06 O03） | `git rev-parse HEAD`，退出码 0 |
| uncommitted_fingerprint | `195b4d9ba567`（dirty files=6，采集于证据跑完时刻；不含随后本任务文档写入） | SHA256(`git diff | Out-String`) 前 12 位 + `git status --porcelain` 计数 |
| requirements.lock sha256 | `e4657efee6c810874164bf62cef82e3b319c52376c24b78e76b02b20ea9b62a6` | verify-delivery.ps1 实测 |
| catalog_sha / corpus_sha / suite shas / retrieval_profile | 沿用 docs/FACTS.json M0 记录（0f1adf718a3e / 27a5b4cf5062 / 24542b23436c、1455e5e2921f / mode=E0#…#topn=0） | 对应输入产物未变更；未重算不冒充新值 |
| model | 未调用付费模型（真实试答/评测需预算，本轮 NOT RUN） | 全程 test-double |
| dataset | 确定性夹具 toy-lifecycle-v1 / retail-demo-v1（seed 42 可复现） | 数据 hash `be4b77db…` 复跑一致（reports/d0/acceptance.md §2） |
| 运行环境 | Python 3.12.10 / pytest 9.1.1 / node v24.21.0 / npm 11.19.0 | 实测 |

## 2. 实际运行命令（全部实跑）

执行目录：`demos/aiyykf/backend`（pytest）、`demos/aiyykf/frontend`（npm）、`demos/aiyykf`（脚本）。

- O01：`python -m pytest -q tests/test_m2_reconciliation.py` → 退出码 0；计划 23 Step 4 门禁 `… test_m2_reconciliation.py tests/test_compare_periods.py tests/test_cross_module_link.py` → 退出码 0
- O02：`python -m pytest -q tests/test_m2_document_release.py` → 退出码 0；Step 2（+test_corpus.py）→ 退出码 0；Step 4 门禁（+test_corpus.py test_knowledge_health_gate.py test_knowledge_ask_api.py）→ 退出码 0
- O03：`python -m pytest -q tests/test_m2_knowledge_diagnostics.py` → 退出码 0；Step 2（+test_retrieval_attribution.py）→ 退出码 0；Step 4 门禁（+test_knowledge_answer_completeness.py test_retrieval_switch.py）→ 退出码 0
- O04：`python -m pytest -q tests/test_m2_prompt_release.py` → 退出码 0；Step 2（+test_m0_prompt_contract.py）→ 退出码 0；Step 4 门禁（+test_release.py test_eval_isolation.py）→ 退出码 0
- 全量：`python -m pytest -q` → **退出码 1**（1893 collected / 1891 passed / 2 failed，581.31s；2 failed=已知环境性）
- 前端：`npm test -- --run` → 退出码 0（**166 passed / 20 文件**）；`npm run build`（TEMP 重定向）→ 退出码 0（built in 9.65s）
- `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/verify-delivery.ps1` → 退出码 0（**OK 13 / PENDING 4 / MISSING 0**）

## 3. 逐条证据（O01–O04；AC 映射按 19 总包分项验收）

指纹列同 §1 页首。**计数口径说明**：实现轮汇报的 O01 40 / O02 51 / O03 30 / O04 29 未留命令组合、无法用计划 23 的门禁命令逐一复现；下表全部为本轮实测值（每条命令都可复跑），两套口径并列如实呈现，不择优。

| 项 | 状态 | 命令（实测） | 退出码 | 通过数 | 关键断言 | AC |
|---|---|---|---|---|---|---|
| O01 经营专题/可比对账 | pass | `python -m pytest -q tests/test_m2_reconciliation.py`（单文件） | 0 | 12 passed | 同口径差额为零；历史跨期退款差额可追到规则；口径/期间不同拒绝给净差；无权参考源拒绝；不同水位限制严格对账；未知差额不编原因；无成本不称 ROI；独立期望=原始现金事件独立求和（100−10−20=70 口径） | AC17 |
| O01 门禁（计划 23 Step 4） | pass | `+ tests/test_compare_periods.py tests/test_cross_module_link.py` | 0 | **31 passed**（实现轮口径 40） | 跨期比较不出裸差值；跨模块链接引用一致 | AC17 |
| O02 文档生命周期 | pass | `python -m pytest -q tests/test_m2_document_release.py`（单文件） | 0 | 9 passed | 候选发布前不生效；发布=活动快照+索引成套原子切换；切块/索引失败保持旧快照不清全库；废止后新问答不引用、历史按当前授权；版本/指纹可查；并发发布修订号冲突 | AC18 |
| O02 门禁（计划 23 Step 4） | pass | `+ tests/test_corpus.py tests/test_knowledge_health_gate.py tests/test_knowledge_ask_api.py` | 0 | **39 passed**（Step 2 两文件 14 passed；实现轮口径 51） | 旧九类语料保持绿；知识健康门禁与问答 API 回归 | AC18/AC24 |
| O03 知识诊断台 | pass | `python -m pytest -q tests/test_m2_knowledge_diagnostics.py`（单文件） | 0 | 7 passed | 四场景瓶颈分段归因：同篇两条款→打包段、旧事件版本→检索段、召回丢块→打包段、打包全但答案缺必需事实→生成段；纯检索不发模型请求 | AC23 |
| O03 门禁（计划 23 Step 4） | pass | `+ tests/test_knowledge_answer_completeness.py tests/test_retrieval_switch.py` | 0 | **28 passed**（Step 2 +test_retrieval_attribution.py 25 passed；实现轮口径 30） | 检索→打包→答案三级归因不混算；检索开关回归 | AC23/AC24 |
| O04 Prompt 运营 | pass | `python -m pytest -q tests/test_m2_prompt_release.py`（单文件） | 0 | 7 passed | 候选保存≠生效；评测未过拒绝发布；失败发布保留现行；同题对照固定冻结用例与依赖；金标绝不进组装；文档恶意内容只进材料槽位（注入回归）；回滚后模板指纹恢复 | AC25/AC26 |
| O04 门禁（计划 23 Step 4） | pass | `+ tests/test_release.py tests/test_eval_isolation.py` | 0 | **31 passed**（Step 2 +test_m0_prompt_contract.py 19 passed；实现轮口径 29） | ReleaseService 发布/回滚回归；评测隔离（金标/测试资产隔离） | AC25/AC26 |
| O05 U11 批次补跑/血缘 | **not_run** | —（tests/test_m2_late_refund_rerun.py 不存在，与未实施一致） | - | - | 条件项按计划不实施（见 §5） | — |

## 4. 全量回归与交付自检

| 项 | 状态 | 命令 | 退出码 | 计数 | 备注 |
|---|---|---|---|---|---|
| REG-ALL 后端全量 | fail（唯一红项=环境性） | `python -m pytest -q` | 1 | **1893 collected / 1891 passed / 2 failed**（581.31s） | 2 failed=`tests/test_data_worker.py::test_cli_entry_point_exists_and_runs`、`::test_cli_reports_a_missing_job_without_a_traceback`：子进程 `python -m aiyykf.data.worker` 报 `ModuleNotFoundError: No module named 'aiyykf'`（子进程不带 backend/src/PYTHONPATH；master 同样失败，非产品回归）；如实计 2 failed |
| FE-TEST 前端 vitest | pass | `npm test -- --run` | 0 | **166 passed / 20 文件**（含 M2 新增 promptPreview.test.ts 5 条） | — |
| FE-BUILD 前端构建 | pass | `npm run build`（TEMP 重定向） | 0 | built in 9.65s | 默认 TEMP 权限问题属宿主环境（同前两轮结论） |
| VERIFY-DELIVERY | pass | `scripts/verify-delivery.ps1` | 0 | **OK 13 / PENDING 4 / MISSING 0** | PENDING 为本人实操项＋API 未起；基线数字已改为读 docs/FACTS.json |

## 5. 未运行项（NOT RUN，照实单列）

| 项 | 状态 | 原因 |
|---|---|---|
| O05（U11 迟到退款批次补跑/血缘） | **NOT RUN** | 条件项：计划 23 Task O05 Step 1 要求先确认目标岗位需要数据工程专项且 M1 已稳；该确认未发生 → NOT IN SCOPE，不作为 M2 阻断（不造通用任务平台、不声称增量数仓） |
| 真模型端到端（含 O03 生成试答真实 provider） | **NOT RUN** | 无预算/凭据，不调付费模型；测试替身结果不冒称真实模型质量 |
| Playwright（probe-reconcile / full-pass F14 等） | **NOT RUN** | 无运行中后端/前端服务 |
| 人工签核（manual-ui / learning / mock-interview） | **NOT RUN（PENDING）** | 本人实操项，脚本与 AI 不代签 |
| 外部数据库接入（U05） | **NOT RUN** | 条件未满足，独立轨（计划 19 第 22 行） |

## 6. 结论：能宣称什么 / 不能宣称什么

**能宣称**（对应 §3/§4 实测）：

1. **M2 分项全绿**：O01 可比对账（不可比不给净差、差额可追到规则）、O02 文档生命周期（原子发布/失败保旧快照/废止不进新问答）、O03 知识三段诊断（瓶颈归到第一段）、O04 Prompt 运营（保存≠生效/金标隔离/注入回归/回滚指纹）——分项通过分别宣称。
2. **当期数字**：后端 1893 collected / 1891 passed / 2 failed（环境性）；前端 166/166；verify-delivery OK 13/PENDING 4/MISSING 0。README 与 interview-pack 数字取自 docs/FACTS.json（单一事实源）。
3. M2 未通过不否定已验收的 M1 本地切片（reports/m1/acceptance.md）。

**不能宣称**：

1. O05/U11 批次补跑与血缘 —— NOT RUN（条件未确认），简历不得声称增量数仓能力。
2. 真模型质量/试答效果 —— 本轮无真模型证据；同题对照是确定性对照，不冒称模型质量结论。
3. 因果/ROI/生产写回 —— 统计贡献不是因果；合成营销窗口无可靠成本不称 ROI。
4. 真实数据库、生产规模、全平台发布 —— 证据止于 SQLite 演示档。
5. 全量回归整体标记仍为 fail（唯一原因=2 条已知环境性失败），不得对外说「全绿」。

## 附录：Playwright E2E 已执行（2026-11-10）

上文标注 Playwright NOT RUN 的条目已被本轮执行取代：

- 全量 25 spec / 65 用例 → **63 passed / 0 failed / 2 skipped / 0 did-not-run**（8.9m，exit 0）
- 证据：[../e2e/e2e-full-20261110.md](../e2e/e2e-full-20261110.md)；分诊与修复记录：[../e2e/timeout-triage.md](../e2e/timeout-triage.md)、[../e2e/f8-triage.md](../e2e/f8-triage.md)、[../e2e/decisions-3-4.md](../e2e/decisions-3-4.md)
- 本轮 E2E 发现并修复 3 个产品 bug（/analysis 首屏 null 崩溃、eval 题集未入镜像、单 ask 双 result_id）与 1 个后台渲染语义问题（指标 id 多处渲染导致 Playwright 严格模式冲突）
- 真模型评测（40/40、20/20、35/36 等）仍是带日期的历史存档，未重跑；人工签核仍 PENDING
