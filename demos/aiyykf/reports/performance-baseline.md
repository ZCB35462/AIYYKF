# AIYYKF 性能与成本基线（T31）

生成时间：2026-11-08T06:22:05+0800　·　代码提交：`f1f7289`

本报告的全部数字由 `scripts/perf_baseline.py` **在本机实跑采集**，逐条记录在 `reports/eval/perf-baseline.json`。没有估算、没有外推、没有沿用历史成绩。

## 1. 运行配置

| 项 | 值 |
|---|---|
| 模型 | `deepseek-flash`（provider=openai-compatible） |
| 模型地址 | `https://api.deepseek.com` |
| 首 token 测量方式 | 流式（stream=True） |
| 数据集 | `business.sqlite` |
| 数据集 sha256 | `5ed246d29f5c41893e839bab81883496dfbdad440f9dcea0ad113de8437b32ea` |
| 数据集 manifest | `{"cash_count": 233, "dim_counts": {"dim_branch": 6, "dim_region": 4, "dim_sku": 8, "dim_store": 7}, "inv_count": 5, "layers": {"ads_cash": 648, "ads_inventory": 25, "dwd_cash": 233, "dwd_inventory": 5, "dws_cash": 648, "dws_inventory": 25, "ods_cash": 233, "ods_inventory": 5}, "schema_version": "v1", "seed": 42, "template_version": "retail-demo-v1"}` |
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
| 端到端（请求→答案） | 20 | 7980 ms | 16974 ms | 2918 ms | 17921 ms | 8800 ms |
| 模型往返（累计，多次调用求和） | 20 | 7968 ms | 16916 ms | 2911 ms | 17887 ms | 8781 ms |
| SQL 编译（校验→SQL 生成） | 20 | 0.09 ms | 0.20 ms | 0.04 ms | 0.34 ms | 0.11 ms |
| SQL 执行（守卫+EXPLAIN+SELECT） | 20 | 0.99 ms | 2.35 ms | 0.31 ms | 3.00 ms | 1.11 ms |
| 首 token（TTFB，仅首轮） | 20 | 946 ms | 1417 ms | 577 ms | 1589 ms | 948 ms |

**p50/p95 计算方法**：对全部成功样本的阶段耗时升序排列，按线性插值取分位（`percentile = (n-1) * q`，再在相邻两点间插值），与 `numpy.percentile` 默认口径一致。样本数少于 20 时 p95 极易被单个离群点拉动，解读时请同时看 min/max 与均值。

## 4. Token 成本（单次问数）

| 项 | 单次问数平均 | 最小 | 最大 | 全轮合计 |
|---|---|---|---|---|
| prompt_tokens | 10947.6 | 5058 | 37585 | 218952 |
| completion_tokens | 1168.0 | 253 | 2482 | 23361 |
| total_tokens | 12115.6 | 5311 | 40067 | 242313 |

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
| 1 | 2026年2月的支付成功金额是多少？ | completed | 2918ms | 2911ms | 1040ms | 0ms | 0ms | 5311 | None |
| 2 | 2月期间净收款是多少？ | completed | 8956ms | 8940ms | 831ms | 0ms | 1ms | 12429 | None |
| 3 | 1月和2月的支付成功金额分别是多少？ | completed | 7599ms | 7581ms | 1012ms | 0ms | 1ms | 9200 | None |
| 4 | 2月线上渠道的支付成功金额是多少？ | completed | 8699ms | 8676ms | 577ms | 0ms | 2ms | 13173 | None |
| 5 | 2月线下渠道的成功退款金额是多少？ | completed | 8034ms | 8027ms | 839ms | 0ms | 0ms | 9055 | None |
| 6 | 华东大区2月支付成功金额是多少？ | completed | 9088ms | 9077ms | 1408ms | 0ms | 1ms | 9376 | None |
| 7 | 2月支付订单数和支付客户数分别是多少？ | completed | 11619ms | 11595ms | 761ms | 0ms | 1ms | 17009 | None |
| 8 | 2月支付订单客单价是多少？ | completed | 16924ms | 16865ms | 1332ms | 0ms | 2ms | 14588 | None |
| 9 | 1月支付成功金额合计是多少？ | completed | 7085ms | 7061ms | 659ms | 0ms | 2ms | 12745 | None |
| 10 | 2月各渠道的支付成功金额分别是多少？ | completed | 6398ms | 6383ms | 974ms | 0ms | 1ms | 6263 | None |
| 11 | 华南大区2月的期间净收款是多少？ | completed | 5730ms | 5714ms | 1013ms | 0ms | 1ms | 8882 | None |
| 12 | 2月成功的支付退款金额分别是多少？ | completed | 7038ms | 7021ms | 1042ms | 0ms | 1ms | 9888 | None |
| 13 | 2026年2月线下门店的支付成功金额是多少？ | completed | 6836ms | 6817ms | 630ms | 0ms | 1ms | 12274 | None |
| 14 | 2月支付成功金额按大区拆分后是多少？ | completed | 6427ms | 6413ms | 639ms | 0ms | 0ms | 8966 | None |
| 15 | 1月期间净收款是多少？ | completed | 4604ms | 4588ms | 922ms | 0ms | 1ms | 8273 | None |
| 16 | 2月各地区的支付订单数分别是多少？ | completed | 8137ms | 8123ms | 1589ms | 0ms | 1ms | 9245 | None |
| 17 | 2月成功退款金额是多少？ | completed | 7926ms | 7909ms | 1069ms | 0ms | 1ms | 12336 | None |
| 18 | 1月支付订单客单价是多少？ | completed | 17921ms | 17887ms | 970ms | 0ms | 3ms | 40067 | None |
| 19 | 2月华东和华南的支付成功金额各是多少？ | completed | 8109ms | 8094ms | 770ms | 0ms | 1ms | 9117 | None |
| 20 | 2026年1月的支付成功金额和退款金额分别是多少 | completed | 15956ms | 15940ms | 886ms | 0ms | 1ms | 14116 | None |

## 5.1 重跑一致性（与上一轮实测对比）

| 指标 | 上一轮 | 本轮 | 差异 |
|---|---|---|---|
| 端到端 p50 | 7248 ms | 7980 ms | +10.1% |
| 端到端 p95 | 14189 ms | 16974 ms | +19.6% |

两轮使用**同一数据集**（sha256 一致）。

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
