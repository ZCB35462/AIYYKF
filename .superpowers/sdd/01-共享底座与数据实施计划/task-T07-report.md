# T07 Report — 结果反馈驱动的经营分析图（真问真查）

## 状态
**success** — 全量 `tests/` 115 passed（任务开始时基线 81，新增 16 项自有测试；另有并行任务落地的 18 项，一并保持绿）。

## 交付物

### 1. `src/aiyykf/analysis/tools.py`
把 `query_metrics` / `list_metrics` 注册为工具，**闭包绑定 ctx**（`ToolRegistry.invoke` 只传 `fn(**args)`）。

- `make_list_metrics_tool(catalog=None)` — 按 topic 匹配指标名/别名/ID。
- `make_query_metrics_tool(ctx=, database_path=, dataset_id=, catalog=None, results=, cache=)` — 核心工具。
- `register_analysis_tools(registry, *, ctx, database_path, dataset_id, catalog=None, ...)` → 返回共享 result store。
- `catalog` 可选（缺省加载 `assets/catalogs/metrics-v1.yaml`），兼容后续调用方不传 catalog。

关键约束落实：
- **缓存 key 绑定 spec/scope/catalog/dataset/tool 版本** — 见 `state.cache_key`。
- **读缓存仍重新授权** — `authorize(ctx.identity, "run_analysis")` 在 cache 查找**之前**执行；cache 不是授权凭证。
- **工具结果不改变授权** — 工具内不写 capabilities；`test_tool_result_does_not_change_authorization` 验证成功查询后身份能力集不变。
- AccessDenied 转成带 `ACCESS_DENIED:` 前缀的 RuntimeError，registry 压平成 TOOL_ERROR 摘要后仍可被图识别为拒绝。

### 2. `src/aiyykf/analysis/state.py`
`AnalysisState` 契约字段：`metric_ids` / `period` / `as_of` / `scope` / `condition_revision` / `result_refs`，外加 `evidence` / `observations` / `messages` / `model_requests` / `ground_retries` 等循环控制字段。

- `cache_key(*, spec, scope, catalog_version, dataset_id, tool_version)` — sha256，五要素任一变动则 key 变。
- `resolve_conditions(user, defaults)` — **用户条件优先于个人默认**；用户值为 `None` 不覆盖默认。
- `bump_condition_revision(state, **conditions)` — 条件变更时递增 revision。

### 3. `src/aiyykf/analysis/graph.py`
`build_analysis_graph(gateway, registry, checkpointer=None)` + 便捷入口 `run_analysis(...)`。基于 LangGraph StateGraph，节点语义：

```
START → select (模型选工具/出结论)
          ├─ 有 tool_calls → act (受控执行) → select   （观察回灌，续查）
          └─ 出结论 → ground (结果反馈校验)
                        ├─ 与证据一致 → finish → END
                        └─ 与证据矛盾 → 回灌校验消息 → select（最多 max_ground_retries=2）
                                          └─ 仍坚持矛盾 → 证据化 fallback 结论 → finish
```

**观察驱动分支（非固定脚本）**：
- `act` 节点把 `ToolObservation.summary` 追加为 `role=tool` 消息回灌模型上下文。
- 从摘要解析 `result_id` → `result_refs`，解析 `totals` → `evidence`。
- `ground` 节点用 `evidence` 跨查询比对趋势（up/down/flat/mixed），若结论与趋势矛盾则拒绝发布。
- 模型可读观察后改口（`test_model_revises_after_result_feedback`）；拒不改口则输出证据化 fallback，**绝不输出「下降已确认」**。

**有界终止**：
| 场景 | 终止态 | 保障 |
|---|---|---|
| 不支持指标 M99 | `budget_exceeded`/`failed` | 受 `max_model_requests_per_turn` 约束 |
| 身份无 `run_analysis` | `denied` | `act` 识别 `ACCESS_DENIED` 摘要即终止 |
| 预算耗尽 | `budget_exceeded` | select 前检查模型请求预算 |
| 错参数（类型/缺时间） | `budget_exceeded`/`failed`，观察记录 `INVALID_ARGS`/`TOOL_ERROR` | 受预算约束 |
| 结论与观察矛盾且拒不修正 | `completed`（fallback 文案） | 最多 `max_ground_retries` 次回灌 |

### 4. `tests/test_analysis_graph.py`（13 项）
- `test_real_toy_query_m01_m02_m03` — 真 toy DB 查数：M01=30000 / M02=10000 / M03=20000（整数分），观察回灌模型上下文。
- `test_observation_growth_must_not_claim_decline` — 观察 0→20000 增长，模型坚持「下降已确认」→ 最终 content **不含**该串。
- `test_model_revises_after_result_feedback` — 模型读观察后改口「增长已确认」，证明观察驱动分支。
- `test_unknown_metric_terminates_bounded` / `test_access_denied_terminates_bounded` / `test_budget_exhausted_terminates` / `test_bad_args_terminate_bounded` / `test_missing_time_rejected_by_tool` — 有界终止矩阵。
- `test_analysis_state_carries_contract_fields` / `test_cache_key_binds_versions` / `test_user_conditions_override_defaults` / `test_tool_result_does_not_change_authorization` / `test_list_metrics_tool_lists_catalog` — 接口约定。

### 5. `tests/test_analysis_resume.py`（3 项，可选交付）
- `test_checkpointer_resumes_same_thread` — MemorySaver 跨 invoke 保留 result_refs。
- `test_cache_read_still_reauthorizes_after_revocation` — 撤权后共享 cache 命中**必须**重新授权并拒绝，旧结果不复用。
- `test_cached_hit_reauthorizes_and_returns_cached_result` — 授权通过时 cache 命中返回缓存结果（`cached=True`）。

## 测试结果
```
115 passed, 2 warnings in 12.73s
```
- 自有新增：`test_analysis_graph.py` 13 + `test_analysis_resume.py` 3 = 16。
- 任务开始基线 81；并行任务期间另有 18 项落地（`test_tool_payload_rows` / `test_comparison` / `test_render` / `test_analysis_projection` / `test_t08_review_fixes` 等），已适配其对 `register_analysis_tools(catalog=可选)` 与 payload 含 `rows` 的期望，全部保持绿。
- 未调用任何真实 API（ScriptedGateway / 直接调工具 fn）。
- 注：并行任务写盘中途曾出现过一次 `test_t08_review_fixes` 4 项瞬时失败（模块半写入状态），其单独跑与随后全量复跑均为绿，与 T07 改动无关。

## 关键实现注意
1. **LangGraph 节点必须至少更新一个 key** — `ground` 无矛盾时不能返回 `{}`，否则 `InvalidUpdateError`。已改为返回 `{"step": state.step + 1}`。
2. **`ToolObservation.summary` 有 500 字符截断** — 带 `rows` 的 payload 会被截断。`_parse_summary` 做了两段式：先 `json.loads`，失败则按字段正则抽取 `result_id`/`status`/`totals`/`period_or_as_of`。`_compact_result` 的 key 顺序刻意把 `result_id`/`status`/`totals` 放前面，保证截断后仍可恢复证据。
3. **AccessDenied 会被 registry 压平成 TOOL_ERROR** — 工具内捕获后重抛 `RuntimeError("ACCESS_DENIED: ...")`，图侧按摘要前缀识别为 `denied` 并立即终止。
4. **`period` 与 `as_of` 互斥、时间必填** 由 `validate_spec` 抛 `ValidationException`，经 registry 变成 `TOOL_ERROR` 观察，模型可据此澄清。

## 遗留 / 风险
- `condition_revision` 目前在 `bump_condition_revision` 中维护，图节点尚未在每次工具调用时自动回写到 state（测试覆盖的是纯函数行为）。若后续要做「条件变更作废旧结果」，需在 `act` 节点接入。
- 趋势判定只比较 `evidence` 序列里共有 metric 的相邻值；跨 metric 量纲混比会得到 `mixed`，此时 `ground` 不拦截（保守放行）。
- `rows` 进 summary 后超 500 字符即丢尾部；若未来要让模型看到完整 rows，需要改 `ToolObservation` 携带结构化 `usage`/`artifact` 载荷，而不是靠 summary 字符串。
