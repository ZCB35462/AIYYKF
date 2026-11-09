# 13 M0 ChatBI 可信计算与结果 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 D0 的已发布 DM 入口之上使口径版本、自然月比较、指标单位、水位与查询结果在后端、Agent、前端始终一致。
**Architecture:** 保留现有指标目录与 transform/caliber 版本链，先用独立原始事件 oracle 固定跨期退款期望，再改比较和渲染；AnalysisResult 的结构化事实为唯一对外数字源，Agent 文本只解释且引用 run_id。
**Tech Stack:** Python 3.12、SQLite、FastAPI、Pydantic、React/TypeScript、pytest/Vitest/Playwright；不增加数据库引擎或 SQL 第二通道。
**Spec:** [11 总计划 U01/AC01、AC02、AC07、AC09、AC14、AC19](<./11-AI数据应用产品化改进总计划.md>)、[19 总包](<./19-全项目细化实施路线与验收总包.md>)、[18 D0](<./18-D0治理维度与DM消费视图实施计划.md>)。

## Global Constraints
- D0 已验收且 ChatBI 只查询已发布 DM；不得为了适配旧测试重开 ADS/DWD 物理表回退。
- 期间 Asia/Shanghai 左闭右开，自然月比较与等长窗口是不同模式；口径版本和退款归属规则必须与目录、ADS 实存和结果标签一致。
- 金额整数分；人数/件数/比例/时点余额按元数据，不能统一除以 100；水位未知不得用查询当前时刻填充。
- 未知/缺失/零/未加工/过期/不可比区分；不新增隐藏平衡项、无依据自动重算或 IFERROR 式遮错。
- 用户旧工作树不覆盖；只登记真实执行证据，历史评测不当本次回归。

## Review Focus
1. 跨期退款旧/新口径标签相同但实算不同：C01 的跨版本×跨归属期独立 oracle。
2. 2 月自然月前期应是 1 月完整自然月而非相同天数窗口：C02 的月份边界测试。
3. 库存件数和人数显示“元”：C03 的混合单位前端/后端测试。
4. 旧数据无批次/水位时若返回查询时间即假新鲜：C04 的 unknown 测试。
5. 晚到响应把新条件配旧图：C05 的 run_id 和取消竞争测试。

## 文件责任及依赖
| 任务 | 主文件 | 新测试 |
|---|---|---|
| C01 版本×期间 | backend/src/aiyykf/data/transform.py、analysis/caliber.py、analysis/query_spec.py | backend/tests/test_m0_caliber_period_oracle.py |
| C02 月份与可比性 | backend/src/aiyykf/analysis/comparison.py、analysis/compare.py、api/analysis.py | backend/tests/test_m0_natural_month_comparison.py |
| C03 元数据单位 | backend/src/aiyykf/analysis/catalog.py、analysis/render.py、assets/catalogs/metrics-v1.yaml、frontend/src/app/chartSpec.ts | backend/tests/test_m0_metric_units.py、frontend/src/app/chartSpec.test.ts |
| C04 结果/水位 | backend/src/aiyykf/core/contracts.py、analysis/executor.py、agents/summary.py | backend/tests/test_m0_result_evidence.py |
| C05 前端同 run | frontend/src/features/analysis/AnalysisPage.tsx、frontend/src/app/contracts.ts、frontend/src/app/conversations.ts | frontend/src/app/resultPackage.test.ts、frontend/tests/probe-attribution.spec.ts |

### Task C01: 固定退款口径版本与归属日期
**Interfaces:** consumes 已有 caliber_rules_from_catalog()/build_all() 与 DM 支付/退款视图；produces 同一 metric_id×业务日期的可执行规则、口径版本和独立期望金额。
- [ ] Step 1：在 test_m0_caliber_period_oracle.py 用原始事件独立 SQL 和手算表固定支付 100 元/两笔退款 10+20 元、退款跨月、v1/v2 下每月金额和标签；断言 ADS 与 DM 都匹配，不以生产 transform 计算 expected。
- [ ] Step 2：backend 运行 python -m pytest -q tests/test_m0_caliber_period_oracle.py，记录真正失败的金额/月份/版本，已正确实现时只补回归不为造红灯删代码。
- [ ] Step 3：仅在失败断言对应的 transform.py/caliber.py/query_spec.py 中统一版本生效判定基准、业务归属日期与结果版本标签；禁止把历史重算写回当前活动库。
- [ ] Step 4：运行 python -m pytest -q tests/test_m0_caliber_period_oracle.py tests/test_caliber_versions.py tests/test_caliber_drift_golden.py tests/test_caliber_excludes.py tests/test_warehouse_layers.py；逐月核数而非仅核全期合计。

### Task C02: 自然月比较与可比性门禁
**Interfaces:** consumes C01 的期间/版本标签，produces 由服务端返回的 CompareResult（或沿用现有类型）与可比状态；前端不单独算跨版本增长率。
- [ ] Step 1：test_m0_natural_month_comparison.py 写 2026-02-01 至 03-01 对比完整 2026-01-01 至 02-01 的断言，以及等长窗口模式、基期为零、跨版本、混合币种/单位拒绝；/change-hint 当前直接接受客户端 Comparability，测试必须证明服务器重新核验而非信任请求中的可比标志；禁前端自行上一期减 30 天。
- [ ] Step 2：运行该测试确认当前错误；保留已正确分支的现有测试作为绿色对照。
- [ ] Step 3：只在 comparison.py/compare.py/API 把 period_mode、基期/本期、可比理由写进结构化契约；跨版本默认不出差值，用户选重算但当前未实现要明确返回不支持而非假按钮。
- [ ] Step 4：运行 python -m pytest -q tests/test_m0_natural_month_comparison.py tests/test_comparison.py tests/test_compare_periods.py tests/test_caliber_drift.py；前端相关周期函数加 Vitest 完整月断言。

### Task C03: 单位元数据与图表正确性
**Interfaces:** consumes MetricCatalog 中 metric_id→unit；produces format_metric_value(metric_id,value,catalog) 的规范显示和 chart series 单位，避免当前 render.py 中 _COUNT_UNITS={M04,M05} 硬编码。当前 ResultFact 不含 unit，C03 需在新/既有事实投影加可选 unit 并保持旧调用兼容。
- [ ] Step 1：test_m0_metric_units.py 的参数表覆盖 M01 分→元、M04 单、M05 人、库存件、分母为零的比例 undefined；chartSpec.test.ts 覆盖混合单位不混图、负值不用饼图。
- [ ] Step 2：运行 python -m pytest -q tests/test_m0_metric_units.py 与 npm test -- --run，记录预期失败；若 catalog.unit 已正确，避免复制第二套单位表。
- [ ] Step 3：render.py 从 catalog.unit/metric.caliber 投影单位和倍率，写 KPI、表、图同一单位元数据；catalog 缺明确单位时不冒充金额，明确不支持/未知。
- [ ] Step 4：跑 tests/test_render.py tests/test_catalog.py tests/test_m0_metric_units.py，以及 frontend 的 npm test -- --run、npm run build；验证整数分未在计算链中提前换元。

### Task C04: 结果证据与真实水位语义
**Interfaces:** consumes D0 数据产品活动发布包与可证明批次/水位；produces AnalysisResult 中 queried_at、data_cutoff、last_successful_batch_at（无来源时 null/unknown）、同一 run_id 的 metric/period/unit/version/source/status；由 api/analysis、Agent 工具与历史复用。
- [ ] Step 1：test_m0_result_evidence.py 分别建立有水位/仅查询时间/未加工三类库：不能把 datetime.now 当 data_cutoff；无水位只能 unknown/null；模型摘要不得改变 totals/单位/口径。
- [ ] Step 2：运行 python -m pytest -q tests/test_m0_result_evidence.py；预期 executor.py 当前 data_cutoff=datetime.now 暴露失败。
- [ ] Step 3：在 contracts.py 增可选字段保持 extra=forbid 的老调用兼容，executor 从真实数据集 manifest/批次取 cutoff 与加工时间，无证据留 null；api/analysis.py 的 /query 与 /ask 都投影 period/cutoff/limitations/口径/单位，不只给 Agent。status 当前仅 completed/no_data/insufficient_evidence/conflict，必要的新状态须同步前端契约而非任意赋值。摘要保留受控来源引用；U11 后续可补真实水位，本任务不虚构。
- [ ] Step 4：运行 tests/test_m0_result_evidence.py tests/test_executor.py tests/test_analysis_api.py tests/test_analysis_ask_api.py tests/test_contracts.py tests/test_api_summary_json.py；敏感 SQL 仍不进业务投影。

### Task C05: 前端自适应结果与历史/并发一致
**Interfaces:** consumes C02/C03/C04 的单次运行结果和 14 的 require_thread_access 结果；produces 仅从结构化契约渲染的 KPI/表/图/口径/限制，所有块共享 run_id；此处只做 M0 同源基础，U08 才做完整答案类型切换与理解卡。
- [ ] Step 1：resultPackage.test.ts 固定 run A/B 先后返回、晚到 A 不能覆写 B；混合单位禁止单轴图、跨版本不可比时无裸差值；旧历史依赖不全不能恢复敏感内容。
- [ ] Step 2：运行 npm test -- --run；现有纯函数若不支持这一规则应出现红灯，避免直接改大页面一堆逻辑。
- [ ] Step 3：抽纯函数归属 app/resultPackage.ts（选择 run/latest、单位/比较状态/图表构建），AnalysisPage.tsx 接线；服务器端重新鉴权、前端只渲染状态。六段式保留但单值输出不强行造空图。
- [ ] Step 4：运行 npm test -- --run && npm run build；后端跑 tests/test_analysis_projection.py；有服务时 Playwright probe-attribution.spec.ts 核实际金额/期间和旧请求竞争。

## M0 交接与验收
C01→C02；C03/C04 在 D0 后可并行但都影响结果投影，须指定整合者顺序改共享字段；C05 等 C02/C03/C04 与历史权限接缝就绪。AC01/02/07/09/14/19 必须给“通过/失败/未运行”逐项证据。本文不包含真实数据库、后台模型发布或 M1 多视图产品 UI；实际测试数与工期只在实施后记录。
