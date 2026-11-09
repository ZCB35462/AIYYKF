# D0 验收记录（acceptance）—— 治理维度与 DM 消费视图

- 验证人：docs-d0（task-4，文档收口）；Lead 定稿复核（补入 55/1633 与最终回归数字、更新 §5 的 7000 证据）
- 日期：2026-11-09（Asia/Shanghai）
- Worktree：`.agents/worktrees/governed-dm-implementation`（分支 governed-dm-implementation）；**全部命令在该 worktree 内执行，未触碰主仓库**
- 执行目录约定：`backend` = `demos/aiyykf/backend`（相对 worktree 根）；除特别注明外，pytest 命令均在 `backend` 执行
- 范围声明：本文件与 `docs/plans/18-D0治理维度与DM消费视图实施计划.md` 的 checkbox 回填是本次唯一写入；未改代码/测试、未执行任何 git 写操作（commit/stash/reset 均未做）、未读 .env

---

## 1. 基线与指纹

### 1.1 验收开始时快照（2026-11-09 14:09 采集，当时 D0 改动全部未提交）

- 命令：`git rev-parse HEAD`（worktree 根）→ 退出码 0
- 结果：`d1b3c7108d9ffd738af3d47da20e669728928020`（与任务书基线一致）

- 命令：`git status --porcelain` → 退出码 0。改动清单（21 个修改 + 13 个未跟踪条目）：

```
 M demos/aiyykf/README.md
 M demos/aiyykf/assets/catalogs/data-products-v1.yaml
 M demos/aiyykf/assets/standards/data-standards-v1.yaml
 M demos/aiyykf/backend/src/aiyykf/analysis/compare.py
 M demos/aiyykf/backend/src/aiyykf/analysis/compiler.py
 M demos/aiyykf/backend/src/aiyykf/analysis/executor.py
 M demos/aiyykf/backend/src/aiyykf/analysis/sql_guard.py
 M demos/aiyykf/backend/src/aiyykf/analysis/tools.py
 M demos/aiyykf/backend/src/aiyykf/core/data_products.py
 M demos/aiyykf/backend/src/aiyykf/data/generator.py
 M demos/aiyykf/backend/src/aiyykf/data/schema.sql
 M demos/aiyykf/backend/src/aiyykf/data/transform.py
 M demos/aiyykf/backend/src/aiyykf/data/validators.py
 M demos/aiyykf/backend/tests/test_compiler.py
 M demos/aiyykf/backend/tests/test_executor.py
 M demos/aiyykf/backend/tests/test_oss_adopted.py
 M demos/aiyykf/backend/tests/test_query_tools.py
 M demos/aiyykf/backend/tests/test_review_fixes.py
 M demos/aiyykf/backend/tests/test_warehouse_layers.py
 M demos/aiyykf/reports/eval/rag-retrieval-dev-20261108.json
 M demos/aiyykf/reports/eval/rag-retrieval-holdout-20261108.json
?? demos/aiyykf/backend/full-pytest-d0.txt
?? demos/aiyykf/backend/src/aiyykf/data/dm_views.py
?? demos/aiyykf/backend/tests/test_d0_dimensions.py
?? demos/aiyykf/backend/tests/test_d0_dm_oracle.py
?? demos/aiyykf/backend/tests/test_d0_dm_query_boundary.py
?? demos/aiyykf/backend/tests/test_d0_dm_release.py
?? demos/aiyykf/backend/tests/test_d0_dm_views.py
?? demos/aiyykf/reports/d0/
?? demos/aiyykf/reports/eval/_t17_holdout_default_only.json
?? docs/plans/11-AI数据应用产品化改进总计划.md
?? docs/plans/18-D0治理维度与DM消费视图实施计划.md
?? docs/plans/19-全项目细化实施路线与验收总包.md
?? docs/superpowers/
```

- 未提交 diff 指纹。命令：`$d = (git diff | Out-String); $sha=[System.Security.Cryptography.SHA256]::Create(); ($sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($d)) | %{ $_.ToString('x2') }) -join ''` → 退出码 0
- **git diff SHA256（14:09 快照）=`d9ed9fac28213bbb74998d9c0e79ad50f97b987b2d5e91acd4b3208359a7f0ef`**

### 1.2 文档落盘前复核（2026-11-09 14:26）

- 命令：`git rev-parse HEAD; git branch --show-current; git log --oneline -3` → 退出码 0
- 结果：HEAD 已推进到 `298ec16507f96953826c68025f09251736a03966`（分支仍为 governed-dm-implementation）。期间**其他成员在获得授权后按计划分批提交**了 3 个 D0 提交（本执行者未做任何 git 写操作）：

```
298ec16 feat(data-product): 数据产品卡绑定已发布 DM 视图与定义指纹
0d67c68 fix(analysis): ChatBI 全部查询入口收敛到已发布 DM 视图
0c82052 feat(data): D0 治理 DIM 来源与 DM 消费视图定义
```

- 命令：`git status --porcelain` → 退出码 0。剩余未提交改动（D0 代码/测试已被上述提交吸收）：

```
 M demos/aiyykf/reports/eval/rag-retrieval-dev-20261108.json
 M demos/aiyykf/reports/eval/rag-retrieval-holdout-20261108.json
?? demos/aiyykf/backend/full-pytest-d0.txt
?? demos/aiyykf/reports/d0/
?? demos/aiyykf/reports/eval/_t17_holdout_default_only.json
?? docs/plans/11-AI数据应用产品化改进总计划.md
?? docs/plans/18-D0治理维度与DM消费视图实施计划.md
?? docs/plans/19-全项目细化实施路线与验收总包.md
?? docs/superpowers/
```

- **git diff SHA256（14:26 复核）=`305ab83952257dbdbaf9d51eb4a6d0b067759281713d4defb4c6ecfd21463d87`**（同一命令，退出码 0；与 1.1 差异来源 = 3 个提交吸收了原未提交 diff）
- 测试结论对当前 HEAD 仍成立的依据：本报告首轮测试执行在 14:12–14:21 完成（当时 D0 五文件收集数 = 52）；此后补入 3 条用例（oracle 7000 样例 1 条、test_d0_dm_release.py 2 条），定稿前已按当前代码全部复测（五文件 55 collected / 55 passed，见 §3；全量见 §6）。
- 注：`full-pytest-d0.txt` 为此前全量跑的既有日志（非本次产生）；本次验证为收集证据临时写过一个日志文件，已按"只写两个文档"的约束删除，worktree 未留残留。

## 2. 数据 hash（seed 42 确定性生成库）

- 命令：临时目录下 python 脚本（`sys.path` 指向 `backend/src`）执行
  `generate(GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"), tmp_dir)`，
  然后对 `business.sqlite` 文件字节算 SHA256，并查询 `ads_cash_metric`。执行目录：`backend`；输出目录：`%TEMP%\d0-datahash-20261109-141016` → **退出码 0**
- **sqlite 文件 SHA256 = `be4b77db18d88cf8eb89f37235d40c93276d9e86c84006fb582a252cae6c2940`**
  - 确定性复跑（第二个全新临时目录，同配置）→ 退出码 0，SHA256 完全相同；`manifest.dataset_hash` 亦稳定：`fe0affe17d7aa75cc4cd3f738daae1f6e8415a8bbf0bba8206af3f5828a80041`
- **`ads_cash_metric` 行数 = 648**
- **M01 金额 = 21,500,000 分**（event_count 233）；**M02 金额 = 3,500,000 分**（event_count 233）——全量 business_date 范围、按 `metric_id` 求和 `metric_value`（整数分）
- 交叉核对（oracle 用窗口，2026-02，Asia/Shanghai 左闭右开 `[2026-02-01, 2026-03-01)`）：
  命令：python 脚本对 `cash_events` 原始事件按 `event_type` 求和，同时对 `ads_cash_metric` 同窗口求和 → **退出码 0**
  - 原始事件：支付 10,000,000 分 / 退款 2,000,000 分 / 净 8,000,000 分
  - ADS：M01 = 10,000,000 分 / M02 = 2,000,000 分 / 净 8,000,000 分 —— **与原始事件逐项一致**

## 3. 五任务逐条验收（文件 + 测试命令 + 退出码 + 通过数）

以下 pytest 命令执行目录均为 `backend`。

### Task 1：DIM 来源治理与质量保护

- 文件：`src/aiyykf/data/schema.sql`（新增 ods_dim_* 来源表）、`data/generator.py`（ODS 写入）、`data/transform.py`（load_ods_dimensions/build_dimensions 接入 build_all）、`data/validators.py`（QR-DIM-013 孤儿引用/事实维度缺失检查）、`assets/standards/data-standards-v1.yaml`（QR-DIM-013 规则+rationale）、`tests/test_d0_dimensions.py`（新增 7 用例）
- 命令：`python -m pytest -q tests/test_d0_dimensions.py tests/test_warehouse_layers.py tests/test_generator.py tests/test_quality_rules.py` → **退出码 0，62 passed（45.93s）**
- 结论：PASS；四张 dim_* 与 ods_dim_* 键集合一致、孤儿父级/事实维度缺失阻断激活、toy 模板不造伪维度（test_d0_dimensions.py 7/7）。

### Task 2：DM 视图契约与旧库兼容探针

- 文件：`data/schema.sql`、`data/generator.py`（加工成功后 create_dm_views/validate_dm_views）、`src/aiyykf/data/dm_views.py`（新增，DM_CASH_VIEWS/DM_INVENTORY_VIEWS/DM_RECORD_VIEWS 白名单）、`tests/test_d0_dm_views.py`（新增 11 用例）
- 命令：`python -m pytest -q tests/test_d0_dm_views.py tests/test_warehouse_layers.py tests/test_caliber_versions.py` → **退出码 0，69 passed（27.76s）**
- 结论：PASS；dm_payment_daily/dm_refund_daily 与 ads_cash_metric 同行键逐行一致、M03 不伪造第三视图、空 ADS 报"未加工"、篡改视图报错、旧库只在隔离候选迁移（11/11）。

### Task 3：ChatBI 数据库执行入口只允许 DM

- 文件：`analysis/compiler.py`（layer='dm'、派生指标不入 SQL）、`analysis/executor.py`（dm 分支、DM_UNAVAILABLE 失败关闭）、`analysis/sql_guard.py`（guard_chatbi_compiled）、`tests/test_d0_dm_query_boundary.py`（新增 18 条：13 个测试函数其中 1 个 6 参数）、`tests/test_warehouse_layers.py`（"只查 ADS"旧断言替换为 DM）
- 命令：`python -m pytest -q tests/test_d0_dm_query_boundary.py tests/test_query_tools.py tests/test_warehouse_layers.py tests/test_sql_guard.py tests/test_mcp_surface.py` → **退出码 0，85 passed（50.43s）**
- 结论：PASS；AST 白名单证据见 §4。

### Task 4：独立核数与跨视图缺失语义

- 文件：`tests/test_d0_dm_oracle.py`（新增 6 用例，含 `test_two_refunds_do_not_amplify_one_payment`）、`analysis/executor.py`（缺失侧 insufficient_evidence 语义）
- 命令：`python -m pytest -q tests/test_d0_dm_oracle.py tests/test_oracle.py tests/test_caliber_drift_golden.py tests/test_scenarios.py` → **退出码 0，108 passed（80.44s）**
- 结论：PASS；两笔退款 7000 oracle、独立核数与缺失侧证据见 §5。

### Task 5：数据产品发布门禁与可复跑交付

- 文件：`assets/catalogs/data-products-v1.yaml`（serving_views）、`core/data_products.py`（serving_views 契约+视图定义 SHA256 指纹+source_watermark unknown）、`api/analysis.py`、`analysis/executor.py`、`analysis/sql_guard.py`、`tests/test_d0_dm_release.py`（新增 13 用例）、`tests/test_data_products.py`、`tests/test_mcp_surface.py`、`demos/aiyykf/README.md`、本文件
- 命令（相关子集）：`python -m pytest -q tests/test_data_products.py tests/test_mcp_surface.py tests/test_analysis_api.py` → **退出码 0，37 passed（27.36s）**
- 命令（全量）：`python -m pytest -q` → **退出码 1，2 failed / 1631 passed（464.14s）**，失败项为既有环境问题（见 §6）
- 前端与交付（证据采自 demos/aiyykf/reports/d0/evidence-frontend.md，verify-qa 实测）：
  - `npm test -- --run`（frontend）→ 退出码 0，**117 passed（17 文件）**
  - `npm run build`（规范环境）→ 退出码 1：tsc 通过、632 模块转换成功，失败点为宿主 Temp 下 esbuild 删临时文件 Access denied（环境问题）；TEMP 重定向构建 → 退出码 0、Docker Linux 内构建成功
  - `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify-delivery.ps1`（demos/aiyykf）→ 退出码 0，**OK 13 / PENDING 4 / MISSING 0**
  - `bash scripts/demo-one-command.sh`（Git Bash）→ 退出码 0，8 步全 OK、**DEMO READY**（应答为脚本化 stub，worktree 无 .env/模型密钥，脚本诚实声明）

### D0 五文件汇总

- 命令：`python -m pytest -q tests/test_d0_dimensions.py tests/test_d0_dm_views.py tests/test_d0_dm_query_boundary.py tests/test_d0_dm_oracle.py tests/test_d0_dm_release.py` → **退出码 0，55 passed（36.41s）**；`--collect-only` 复核收集数 55（退出码 0）= test_d0_dimensions 7 + test_d0_dm_views 11 + test_d0_dm_query_boundary 18 + test_d0_dm_oracle 6 + test_d0_dm_release 13
- 注（计数沿革，均为实测）：51 = test_d0_dm_release.py 加业务账号物理表名不泄漏用例前；52 = 该用例加入后（14:12 实测）；**55** = 再补入 test_d0_dm_oracle.py::test_two_refunds_do_not_amplify_one_payment（1 条）与 test_d0_dm_release.py::test_ai_card_with_wrong_view_for_its_metric_is_rejected、test_unprocessed_dataset_limitation_leaks_no_table_names（2 条）后的定稿计数。

## 4. DM SQL AST 白名单证据

- 测试：`tests/test_d0_dm_query_boundary.py`（Task 3 gate 85 passed，退出码 0）
- 判据（不是字符串包含，是解析产物）：`_ast_tables()`（L92）用 **SQLGlot 解析 SQL 并收集 `exp.Table` 节点表名**；白名单 `DM_VIEWS = DM_CASH_VIEWS + DM_INVENTORY_VIEWS + DM_RECORD_VIEWS`（L44，由 `data/dm_views.py` 固定）
- 断言：
  - L157：主问数 M01/M02/M03 编译产物 `tables ⊆ DM_VIEWS` 且非空；
  - L205：参数化 6 组（M01、M02、M01+M02+M03、M08、M14 快照、M01+group_by=channel）逐条 CompiledQuery `layer=='dm'` 且 `tables ⊆ DM_VIEWS`；
  - L216：record_ref 查询 `tables == {"dm_cash_records"}`；
  - `test_derived_m03_is_computed_in_program_not_sql`：M03 不出现在 SQL（程序派生），totals M03 = M01 − M02
- caller 不可放宽：`test_execute_queries_rejects_physical_compiled_query`（`CompiledQuery(sql='SELECT metric_value FROM ads_cash_metric', allowed_tables=('ads_cash_metric',))` 送入 execute_queries 被拒，code ∈ {SQL_GUARD, DM_UNAVAILABLE}）；`test_guard_chatbi_compiled_rejects_caller_widening`（caller 白名单只能收窄 DM 集合）
- 旧库不回退物理表：`test_old_dataset_never_falls_back_to_fact`、`test_legacy_toy_without_dm_is_dm_unavailable` → 显式 `DM_UNAVAILABLE`；`test_unprocessed_ads_reports_limitation_not_silent_zero` → 承认"不等于业务为 0/未加工"
- 结论：**ChatBI 每条实际编译产物的 AST 表名集合非空且 ⊆ 已发布 DM 视图白名单；物理表/ADS/DWD/DIM 不可能从查询入口出现。**

## 5. 两笔退款 oracle 证据（10000−1000−2000=7000）

- 计划口径（Review Focus #2 / Task 4 Step 1）：一笔 10,000 分支付 + 两笔 1,000/2,000 分退款 → **10000−1000−2000=7000**，且不得因"一笔支付对两笔退款"的关联而放大。
- **主证据**：`tests/test_d0_dm_oracle.py::test_two_refunds_do_not_amplify_one_payment` —— 在隔离 retail 候选上手工改写 `ads_cash_metric` 为 1 笔支付 10,000 分（M01）+ 两笔退款 1,000 / 2,000 分（M02×2），经 `query_metrics(M01,M02,M03)` 断言：`totals["M01"] == 10000`、`totals["M02"] == 3000`、`totals["M03"] == 7000` —— 与手工 oracle 完全一致，关联不放大。
  - 命令：`python -m pytest -q tests/test_d0_dm_oracle.py` → **退出码 0，6 passed（5.81s）**
  - 命令（Task 4 gate）：`python -m pytest -q tests/test_d0_dm_oracle.py tests/test_oracle.py tests/test_caliber_drift_golden.py tests/test_scenarios.py` → **退出码 0，108 passed（80.44s）**
- 辅证（同一 Review Focus 的语义覆盖）：
  1. **独立核数**（`test_m03_matches_raw_event_oracle`）：期望值只用 `sqlite3` 对 `cash_events` 原始事件求和，**不 import 编译器公式**；M01/M02/M03 与 `query_metrics` 逐一相等。本报告独立复算（§2，退出码 0）：2026-02 窗口 支付 10,000,000 分 − 退款 2,000,000 分 = 净 8,000,000 分，与 ADS/查询结果一致。
  2. **防关联放大结构封堵**（`tests/test_compiler.py::test_the_compiled_query_records_its_metric_ids`）：M01/M02 必须拆成**两条单指标查询**分别读 `dm_payment_daily`/`dm_refund_daily`，从编译层杜绝一笔支付 JOIN 多笔退款的放大。
  3. **多笔退款场景**（`tests/test_scenarios.py::test_s09b_split_partial_refunds_within_payment`）：S09b-split-partial 一笔支付 50,000 分 vs 两笔退款 10,000 + 5,000 分。
  4. **缺失侧不伪装完整**（test_d0_dm_oracle.py）：支付侧行被清空 → `status == "insufficient_evidence"`、M01/M03 为 **None 不补 0**、limitations 明示"缺失"；`test_zero_valued_rows_are_real_zero_not_missing` 区分"真零"与"缺失"；`test_grouped_missing_side_stays_none_not_zero` 分组行同样留 None。
- 结论：**10000−1000−2000=7000 两笔退款 oracle 已作为独立测试落地并通过；支付/退款分视图聚合 + 程序派生 M03，无关联放大、无缺失补零。**

## 6. 与上一轮基线对比

| 项 | 上一轮（2026-11-08） | 本次（2026-11-09） |
|---|---|---|
| 全量后端 | 1578 passed | **1633 collected / 1631 passed / 2 failed**（464.14s，退出码 1） |
| D0 五文件 | （新增） | 55 passed / 55 collected（退出码 0） |

- 命令：`python -m pytest -q`（`backend`）→ **退出码 1，2 failed, 1631 passed, 2 warnings in 464.14s**（定稿复跑）；过程复跑 1628 passed / 2 failed（424.90s）与 1627 passed / 2 failed（366.25s），差异来自期间新增的 4 条用例
- 过程口径（各次实测）：1629/1627/2（366.25s，release 业务账号用例前）→ 1630/1628/2（382.34s，加业务账号用例后）→ 1633/1631/2（464.14s，定稿：再补 7000 oracle、指标↔视图错配、未加工脱敏 3 条用例）
- **2 个失败（环境性，非 D0 引入）**：`tests/test_data_worker.py::test_cli_entry_point_exists_and_runs`、`tests/test_data_worker.py::test_cli_reports_a_missing_job_without_a_traceback` —— 均为子进程 `python -m aiyykf.data.worker` 报 `ModuleNotFoundError: No module named 'aiyykf'`（子进程未携带 `src`/PYTHONPATH，属本机测试环境问题；master 分支同样失败）。失败退出码 1，与 D0 改动无关，未修复也未删除。
- 净变化：passed 1578 → 1631（**+53**，D0 新增测试与旧断言改造）。

## 7. 未运行项（NOT RUN）单列

| 项 | 状态 | 原因 |
|---|---|---|
| 真模型端到端问答 | **NOT RUN** | worktree 无 .env/模型密钥；demo-one-command.sh 以脚本化 stub 应答并明示"没有真的推理"（evidence-frontend.md 已知限制 3） |
| 人工 UI 签核 | **NOT RUN** | verify-delivery.ps1 的 PENDING 4 含 owner:manual-ui 等"仅本人可完成"项，脚本不代签 |
| 外部数据库接入（MySQL/Doris/真实生产库） | **NOT RUN** | D0 范围即 SQLite 合成数据，不引入第二套 SQL 引擎 |
| 前端 npm run build（规范环境） | FAIL（环境性） | 宿主 Temp 下 esbuild 删临时文件 Access denied；TEMP 重定向与 Docker 内构建均成功，代码构建健康（evidence-frontend.md §3/3c） |

## 8. 结论：能宣称什么 / 不能宣称什么

**能宣称**（均有 §1–§6 实跑证据支撑）：

1. 在 **SQLite 合成数据**（retail-demo-v1 等生成器模板，seed 42 确定性）上：ODS→DIM 治理维度与质量阻断、DM 消费视图契约、ChatBI 全部查询入口的 **SQL AST 级 DM 白名单**（表名 ⊆ 已发布 dm_* 视图）、跨视图缺失语义（缺失 ≠ 0）、数据产品发布门禁与视图定义指纹校验，均已实现并通过门禁。
2. 后端全量 **1633 collected / 1631 passed / 2 failed**（2 个失败为既有环境问题）；D0 五文件 **55/55**；计划内分任务门禁 Task1 62 / Task2 69 / Task3 85 / Task4 107 / Task5 子集 37 全部退出码 0。
3. 数据确定性：seed 42 生成库 SHA256 可复现（`be4b77db…`），ADS 与原始事件独立求和逐项一致。

**不能宣称**：

1. **不能宣称真实数据库接入、生产规模、真实数据水位或全平台发布完成**——全部证据止于 SQLite 合成数据；缺数据源水位一律返回 unknown/null。
2. **不能宣称真模型端到端、人工 UI 签核已完成**（§7 NOT RUN）。
3. **不能宣称前端在规范环境构建通过**——规范 `npm run build` 因宿主 Temp 权限失败（环境性，见 §7）。
