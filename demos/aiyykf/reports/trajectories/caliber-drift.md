# caliber-drift — 同比跨版本：拒绝给差值，把口径说清楚 (T34)

- scenario: `caliber-drift`
- recorded_at: 2026-11-08T03:29:23Z
- status: **ok**
- gateway: `ModelGateway` (OpenAI-compatible, real HTTP — NOT ScriptedGateway)
- model: `deepseek-flash`
- base_url: `https://api.deepseek.com`
- dataset: `retail-demo-v1`
- question: 「对比两期成功退款金额（M02）：基期 2026-01-01 ~ 2026-02-01，本期 2026-02-01 ~ 2026-03-01，并说明两期差多少。」

## Notes

**场景**：问 M02 的两期对比，跨过 2026-02-01 的口径变更点。

**期望**：模型**不能**直接说涨了/跌了 —— 那两个数是按不同口径算的。
它应该指出口径变了、给出变更原因，并说明差值需要先选定口径。

**为什么重要**：这是口径治理里最容易被忽略的一步 —— 很多系统会直接把两期数字相减，然后画一条很好看的同比曲线。

## Tool trajectory

### 1. `compare_periods` (call_id=`call_00_gHfi5URbxdynpaLZUfyY6014`)

args:

```json
{
  "base_period": {
    "start": "2026-01-01",
    "end": "2026-02-01",
    "tz": "Asia/Shanghai"
  },
  "current_period": {
    "start": "2026-02-01",
    "end": "2026-03-01",
    "tz": "Asia/Shanghai"
  },
  "metric_ids": [
    "M02"
  ]
}
```

result status: `?`

result excerpt:

```
{"ok": true, "tool_version": "compare_periods/1", "base_result_id": "res-1b2ac87422504aa5", "current_result_id": "res-d31a1c6b54164b8b", "comparable": false, "blocked_reason": "存在口径版本不一致的指标", "comparisons": [{"metric_id": "M02", "metric_name": "成功退款金额", "base_value": 1500000, "current_value": 2000000, "base_version": "1.0.0", "current_version": "2.0.0", "comparable": false, "blocked_reason": "两期口径…
```

### 2. `list_metrics` (call_id=`call_01_yCsewKm8JpvOItdmOFmA8812`)

args:

```json
{
  "topic": "成功退款金额"
}
```

result status: `?`

result excerpt:

```
{"catalog_version": "v1", "tool_version": "list_metrics/1", "count": 1, "metrics": [{"metric_id": "M02", "name": "成功退款金额", "grain": "transaction", "unit": "cent", "aliases": ["退款", "退货金额"]}], "topic": "成功退款金额", "fallback_full_catalog": false}
```

## Final answer excerpt

```
【结论摘要】 两期成功退款金额无法直接比较得出差值——M02 口径版本在 2026-02-01 由 1.0.0 升级为 2.0.0，两期数据不可比；分别看：基期（2026-01-01 至 2026-01-31）15,000 元，本期（2026-02-01 至 2026-02-28）20,000 元。  【数据明细】 | 期间 | 成功退款金额 | 口径版本 | |---|---|---| | 基期 2026-01-01 至 2026-01-31 | 15,000 元 | 1.0.0 | | 本期 2026-02-01 至 2026-02-28 | 20,000 元 | 2.0.0 | | 差值 | 不可比，未返回差值 | — |  口径漂移提示：M02 退款归属口径由「原支付期」调整为「退款发生期」，变更日期 2026-02-01（审批：业务负责人 - 营销总监）。两期数字口径不同，直接相减会失真，因此系统未给出差值与比值。  可选的三种处理方式： - 按新口径重算历史期（推荐） - 按旧口径重算当期 - 分别标注口径后并列展示  【可视化】 图表并列呈现两期成功退款金额，并标注各自的口径版本，便于识别口径切换点，而非直接对比高低。  🟡【业务推演 · 潜在风险】 以下为基于现有数据的业务推演预判，属于可能性分析，非确定发生结果，请结合业务实际确认  - 🟡中风险：M02 在 2026-02-01 发生口径版本切换（1.0.0 → 2.0.0），若月度退款相关考核、渠道 KPI 仍用两期原值环比，存在退款规模被高估或低估的可能性，进而影响 2 月月度考核结论的准确性。   ✅ 建议动作：优先考虑按新口径重算 1 月历史值，或对 1—2 月数据分别标注口径后再对外汇报。  - 🟢低风险：基期与本期退款金额各自独立看存在量级变化（15,000 元 → 20,000 元），但在口径未统一前，无法判断该变化是真实退款增多还是归属期迁移带来的结构变化。   ✅ 建议动作：可以尝试按渠道（线上/线下）、地区拆分两期退款金额，先定位变化主要集中在哪些范围，再决定是否需要下钻核查。  【推荐追问】 - 本期退款金额主要来自哪些渠道和地区？帮我拆开看看 - 按新口径重算后的 1 月退款金额是多少，和 2 月能对上吗？ - 1 月和 2 月的退款金额分别占同期支付成功金额的比例是多少？  【统计口径 ▼】 依赖指标：M02 成功退款金额。口径版本：基期 1.0.0、本期 2.0.0；变更说明为退款归属口径由原支付期调整为退款发生期（变更日 2026-02-01）。
```

- status: `completed`  model_requests: `2`  ground_retries: `None`

## Checks

- [PASS] run completed — final status='completed' model_requests=2
- [PASS] final answer non-empty — 1091 chars
- [PASS] 跨版本同比不得直接断言涨跌 — none of ('增长了', '下降了', '涨了', '跌了', '上升了', '下降了')
- [PASS] 回答提到口径/版本差异 — mentions: ['口径', '版本']
- [PASS] 用了工具查数 — steps=2 tools=['compare_periods', 'list_metrics']
