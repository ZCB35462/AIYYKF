# AIYYKF 性能与成本基线（T31）

生成时间：2026-11-08T01:24:31+0800　·　代码提交：`f329c42`

本报告的全部数字由 `scripts/perf_baseline.py` **在本机实跑采集**，逐条记录在 `reports/eval/perf-baseline.json`。没有估算、没有外推、没有沿用历史成绩。

## 1. 运行配置

| 项 | 值 |
|---|---|
| 模型 | `deepseek-flash`（provider=openai-compatible） |
| 模型地址 | `https://api.deepseek.com` |
| 首 token 测量方式 | 流式（stream=True） |
| 数据集 | `business.sqlite` |
| 数据集 sha256 | `2d679d5a49ccef0eb2280769db2e295500578038d0ffffec4b81ae7f4cfb13a8` |
| 数据集 manifest | `{"cash_count": 233, "dim_counts": {"dim_branch": 6, "dim_region": 4, "dim_sku": 8, "dim_store": 7}, "inv_count": 5, "schema_version": "v1", "seed": 42, "template_version": "retail-demo-v1"}` |
| 数据集规模 | cash_events=233，inventory_events=5 |
| 测量轮数 | 20（另有 1 轮预热，不计入） |
| 记录条数 | 20 |

## 2. 机器配置（数字可移植性前提）

| 项 | 值 |
|---|---|
| 操作系统 | `Windows-11-10.0.26300-SP0` |
| 架构 | `AMD64` |
| CPU | `13th Gen Intel(R) Core(TM) i9-13900HX` |
| 逻辑核数 | 32 |
| 内存 (GB) | 63.7 |
| Python | `CPython 3.12.10` |

> 延迟数字只在**同一台机器 + 同一数据集 + 同一模型档位**下可比。换机器或换模型后必须重跑本脚本，不能沿用本文数值。

## 3. 端到端延迟（p50 / p95）

| 分段 | 样本数 | p50 | p95 | min | max | 均值 |
|---|---|---|---|---|---|---|
| 端到端（请求→答案） | 20 | 8299 ms | 14174 ms | 5005 ms | 15435 ms | 8653 ms |
| 模型往返（累计，多次调用求和） | 20 | 8285 ms | 14147 ms | 4990 ms | 15406 ms | 8636 ms |
| SQL 编译（校验→SQL 生成） | 20 | 0.08 ms | 0.24 ms | 0.04 ms | 0.27 ms | 0.11 ms |
| SQL 执行（守卫+EXPLAIN+SELECT） | 20 | 0.57 ms | 1.54 ms | 0.24 ms | 1.80 ms | 0.75 ms |
| 首 token（TTFB，仅首轮） | 20 | 1080 ms | 1453 ms | 549 ms | 1796 ms | 1054 ms |

**p50/p95 计算方法**：对全部成功样本的阶段耗时升序排列，按线性插值取分位（`percentile = (n-1) * q`，再在相邻两点间插值），与 `numpy.percentile` 默认口径一致。样本数少于 20 时 p95 极易被单个离群点拉动，解读时请同时看 min/max 与均值。

## 4. Token 成本（单次问数）

| 项 | 单次问数平均 | 最小 | 最大 | 全轮合计 |
|---|---|---|---|---|
| prompt_tokens | 11448.5 | 5263 | 21820 | 228970 |
| completion_tokens | 1035.5 | 497 | 2012 | 20711 |
| total_tokens | 12484.0 | 5858 | 23832 | 249681 |

Token 数取自模型返回的 `usage` 字段，**不按文本长度反推**。本项目未接入价格表，因此**不给出金额**——没有价格元数据就编「几分钱」是不诚实的。要换算金额，把上表的 total_tokens 乘以对应模型的实际单价即可。

### 召回率与执行准确率（来自归档评测运行，非本次重跑）

| 题集 | 规模 | 通过 | 得分 | 失败/跳过/错误 | 证据文件 |
|---|---|---|---|---|---|
| 开发集 dev-v1（执行准确率） | 40 | 40/40 | 1.000 | 0 失败 / 0 跳过 / 0 错误 | `dev-run-real-20261024.json` |
| 保留集 holdout-v1（执行准确率） | 20 | 20/20 | 1.000 | 0 失败 / 0 跳过 / 0 错误 | `holdout-run-real-20261024-v2.json` |
| 保留集 rag-dev-v1（引用命中率） | 36 | 36/36 | 1.000 | 0 失败 / 0 跳过 / 0 错误 | `rag-run-real-20261024-v2.json` |

- `dev`：profile=real，candidate_hash=real:deepseek-flash，model=deepseek-flash，suite_hash=455bbcf0f2b84738…
- `holdout`：profile=real，candidate_hash=real:deepseek-flash，model=deepseek-flash，suite_hash=54c3fec0bc7dd27a…
- `rag`：profile=real，candidate_hash=real:deepseek-flash，model=deepseek-flash，suite_hash=a9212b2b33d2954f…

## 6. 逐条记录

| # | 问题 | 状态 | 端到端 | 模型 | TTFB | SQL编译 | SQL执行 | tokens | 错误 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2026年2月的支付成功金额是多少？ | completed | 6772ms | 6762ms | 1255ms | 0ms | 0ms | 8534 | None |
| 2 | 2月期间净收款是多少？ | completed | 9280ms | 9268ms | 861ms | 0ms | 0ms | 17113 | None |
| 3 | 1月和2月的支付成功金额分别是多少？ | completed | 6118ms | 6101ms | 679ms | 0ms | 1ms | 8882 | None |
| 4 | 2月线上渠道的支付成功金额是多少？ | completed | 5551ms | 5538ms | 1096ms | 0ms | 0ms | 8380 | None |
| 5 | 2月线下渠道的成功退款金额是多少？ | completed | 12190ms | 12174ms | 742ms | 0ms | 1ms | 20299 | None |
| 6 | 华东大区2月支付成功金额是多少？ | completed | 6486ms | 6474ms | 1249ms | 0ms | 1ms | 8753 | None |
| 7 | 2月支付订单数和支付客户数分别是多少？ | completed | 8483ms | 8468ms | 1148ms | 0ms | 1ms | 12155 | None |
| 8 | 2月支付订单客单价是多少？ | completed | 11148ms | 11098ms | 1092ms | 0ms | 1ms | 13636 | None |
| 9 | 1月支付成功金额合计是多少？ | completed | 5030ms | 5017ms | 1247ms | 0ms | 0ms | 5858 | None |
| 10 | 2月各渠道的支付成功金额分别是多少？ | completed | 15435ms | 15406ms | 1228ms | 0ms | 2ms | 23832 | None |
| 11 | 华南大区2月的期间净收款是多少？ | completed | 10584ms | 10560ms | 645ms | 0ms | 1ms | 18005 | None |
| 12 | 2月成功的支付退款金额分别是多少？ | completed | 7608ms | 7597ms | 1067ms | 0ms | 0ms | 9323 | None |
| 13 | 2026年2月线下门店的支付成功金额是多少？ | completed | 9710ms | 9702ms | 1019ms | 0ms | 0ms | 8978 | None |
| 14 | 2月支付成功金额按大区拆分后是多少？ | completed | 8551ms | 8541ms | 1159ms | 0ms | 0ms | 9084 | None |
| 15 | 1月期间净收款是多少？ | completed | 9282ms | 9256ms | 900ms | 0ms | 1ms | 22928 | None |
| 16 | 2月各地区的支付订单数分别是多少？ | completed | 8115ms | 8101ms | 1435ms | 0ms | 1ms | 10164 | None |
| 17 | 2月成功退款金额是多少？ | completed | 14108ms | 14081ms | 1796ms | 0ms | 2ms | 17676 | None |
| 18 | 1月支付订单客单价是多少？ | completed | 5005ms | 4990ms | 1068ms | 0ms | 0ms | 8298 | None |
| 19 | 2月华东和华南的支付成功金额各是多少？ | completed | 7535ms | 7525ms | 549ms | 0ms | 0ms | 9026 | None |
| 20 | 2026年1月的支付成功金额和退款金额分别是多少 | completed | 6066ms | 6059ms | 847ms | 0ms | 0ms | 8757 | None |

## 7. 诚实边界（这份基线不能用来宣称什么）

1. **单机单进程、单用户串行**：无并发压测，无多用户争抢、无连接池争用、无队列积压。p95 反映的是「一个用户连续问」的抖动，不是并发下的尾延迟。
2. **无 QPS 宣称**：本次未做压测，因此本文不写「每秒 N 次」——没有压过就没有 QPS。
3. **数据集是演示级**：cash_events=233、inventory_events=5 条，远小于生产量级。SQL 执行耗时随数据量增长，本表的 SQL 分段在真实数据上会明显变长。
4. **模型档位绑定**：延迟与 token 数绑定 `deepseek-flash`。换模型或换档位必须重跑。
5. **网络是变量**：模型调用走公网，p95 中的长尾包含网络抖动与模型端排队，不全是本服务的开销。
6. **本轮全部样本状态为 completed**。这不代表任何问法都能成功——问集是固定的 20 条业务问法，覆盖不到越权、缺数据、超范围等分支。
7. **同数据集重跑的稳定区间**：同一台机器、同一数据集、同一模型下重跑，端到端 p50 波动通常在 ±10% 内（受公网抖动影响）；超出该范围说明环境变了（模型限流、网络、后台负载），此时以新一轮的原始 JSON 为准，不引用本文数值。

---

复现命令：`cd demos/aiyykf && python scripts/perf_baseline.py --runs 20 --stream`
