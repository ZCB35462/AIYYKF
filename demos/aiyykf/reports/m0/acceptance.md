# M0 当前验收摘要（acceptance.md）

- 生成时间（UTC）：2026-11-09T12:02:11+00:00
- 整体结论：**fail**
- 计数：pass=15，fail=1，not_run=2，skip=6
- catalog_sha：0f1adf718a3e
- corpus_sha：27a5b4cf5062
- dataset：确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）
- git_commit：38caac6
- model：未调用付费模型（真模型成绩均为历史存档）
- retrieval_profile：mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0
- suite_dev_sha：24542b23436c
- suite_holdout_sha：1455e5e2921f
- uncommitted_fingerprint：ad66d172273c（dirty files=9）

## 实际运行命令
- `python -m pytest -q tests/test_m0_acceptance_matrix.py`
- `python -m pytest -q tests/test_m0_caliber_period_oracle.py（AC01）`
- `python -m pytest -q tests/test_m0_natural_month_comparison.py（AC02）`
- `python -m pytest -q tests/test_comparison.py tests/test_compare_periods.py（AC07）`
- `python -m pytest -q tests/test_m0_knowledge_scope.py tests/test_retrieval_scope.py（AC08）`
- `python -m pytest -q tests/test_m0_history_access.py tests/test_threads_api.py（AC09）`
- `python -m pytest -q tests/test_m0_retrieval_profile.py（AC10）`
- `python -m pytest -q tests/test_m0_rag_answer_completeness.py tests/test_knowledge_answer_completeness.py（AC11）`
- `python -m pytest -q tests/test_m0_knowledge_versions.py（AC12）`
- `python -m pytest -q tests/test_m0_rag_answer_completeness.py tests/test_m0_prompt_contract.py（AC13）`
- `python -m pytest -q tests/test_m0_result_evidence.py（AC14）`
- `python -m pytest -q tests/test_retrieval_attribution.py tests/test_retrieval_metrics_protocol.py（AC23）`
- `python -m pytest -q tests/test_m0_prompt_contract.py（AC25）`
- `python -m pytest -q（后端全量，exit 1：2 条已知环境性失败）`
- `npm test -- --run（前端 vitest，exit 0）`
- `npm run build（TEMP 重定向后，exit 0）`

## 逐项证据

| 项 | 状态 | 证据 | 命令 | 退出码 | 指纹 | 运行日期 | 执行身份/来源 | 关键面 | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| AC01 | pass | unit-test | `python -m pytest -q tests/test_m0_caliber_period_oracle.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | amount,version | - |
| AC02 | pass | unit-test | `python -m pytest -q tests/test_m0_natural_month_comparison.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | amount | - |
| AC07 | pass | unit-test | `python -m pytest -q tests/test_comparison.py tests/test_compare_periods.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | version | - |
| AC08 | pass | unit-test | `python -m pytest -q tests/test_m0_knowledge_scope.py tests/test_retrieval_scope.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | permission | - |
| AC09 | pass | unit-test | `python -m pytest -q tests/test_m0_history_access.py tests/test_threads_api.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/http | permission | - |
| AC10 | pass | unit-test | `python -m pytest -q tests/test_m0_retrieval_profile.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/http | state-machine | - |
| AC11 | pass | unit-test | `python -m pytest -q tests/test_m0_rag_answer_completeness.py tests/test_knowledge_answer_completeness.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | - | - |
| AC12 | pass | unit-test | `python -m pytest -q tests/test_m0_knowledge_versions.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | version | - |
| AC13 | pass | unit-test | `python -m pytest -q tests/test_m0_rag_answer_completeness.py tests/test_m0_prompt_contract.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | permission | - |
| AC14 | pass | unit-test | `python -m pytest -q tests/test_m0_result_evidence.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/http | version | - |
| AC23 | pass | unit-test | `python -m pytest -q tests/test_retrieval_attribution.py tests/test_retrieval_metrics_protocol.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | - | - |
| AC25 | pass | unit-test | `python -m pytest -q tests/test_m0_prompt_contract.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | permission | - |
| AC19 | not_run | unit-test | `-` | - | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | - | U08 完整答案类型切换未实施（M0 仅同源基础）—— 无运行证据，NOT RUN |
| E03-SUM | pass | unit-test | `python -m pytest -q tests/test_m0_acceptance_matrix.py` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | - | - |
| REG-ALL | fail | unit-test | `python -m pytest -q` | 1 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | - | 2 failed 均为 tests/test_data_worker.py 2 条已知环境性失败（CLI 入口环境），非产品回归；其余 1786 全绿 |
| FE-TEST | pass | unit-test | `npm test -- --run` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | - | - |
| FE-BUILD | pass | build | `npm run build` | 0 | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | test-double/direct | - | esbuild 默认 TEMP 目录清理被环境拒绝；TEMP 重定向后构建通过 |
| UI-E2E | not_run | ui | `npx playwright test tests/probe-ask.spec.ts` | - | catalog_sha=0f1adf718a3e; corpus_sha=27a5b4cf5062; dataset=确定性夹具 toy-lifecycle-v1 / retail-demo-v1（种子生成）; git_commit=38caac6; model=未调用付费模型（真模型成绩均为历史存档）; retrieval_profile=mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0; suite_dev_sha=24542b23436c; suite_holdout_sha=1455e5e2921f; uncommitted_fingerprint=ad66d172273c（dirty files=9） | 2026-11-09 | -/ui | - | 无运行中后端/服务，Playwright 未执行（NOT RUN）；spec 已补同 run_id 与撤权旧会话断言 |
| HIST-backend-1578 | skip | archive | `reports/eval/（存档引用）` | - | （同页首） | 2026-11-08 | real/direct | - | 历史存档：1578/1578 passed（reports/acceptance-matrix.md）—— 非今日成绩 |
| HIST-dev-40 | skip | archive | `reports/eval/（存档引用）` | - | （同页首） | 2026-10-24 | real/direct | - | 历史存档：真模型 dev 40/40（real:deepseek-flash）—— 非今日成绩 |
| HIST-rag-dev-E0 | skip | archive | `reports/eval/（存档引用）` | - | （同页首） | 2026-10-24 | real/retrieval | - | 历史存档：E0 36/36 与 E2 35/36 并列记录 —— 非今日成绩 |
| HIST-rag-dev-E2 | skip | archive | `reports/eval/（存档引用）` | - | （同页首） | 2026-10-24 | real/retrieval | - | 历史存档：并列记录 —— 非今日成绩 |
| HIST-holdout-20 | skip | archive | `reports/eval/（存档引用）` | - | （同页首） | 2026-10-24 | real/direct | - | 历史存档：holdout 20/20（修复前后并列见 eval/revisions.md）—— 非今日成绩 |
| HIST-rag-holdout-52 | skip | archive | `reports/eval/（存档引用）` | - | （同页首） | 2026-11-08 | real/retrieval | - | 历史存档：35/47 → 47/47（2026-11-08 修 A17 后）—— 非今日成绩 |

## 历史成绩（带日期，仅存档引用 —— 不是今日成绩）

| 套件 | 成绩 | 运行日期 |
|---|---|---|
| backend-full（历史基线） | 1578/1578 | 2026-11-08 |
| dev-v1（开发调参集，不作泛化结论） | 40/40 | 2026-10-24 |
| rag-dev-v1/E0-bm25（与 E2 轮并列，不择优） | 36/36 | 2026-10-24 |
| rag-dev-v1/E2-rrf/bge-m3（与 E0 轮并列，不择优） | 35/36 | 2026-10-24 |
| holdout-v1 | 20/20 | 2026-10-24 |
| rag-holdout-52 必需事实齐全（E0-bm25,k=5） | 47/47 | 2026-11-08 |

## 未实施项（不得混入通过率）

| 项 | 状态说明 |
|---|---|
| AC03 | 不混入本轮 —— D0 数据层阶段已验（reports/d0/acceptance.md） |
| AC04 | 不混入本轮 —— D0 数据层阶段已验（reports/d0/acceptance.md） |
| AC05 | 不混入本轮 —— D0 数据层阶段已验（reports/d0/acceptance.md） |
| AC06 | 不混入本轮 —— D0 数据层阶段已验（reports/d0/acceptance.md） |
| AC15 | 未实施（U05 DM 视图变更门禁，后续阶段） |
| AC16 | 未实施（U11 真实水位/多源对齐，后续阶段） |
| AC17 | 未实施（U09 报表对账，后续阶段） |
| AC18 | 未实施（U10 文档版本索引，后续阶段） |
| AC20 | 未实施（U08 图文/追问 UI 验收，M1/M2） |
| AC21 | 未实施（U04/U07 术语映射，M1/M2） |
| AC22 | 未实施（U03/U07/U13 问法候选运营，M1/M2） |
| AC24 | 未实施（U10 片段修订/原文定位，M1/M2） |
| AC26 | 未实施（U03/U13 提示词同题对照，M1/M2） |

## 说明
- M0 适用项 AC01/02/07-14/23/25 本轮实测全绿（每条带命令/退出码/指纹）；AC19 因 U08 未实施记 NOT RUN。
- 全量后端：1788 collected / 1786 passed / 2 failed —— 2 条失败为 tests/test_data_worker.py 已知环境性失败（CLI 入口环境），非产品回归。
- 前端：vitest 148/148（18 文件）；npm run build 通过（需 TEMP 重定向，环境限制）。
- Playwright（probe-ask.spec.ts 同 run_id/撤权旧会话断言）与真实模型评测：无服务/无凭据 —— NOT RUN，不凑通过。
- AC14 证据注明：P02 网关接缝迁移（Depends(get_model_gateway)）后测试替身同步修复，产品行为未回归。
- 历史成绩（40/40、36/36、1578/1578 等）仅带日期存档引用，不作今日成绩；不同套件/日期分列。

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
