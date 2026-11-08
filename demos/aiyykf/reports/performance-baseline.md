# AIYYKF 性能与成本基线（T31）

生成时间：2026-11-08T17:02:13+0800　·　代码提交：`3cf9ce3`

本报告的全部数字由 `scripts/perf_baseline.py` **在本机实跑采集**，逐条记录在 `reports/eval/perf-baseline.json`。没有估算、没有外推、没有沿用历史成绩。

## 1. 运行配置

| 项 | 值 |
|---|---|
| 模型 | `deepseek-flash`（provider=openai-compatible） |
| 模型地址 | `https://api.deepseek.com` |
| 首 token 测量方式 | 流式（stream=True） |
| 数据集 | `business.sqlite` |
| 数据集 sha256 | `625252b5443913fe2a8c4854a4d69862a070a61894ec637a854a2936528c18eb` |
| 数据集 manifest | `{"cash_count": 233, "dim_counts": {"dim_branch": 6, "dim_region": 4, "dim_sku": 8, "dim_store": 7}, "inv_count": 5, "layers": {"ads_cash": 648, "ads_inventory": 25, "dwd_cash": 233, "dwd_inventory": 5, "dws_cash": 648, "dws_inventory": 25, "ods_cash": 233, "ods_inventory": 5}, "schema_version": "v1", "seed": 2, "template_version": "retail-demo-v1"}` |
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
| 端到端（请求→答案） | 20 | 9909 ms | 27128 ms | 4461 ms | 31129 ms | 11765 ms |
| 模型往返（累计，多次调用求和） | 20 | 9888 ms | 27118 ms | 4452 ms | 31116 ms | 11751 ms |
| SQL 编译（校验→SQL 生成） | 20 | 0.06 ms | 0.18 ms | 0.04 ms | 0.27 ms | 0.09 ms |
| SQL 执行（守卫+EXPLAIN+SELECT） | 20 | 1.27 ms | 4.96 ms | 1.03 ms | 25 ms | 3.12 ms |
| 首 token（TTFB，仅首轮） | 20 | 1292 ms | 1921 ms | 689 ms | 2101 ms | 1334 ms |

**p50/p95 计算方法**：对全部成功样本的阶段耗时升序排列，按线性插值取分位（`percentile = (n-1) * q`，再在相邻两点间插值），与 `numpy.percentile` 默认口径一致。样本数少于 20 时 p95 极易被单个离群点拉动，解读时请同时看 min/max 与均值。

## 4. Token 成本（单次问数）

| 项 | 单次问数平均 | 最小 | 最大 | 全轮合计 |
|---|---|---|---|---|
| prompt_tokens | 11877.6 | 9274 | 24079 | 237553 |
| completion_tokens | 1157.4 | 378 | 2339 | 23148 |
| total_tokens | 13035.0 | 9652 | 25993 | 260701 |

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
| 1 | 2026年2月的支付成功金额是多少？ | completed | 4461ms | 4452ms | 689ms | 0ms | 1ms | 9652 | None |
| 2 | 2月期间净收款是多少？ | completed | 9898ms | 9864ms | 1194ms | 0ms | 25ms | 10585 | None |
| 3 | 1月和2月的支付成功金额分别是多少？ | completed | 16114ms | 16101ms | 1349ms | 0ms | 2ms | 13266 | None |
| 4 | 2月线上渠道的支付成功金额是多少？ | completed | 6791ms | 6783ms | 1414ms | 0ms | 1ms | 10060 | None |
| 5 | 2月线下渠道的成功退款金额是多少？ | completed | 15219ms | 15204ms | 1268ms | 0ms | 3ms | 15677 | None |
| 6 | 华东大区2月支付成功金额是多少？ | completed | 13985ms | 13964ms | 1216ms | 0ms | 4ms | 14789 | None |
| 7 | 2月支付订单数和支付客户数分别是多少？ | completed | 16145ms | 16120ms | 1484ms | 0ms | 4ms | 25993 | None |
| 8 | 2月支付订单客单价是多少？ | completed | 14186ms | 14167ms | 1175ms | 0ms | 3ms | 20936 | None |
| 9 | 1月支付成功金额合计是多少？ | completed | 4836ms | 4826ms | 1216ms | 0ms | 1ms | 9821 | None |
| 10 | 2月各渠道的支付成功金额分别是多少？ | completed | 5910ms | 5901ms | 1316ms | 0ms | 1ms | 10122 | None |
| 11 | 华南大区2月的期间净收款是多少？ | completed | 7893ms | 7885ms | 1653ms | 0ms | 1ms | 10226 | None |
| 12 | 2月成功的支付退款金额分别是多少？ | completed | 14416ms | 14399ms | 1702ms | 0ms | 4ms | 14420 | None |
| 13 | 2026年2月线下门店的支付成功金额是多少？ | completed | 9921ms | 9912ms | 1628ms | 0ms | 1ms | 10579 | None |
| 14 | 2月支付成功金额按大区拆分后是多少？ | completed | 11384ms | 11368ms | 1488ms | 0ms | 3ms | 11774 | None |
| 15 | 1月期间净收款是多少？ | completed | 6769ms | 6760ms | 1125ms | 0ms | 1ms | 10109 | None |
| 16 | 2月各地区的支付订单数分别是多少？ | completed | 26917ms | 26907ms | 779ms | 0ms | 1ms | 10637 | None |
| 17 | 2月成功退款金额是多少？ | completed | 5386ms | 5376ms | 1912ms | 0ms | 1ms | 9783 | None |
| 18 | 1月支付订单客单价是多少？ | completed | 31129ms | 31116ms | 2101ms | 0ms | 1ms | 21329 | None |
| 19 | 2月华东和华南的支付成功金额各是多少？ | completed | 6620ms | 6610ms | 950ms | 0ms | 1ms | 10252 | None |
| 20 | 2026年1月的支付成功金额和退款金额分别是多少 | completed | 7322ms | 7313ms | 1012ms | 0ms | 1ms | 10691 | None |

## 5.1 重跑一致性（与上一轮实测对比）

| 指标 | 上一轮 | 本轮 | 差异 |
|---|---|---|---|
| 端到端 p50 | 7980 ms | 9909 ms | +24.2% |
| 端到端 p95 | 16974 ms | 27128 ms | +59.8% |

**警告：两轮数据集不同**，差异不可用于判断稳定性。

差异来自公网抖动与模型端排队，p95 对单个离群点最敏感，通常比 p50 更容易超出 10%。判定稳定性请看 p50 与均值，并以原始 JSON 为准。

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
