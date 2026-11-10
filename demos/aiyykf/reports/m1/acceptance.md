# M1 首次交付验收摘要（reports/m1/acceptance.md）

- 生成时间（UTC）：2026-11-09T14:22:47.159Z（Asia/Shanghai 2026-11-09 22:2x）
- 计划依据：docs/plans/21-M1-后台发布与业务体验实施计划.md Task V04（AC03—10/19—22 当期证据）
- 执行人：docs-d0（task-26）；worktree `.agents/worktrees/governed-dm-implementation`（分支 governed-dm-implementation）
- **整体结论：M1 验收项 AC03—10/19—22 全部通过（确定性部分）**；全量回归唯一红项为 2 条已知环境性失败（tests/test_data_worker.py，master 同样失败，非产品回归）。按事实源策略（有红即 fail、硬失败不被平均分掩盖），docs/FACTS.json 的 overall 维持 `fail`，唯一原因即该 2 条环境性失败。
- 范围声明：可对外称「**SQLite 演示档双 DM 闭环**」；不得延伸为真实数据库接入、生产规模、真模型成绩或全平台发布（见文末结论）。本轮未调用任何付费模型、未读 .env、未 git 提交。

## 1. 环境与指纹

| 项 | 值 | 采集方式 |
|---|---|---|
| git_commit | `e04ddda`（e04ddda8e31b128f62eb32c6ee37b802ffd400ab） | `git rev-parse HEAD`，退出码 0 |
| uncommitted_fingerprint | `195b4d9ba567`（dirty files=6，采集于证据跑完时刻；不含随后本任务的文档写入） | SHA256(`git diff | Out-String`) 前 12 位 + `git status --porcelain` 计数 |
| requirements.lock sha256 | `e4657efee6c810874164bf62cef82e3b319c52376c24b78e76b02b20ea9b62a6` | verify-delivery.ps1 实测 |
| catalog_sha / corpus_sha / suite_dev_sha / suite_holdout_sha / retrieval_profile | 沿用 docs/FACTS.json M0 记录（0f1adf718a3e / 27a5b4cf5062 / 24542b23436c / 1455e5e2921f / mode=E0#…#topn=0） | 对应输入产物本轮未变更；未重算不冒充新值 |
| model | 未调用付费模型（真模型成绩均为历史存档，带日期单列） | 本轮全程 test-double/stub |
| dataset | 确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成，seed 42 可复现） | D0 期数据 hash `be4b77db…` 复跑一致（reports/d0/acceptance.md §2） |
| Python / Node | Python 3.12.10 / node v24.21.0 / npm 11.19.0 / pytest 9.1.1 | 实测 |

## 2. 实际运行命令（全部实跑，含退出码）

执行目录：`demos/aiyykf/backend`（pytest）、`demos/aiyykf/frontend`（npm）、`demos/aiyykf`（脚本）。

- `python -m pytest -q tests/test_d0_dm_oracle.py tests/test_m1_cross_dm_plan.py tests/test_m0_metric_units.py`（AC03–06）→ 退出码 0
- `python -m pytest -q tests/test_comparison.py tests/test_compare_periods.py`（AC07）→ 退出码 0
- `python -m pytest -q tests/test_m0_knowledge_scope.py tests/test_retrieval_scope.py tests/test_d0_dm_query_boundary.py`（AC08）→ 退出码 0
- `python -m pytest -q tests/test_m0_history_access.py tests/test_threads_api.py tests/test_m1_ask_workpack.py`（AC09）→ 退出码 0
- `python -m pytest -q tests/test_m0_retrieval_profile.py tests/test_m1_model_release_api.py tests/test_m1_semantic_release.py tests/test_release.py`（AC10）→ 退出码 0
- `python -m pytest -q tests/test_m1_ask_workpack.py`（AC19）→ 退出码 0
- `python -m pytest -q tests/test_m1_asset_discovery.py tests/test_m1_semantic_registry.py`（AC21/22）→ 退出码 0
- `python -m pytest -q`（后端全量）→ **退出码 1**（1858 collected / 1856 passed / 2 failed，549.95s；2 failed=已知环境性）
- `npm test -- --run`（前端 vitest）→ 退出码 0（**161 passed / 19 文件**，1.46s）
- `npm run build`（TEMP 重定向至 node_modules/.tmp-esbuild）→ 退出码 0（632+ 模块 → dist 3 文件，built in 5.67s）
- `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/verify-delivery.ps1` → 退出码 0（**OK 13 / PENDING 4 / MISSING 0**）
- `npx playwright test …` → **未执行（NOT RUN，无运行中服务）**

## 3. 逐项证据（AC03—10/19—22）

指纹列同 §1 页首（本轮同一环境采集）。

| 项 | 状态 | 证据 | 命令 | 退出码 | 通过数 | 关键面 | 备注 |
|---|---|---|---|---|---|---|---|
| AC03 用户不知道视图，支付＋退款求净收款（100−10−20＝70） | pass | unit-test | `python -m pytest -q tests/test_d0_dm_oracle.py tests/test_m1_cross_dm_plan.py tests/test_m0_metric_units.py` | 0 | 31 passed（AC03–06 合并执行） | amount,version | `test_two_refunds_do_not_amplify_one_payment`：M01=10000/M02=3000/**M03=7000**；cross_dm_plan 100 元支付−10/20 元退款=70 元分别聚合再相减；用户全程不选视图 |
| AC04 一笔支付多笔退款／公共维度不唯一 | pass | unit-test | 同 AC03 命令 | 0 | 同上 31 条内 | amount | 防放大：M01/M02 拆两条单指标查询（test_compiler）＋两笔退款 oracle；编码映射冲突拒绝组合见 test_m1_semantic_registry（AC21/22 命令 25 条内） |
| AC05 仅退款侧有渠道／一侧查询失败 | pass | unit-test | 同 AC03 命令 | 0 | 同上 31 条内 | amount | 缺失≠0：支付侧清空→`insufficient_evidence`、M01/M03 留 None；分组不丢行不补零 |
| AC06 去重数跨组相加／比率平均／余额累加 | pass | unit-test | 同 AC03 命令 | 0 | 同上 31 条内 | amount | cross_dm_plan：去重跨组/比率/库存**正确值或明确拒绝**，不猜测；金额/人数并列由 test_m0_metric_units 固定 |
| AC07 跨版本比较默认不给差值、重算不覆盖历史 | pass | unit-test | `python -m pytest -q tests/test_comparison.py tests/test_compare_periods.py` | 0 | 20 passed | version | 与 M0 同命令复测（同日口径） |
| AC08 空 scope／越权／ChatBI SQL 只读授权 DM | pass | unit-test | `python -m pytest -q tests/test_m0_knowledge_scope.py tests/test_retrieval_scope.py tests/test_d0_dm_query_boundary.py` | 0 | 42 passed | permission | 含 SQLGlot AST 白名单 18 条：编译产物表名 ⊆ 已发布 dm_* 视图，caller 不可放宽，缺 DM 显式 DM_UNAVAILABLE |
| AC09 切主题/改条件/晚到响应/缓存旧会话撤权 | pass | unit-test | `python -m pytest -q tests/test_m0_history_access.py tests/test_threads_api.py tests/test_m1_ask_workpack.py` | 0 | 34 passed | permission | KPI/图/表/执行摘要共享 run_id、按 run_id 取消晚到请求、历史恢复再鉴权（test_m1_semantic_release 旧 run 不在新授权下恢复） |
| AC10 配置→发布→下一请求→重启/回滚 | pass | unit-test | `python -m pytest -q tests/test_m0_retrieval_profile.py tests/test_m1_model_release_api.py tests/test_m1_semantic_release.py tests/test_release.py` | 0 | 36 passed | state-machine | 保存≠生效、并发编辑 409、未验证拒发布、失败不替换现行版、发布后新会话 hash 变化、回滚重检依赖、RRF 单权威 |
| AC19 查值/趋势/比较/定义解释最小答案类型 | pass | unit-test | `python -m pytest -q tests/test_m1_ask_workpack.py` | 0 | 12 passed | - | WorkPackage 六类 kind（single/rank/trend/compare/reconcile/definition/unsupported）最小布局，单值不出图、不强推六段式 |
| AC20 图文/追问/执行摘要（确定性部分） | pass | unit-test | `npm test -- --run`（含 chartSpec.test.ts）＋`tests/test_m1_ask_workpack.py` | 0 | 前端 161 passed ＋ 后端 12 passed | - | 混合单位/负值/Top N 图表规则、无假图假数字、执行摘要只投影真实事件；**UI 端到端部分见 AC20-E2E（NOT RUN）** |
| AC20-E2E Playwright 端到端 | **not_run** | ui | `npx playwright test tests/full-pass.spec.ts` | - | - | - | 无运行中后端/前端服务，本轮未执行；spec 已补 M1 端到端断言 F14（两 DM 净收款＋证据抽屉不泄物理表），留待有服务时跑 |
| AC21 术语/别名/作用域冲突 | pass | unit-test | `python -m pytest -q tests/test_m1_asset_discovery.py tests/test_m1_semantic_registry.py` | 0 | 25 passed | permission | 「销售额」歧义→业务澄清不任选视图；渠道别名解析；无权词与不存在词不可区分（不泄漏资产存在性） |
| AC22 问法候选/撤回/依赖变化/金标不泄漏 | pass | unit-test | 同 AC21 命令＋AC10 命令内 test_m1_semantic_release | 0 | 25＋（含于 AC10 的 36） | permission | 未审核/已撤回例问不注入、撤回即影响新请求、依赖指纹变化即时阻断、验收金标不进检索 |

## 4. 全量回归与交付自检

| 项 | 状态 | 命令 | 退出码 | 计数 | 备注 |
|---|---|---|---|---|---|
| REG-ALL 后端全量 | fail（唯一红项=环境性） | `python -m pytest -q` | 1 | **1858 collected / 1856 passed / 2 failed**（549.95s） | 2 failed=`tests/test_data_worker.py::test_cli_entry_point_exists_and_runs`、`::test_cli_reports_a_missing_job_without_a_traceback`：子进程 `python -m aiyykf.data.worker` 报 `ModuleNotFoundError: No module named 'aiyykf'`（子进程不带 backend/src/PYTHONPATH，本机测试环境问题，master 同样失败）；如实计 2 failed，未删除未修改 |
| FE-TEST 前端 vitest | pass | `npm test -- --run` | 0 | **161 passed / 19 文件** | 含 chartSpec.test.ts、modelView.test.ts |
| FE-BUILD 前端构建 | pass | `npm run build`（TEMP 重定向） | 0 | built in 5.67s | 默认 TEMP 因宿主权限清理失败属环境问题（同 D0 期结论）；TEMP 重定向/Docker 内构建均成功 |
| VERIFY-DELIVERY | pass | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/verify-delivery.ps1` | 0 | **OK 13 / PENDING 4 / MISSING 0** | PENDING 4 均为「本人才能做」项＋API 未起，脚本不代签 |
| UI-E2E Playwright | **not_run** | `npx playwright test tests/full-pass.spec.ts` | - | - | 无运行中服务（NOT RUN）；spec 已补断言未运行 |

## 5. 未运行项（NOT RUN，照实单列，不凑通过）

| 项 | 状态 | 原因 |
|---|---|---|
| U05 外部数据库接入（MySQL/Doris/真实生产库） | **NOT RUN** | D0/M1 范围即 SQLite 演示档，另行验收（计划 21 M1 边界） |
| M2 知识线剩余（U10 文档版本索引等） | **NOT RUN** | 不在 M1 范围；U12 首次交付不等 M2 |
| 真模型端到端问答 | **NOT RUN** | 无 .env/模型密钥、不调付费模型；真模型成绩均为历史存档（带日期单列） |
| 人工签核（manual-ui / learning / mock-interview） | **NOT RUN（PENDING）** | 本人实操项，脚本与 AI 均不代签（verify-delivery PENDING 4 中的 3 项） |
| Playwright 全按钮普查 / M1 端到端 F14 | **NOT RUN** | 无运行中后端/前端服务；断言已补在 frontend/tests/full-pass.spec.ts |

## 6. 五分钟演示脚本

见 `reports/m1/demo-script.md`：业务提问→自动找指标→两张 DM 受控聚合（净收款 70 oracle）→口径/质量/水位→后台候选验证/发布/回滚＋一条 RAG 两块证据问题；含「本人改一个合法条件、定位一个失败、说明限制」三步，未实操部分标 **PENDING（本人签核项）**。

## 7. 结论：能宣称什么 / 不能宣称什么

**能宣称**（每条对应 §3/§4 实跑证据）：

1. **SQLite 演示档双 DM 闭环**：业务提问不选视图 → 语义注册自动找指标 → dm_payment_daily/dm_refund_daily 分别受控聚合 → 100−10−20=70 净收款 oracle 通过；缺失≠0、防关联放大、AST 白名单全部有测试锚点。
2. **后台发布闭环**：候选→验证→发布→下一请求生效→回滚，保存≠生效、失败不替换现行版、并发 409、无权不能发布（AC10 36 条）。
3. **最小答案类型**：查值/趋势/比较/对账/定义/不支持六类 WorkPackage，共享 run_id、无假图假数字（AC19/AC20 确定性部分）。
4. **当期数字**：后端 1858 collected / 1856 passed / 2 failed（环境性）；前端 161/161；verify-delivery OK 13/PENDING 4/MISSING 0。README 与 docs/interview-pack.md 的当前数字全部取自 docs/FACTS.json（单一事实源）。

**不能宣称**：

1. 不能宣称真实数据库接入、生产规模、真实数据水位或全平台发布——证据止于 SQLite 合成数据。
2. 不能宣称真模型成绩是本轮实测——本轮未调用付费模型；历史成绩带日期单列。
3. 不能宣称 Playwright/UI 端到端通过——无服务 NOT RUN（断言已备）。
4. 不能宣称人工签核完成——manual-ui/learning/mock-interview 三项 PENDING（本人实操）。
5. 全量回归整体标记仍为 fail（唯一原因=2 条已知环境性失败），不得对外说「全绿」；准确说法是「1856/1858 通过，2 条已知环境性失败（master 同样），非产品回归」。

## 附录：Playwright E2E 已执行（2026-11-10）

上文标注 Playwright NOT RUN 的条目已被本轮执行取代：

- 全量 25 spec / 65 用例 → **63 passed / 0 failed / 2 skipped / 0 did-not-run**（8.9m，exit 0）
- 证据：[../e2e/e2e-full-20261110.md](../e2e/e2e-full-20261110.md)；分诊与修复记录：[../e2e/timeout-triage.md](../e2e/timeout-triage.md)、[../e2e/f8-triage.md](../e2e/f8-triage.md)、[../e2e/decisions-3-4.md](../e2e/decisions-3-4.md)
- 本轮 E2E 发现并修复 3 个产品 bug（/analysis 首屏 null 崩溃、eval 题集未入镜像、单 ask 双 result_id）与 1 个后台渲染语义问题（指标 id 多处渲染导致 Playwright 严格模式冲突）
- 真模型评测（40/40、20/20、35/36 等）仍是带日期的历史存档，未重跑；人工签核仍 PENDING

## 附录：真模型三套评测已复跑（2026-11-10）

上文「真模型评测 NOT RUN」已被本轮执行取代（D0–M2 改造后的当前代码）：

- dev **40/40**、holdout **20/20**（holdout-002 经 A13 证据白名单修复后三轮 20/20，题面与 hash 未改）、RAG 引用 **36/36**（rag-dev-017、rag-dev-009 均已当日修复：门禁误拒 + 打包窗口挤占；embedding=bge-m3）
- profile=real，embedding=openai-compatible/bge-m3；报告：reports/eval/{dev,holdout,rag}-real-20261110.json
- 历史成绩（2026-10-24：dev 40/40、holdout 20/20、rag E0 36/36 / E2 35/36）继续带日期存档，不与本轮混算
