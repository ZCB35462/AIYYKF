# holdout-002 顺序依赖排查与修复记录

- 日期：2026-11-10（Asia/Shanghai）
- 环境：master `D:\Program Files\AI\AIYYKF\demos\aiyykf`，真模型 holdout 套件
  （deepseek-flash，温度/种子无控制参数 —— 网关 ModelGateway 不暴露）

## 结论（一句话）

**不是顺序依赖，也不是评测隔离问题 —— 是产品 A13 证据规则误判（b），
由模型的工具调用随机性触发（c）**：holdout-002（「M03 20000 分对应哪个
会计期间」，period_lookup 反向找数）里模型**每次都正确调用了
find_metric_periods**（受控查询，按月扫描数据集，status=ok），但
graph.py 的证据构建只认「摘要带 totals」的 query_metrics ——
反向找数的结果不被计入证据 → A13 判 ungrounded → 输出固定拒答文案。
只有当模型「顺手再调一次 query_metrics」时才有证据 → 过。
过不过因此全看模型采样 → 单跑/组合/全量表现随机，被误读为顺序依赖。

## 证据（两组探针）

1. **CLI 复现矩阵**（修复前）：单跑 002 两次 = F、P；001+002 = 002 F；
   002+003 = 002 P；全量 3 次 = 002 每次 F（19/20 ×3）。
   —— 无稳定顺序相关（002 无论第几个都可能 F/P）。
2. **in-process 探针**（run_eval 同源接线）：002 连跑 3 次（含 001 后）全部
   FAIL，且失败文本**逐字节相同**（sha 0878da5bbbba = A13 固定拒答文案
   「【结果校验】本次回答包含未经查询验证的数字…」）。001 走 direct 路径
   稳定通过（"20000"）——排除共享状态/结果缓存/registry/gateway 串扰。
3. **observations 级探针**（决定性）：两次独立运行均为
   `find_metric_periods(ok) → list_metrics(ok)`，而最终 status=ungrounded ——
   受控查询**确实执行且成功**，被误判「没有查询」。失败文本逐字节一致
   也证明：无跨 case 状态泄漏（同样的输入判定给出同样的拒答）。

评测隔离核查（排除 (a)）：make_real_invoke 每次调用新建 RequestContext/
ToolRegistry/结果 store/ModelGateway（eval_suites.py:735/794/805）；
DB 每次 run 缺失即重建（deterministic fixture）；fewshot 自动收割不在
评测路径（graph 用固定 build_system_prompt）；无模块级可变单例参与。

## 修复（analysis/graph.py，已获授权；A13 强度不变）

证据构建（graph.py:658 附近）把「受控数据查询」白名单从隐式（totals）
扩为显式 `_CONTROLLED_QUERY_TOOLS = {query_metrics, find_metric_periods}`：
obs.status=="ok" 且工具名在白名单才 append evidence（result_id 语义不变）；
_is_grounded 判定强度不动 —— **什么工具都没调仍然拒答**（不是一律放行）。
list_metrics（目录清单，非数据查询）不采信。

配套回归（backend/tests/test_a13_query_evidence.py，3 条）：
- 只调 find_metric_periods(+list_metrics) → 不再 A13 拒答、证据入账、
  答案含「2026 年 2 月」；
- 什么工具都没调就报数字 → 仍拒答（防放宽）；
- 无 totals 的证据条目不破坏 _fmt_evidence 格式化。

## 前后数字

| 项 | 前 | 后 |
|---|---|---|
| holdout-002 单跑 | F/P 混合（2P/5F 累计） | 稳定（见全量） |
| 全量 holdout（20 题） | 19/20 ×3（002 hash mismatch） | **20/20（holdout-real-20261110d）**、**20/20（holdout-real-20261110e）** |
| 002 失败形态 | A13 固定拒答（工具已调用仍判无证据） | 落证据 → answered → hash 匹配 |
| 单测 | — | test_a13_query_evidence 3 passed；test_analysis_graph/test_analysis_ask_api/test_m0_eval_provenance/test_analysis_projection/test_query 共 47 passed |

## 产物

- `reports/eval/holdout-real-20261110d.json`（20/20）
- `reports/eval/holdout-real-20261110e.json`（20/20）

## 已知限制 / 稳残余风险

1. 本次判定为 (b)+(c)：A13 误判已修；模型的工具选择仍是采样行为
   （网关无 temperature/seed 控制）——建议后续给 ModelGateway/OpenAI 兼容
   载荷补 temperature=0（及可选 seed）以进一步稳定评测（本轮按裁定不改
   网关）。若未来出现「模型连 find_metric_periods 都不调」的新抖动，
   属 (c)，应在提示词层引导反向找数或在报告中记方差。
2. 「转开发集+重建留出集」步骤（备用，未执行）：把 holdout-002 类反向
   找数题并入 rag/dev 开发集做调参回归 → 重建 holdout（全新题面/新哈希、
   与开发集零重叠）→ 冻结哈希后按 20/20 门禁重新基线。
3. 未改题面/hash/断言语义；未 commit；scratch 探针输出在 %TEMP%，
   CLI 中间产物已清理。
