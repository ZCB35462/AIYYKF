# E2E 裁决项 3/4 —— 检查后恢复禁用语义 + 单 ask 双 result_id

- 任务：task-40（master `demos/aiyykf`）
- 日期：2026-11-10
- 范围：产品语义核查 + 最小修复；未改 tests/，未 git commit。

---

## 裁决项 3：「检查后恢复」选中首条记录后 disabled

**结论：诚实禁用（裁决选项 a）——不是产品 bug。** 首条记录是**本地工作台会话快照**（无服务端记录），恢复对它本就不可用；测试侧应改选服务端记录（`th-*`）。

### 证据

1. **DOM（实测运行 human-journey.spec.ts）**：
   `test-results/human-journey-全流程：运营人员使用旅程/error-context.md:25`：
   `14 × locator resolved to <button disabled type="button" title="本地会话无服务端记录，无法恢复">检查后恢复</button>`
   —— 按钮 disabled 且 tooltip 明说原因（5s 内 14 次解析均为同一状态，非"选择后未刷新"的中间态）。
2. **代码（诚实门禁，选择即刷新）**：
   - `HistoryPage.tsx:161-162`：`canRestore = item.id.startsWith("th-") && (!!item.datasetId || item.scene === "knowledge")`；
   - `HistoryPage.tsx:339`：`disabled={!canRestore || restoring}`，`:340-344` tooltip 分情况给出「本地会话无服务端记录，无法恢复」；
   - `HistoryPage.tsx:407-408` + `:500`：`selected = filtered.find(id===selectedId) ?? filtered[0]` → `<Detail item={selected}/>` —— **选中即重渲，不存在"选择后未刷新"**；
   - `HistoryPage.tsx:79-90`：本地会话映射 `convToItem` → `id: c.id`（非 th-）、`datasetId: ""` → 天然不可恢复；
   - `HistoryPage.tsx:107-115`：服务端线程映射 `threadToItem` → `id: "th-"+thread_id`、`datasetId: t.dataset_id`；
   - `HistoryPage.tsx:392-405`：列表按时间倒序，本地快照（会话当下写入）常排在最前 → 测试 `page.locator(".pick-item").first()`（human-journey.spec.ts:128）恰好选中它。
3. **服务端记录确实可恢复**：`GET /api/threads` 实测 50 条，分析线程均带 `dataset_id=human-journey-demo` → 选中任意 `th-*` 记录时 `canRestore=true`、按钮启用、恢复走 `POST /api/threads/{id}/restore`（服务端再校验数据集与权限）。

**产品改动：无**（禁用 + tooltip 已是正确诚实行为）。
**测试侧建议（另一执行者）**：选中服务端记录（如 `.pick-item` 中 `th-` 记录，或按「服务端记录」筛选后再点首条），再断言「检查后恢复」可用并恢复成功。

---

## 裁决项 4：一次 ask 内出现两个 result_id（probe-ask 9 次中 4 次）

**结论：产品 bug（B 类·/ask 内部锚点被扫描结果顶替）——已修复。**
根因：/ask 的答案锚点取 `next(reversed(result_store.values()))`（"最后入库的结果"），而**反向找数/对比类工具会把逐期扫描的中间结果也存进同一 store**（`analysis/tools.py:482` find_metric_periods 逐月 `store[result.result_id] = result`；compare_periods 内部查询同理）。当一次 ask 先查主问题、再用 find/compare 探索时，锚点被**最后一个扫描件**顶替 —— 同一答案浮出两个 result_id：tool 摘要里的主查询结果 vs work_package/facts 的扫描件，违反 C05「同一答案所有块共享 one run_id」。

### 证据（对 /api/analysis/ask 的 11 次实测抓取）

| ask | 主查询 result_id | work_package.run_id | 结果 |
|---|---|---|---|
| 批次2 ASK1 | res-3e8679ee… | res-dbc161f5… | ✗ 双 id（锚点=扫描件） |
| 批次2 ASK2 | res-8666275f… | res-8666275f… | ✓ 单 id（无扫描工具调用） |
| 批次2 ASK3 | res-ac9344e4… | res-73822109… | ✗ 双 id |
| 批次2 ASK4 | res-8364cf21… | res-2081a8c6… | ✗ 双 id |
| 批次1/2 其余 7 次 | 单查询 | 与主查询一致 | ✓ |

- 复现规律与 probe-ask 历史 4/9 完全吻合：**当次 ask 调用了 find_metric_periods/compare_periods 等"会落库中间结果"的工具时必现双 id；纯单查询 ask 恒为单 id。**
- `facts.result_id`/`result_evidence`/DOM `data-run-id` 都由同一锚点派生 —— 锚点错则三处同时串 run（"晚到/缓存串 run"的假象实为锚点漂移）。

### 修复（最小，2 处）

1. `analysis/tools.py`：`make_query_metrics_tool`/`register_analysis_tools` 增 `fact_ids` 通道 —— **只有承载答案事实的主查询**（含缓存命中）登记进 `fact_ids`（扫描件不登记）。
2. `api/analysis.py`（/ask）：答案锚点改为 `answer_fact_ids[-1]`（最后一个事实主查询），`result_evidence`、`_ask_work_package`、执行事件的 run_id 全部共享该锚点（C05 one run_id）；无主查询时保留原回退。

### 验证

- 单测回归：`test_query_tools.py test_analysis_ask_api.py test_m1_cross_dm_plan.py` → **36 passed**。
- **probe-ask 连续 3 轮全绿（每轮 3/3，共 9/9）**，含 `probe ask blocks share one run_id` 断言；修复后未再复现双 id。
  - 轮1：3 passed (28.6s)；轮2：3 passed (24.4s)；轮3：3 passed (27.1s)。

### 附注（契约澄清项）

模型在一次提问内对**不同 spec** 的探索性多查询会留下多个 result_id —— 这是执行溯源（tool_summaries 是过程证据），不是"结果块串 run"。修复后：答案侧（facts/工作包/DOM 标记）严格单锚点；若探针要收紧为"整个 ask 只允许一个 result_id"，属契约进一步收紧（当前 3 轮未再触发）。同 spec 重复查询本就有 result_cache 去重（tools.py），会复用同一 result_id。
