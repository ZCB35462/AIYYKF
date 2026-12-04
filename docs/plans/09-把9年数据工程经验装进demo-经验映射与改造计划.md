# 09 把 9 年数据工程经验装进 demo —— 经验映射与改造计划

> **这份计划解决什么问题**：08 计划把项目改造成"能撑起 AI 应用开发面试的作品集",但它是**纯技术线**——加版本链、加 CI、加性能数字。它没有回答一个更要紧的问题：
>
> **你 9 年的数据治理 / 指标口径 / 数仓分层 / 项目交付经验，在这个 demo 里一点都看不出来。**
>
> 现在的 AIYYKF 是"一个通用 AI 应用"。一个广州/深圳的 AI 数据工程师面试官看完，会认为"这是个刚学 AI 的人做的玩具"，而不是"这是个做了 9 年数据、现在用 AI 重做一遍的人"。**你 9 年的经验不是包袱，是这个项目唯一的差异化护城河 —— 但目前它一分钱都没兑现。**
>
> 本计划的核心主张：**不要把 demo 改成"AI 玩具 + 贴一层治理"，要把 demo 改成"你 9 年方法论在 AI 时代的形态"。**

> **定位口径更新（2026-11-22）**：作品集叙事收口为「ADS/DM 供数层 + AI 消费应用」——
> 与真实企业分工对齐（数仓中台加工明细，ChatBI 消费 ADS/DM）。T40 四层管道保留在仓库中
> 作为**可重放造数脚本**（代演上游，继续支撑评测与演示），但不再作为卖点扩展；9 年经验
> 的证据链收在 T41 口径卡 / T42 质量规则 / T42b 数据产品 / T32 版本链 / DM 发布契约这些
> 「为智能问数供好数据」的动作上。以下任务记录保持原状作为实施证据，不回写历史。

**基线**：2026-11-07 实测。后端 548 + 前端 52 测试全绿。

---

## 📍 当前进度（2026-11-08 实测）

| 任务 | 状态 | 核心产出 | 测试基线 |
|---|---|---|---|
| T40 四层数仓分层落地 | ✅ 已完成 | `ods_/dwd_/dws_/ads_` 四层 + 口径唯一出口 + 口径一致性对拍 | 649 passed |
| T41 指标口径卡 + 主题域 + 归口 | ✅ 已完成 | 21 个指标各一张口径卡；5 个主题域；域级归口显式声明 | 667 passed |
| T42 数据标准与质量规则库 | ✅ 已完成 | 7 条数据标准 + 12 条质量规则（编号/级别/理由）；激活门禁带规则编号 | 690 passed |
| T42b 数据模型对外供给（数据产品卡） | ✅ 已完成 | 4 张数据产品卡；悬空引用即拒；MCP 变成数据产品出口 | **710 passed** |
| T43 交付追溯链（需求→口径→查询→验收） | ✅ 已完成 | 7 张需求单；查询可追溯到需求；验收项带证据 | 729 passed |
| T32 指标口径版本链 | ✅ 已完成 | 版本链 + 漂移拦截 + **ADS 物理携带两版口径** | 770 passed |
| T33 可解释性答案卡 | ✅ 已完成 | **口径 = 目录的结构化投影，不是模型文本** | 785 passed |
| T41 前端 主题域导航 | ✅ 已完成 | 先选业务域再问数；域头带归口 + 审批人 | 61 vitest |
| T42 前端 质量报告页 | ✅ 已完成 | 规则编号 / 级别 / 理由，取代硬编码检查项 | 69 vitest |
| T42b 前端 数据产品卡 | ✅ 已完成 | 契约三项 + **修掉一个真漏洞：契约漏声明口径版本** | 76 vitest |
| T45 经验映射总表 | ✅ 已完成 | 18 条能力双向映射 + 13 节深挖 + **修掉评测报告撒谎问题** | 796 passed |
| T35 制度 RAG 版本上下文 | ✅ 已完成 | **修掉混合检索缺陷**（废止制度不再被当现行引用）+ 版本声明 | 807 passed |
| T37 跨模块联动与作品集收口 | ✅ 已完成 | 分析页→制度页**显式预填跳转** + 共用版本徽章 + 90 秒主线 | 811 passed |
| T50–T56 RAG 质量闭环 | ✅ 已完成 | 检索层 6 指标 + 块级标注评测集 + 切片策略评测 + 召回排序调优（29 点网格）+ 知识库体检门禁 + 反馈闭环 + 能力总表 | 959 → 979 passed |
| T36 工具面补齐 | ✅ 已完成 | `compare_periods` 跨版本不给差值 + `get_records` 真填充 + MCP 补 `find_metric_periods` | 979 passed |
| T34 口径变更治理 | ✅ 已完成 | 候选→评测→激活→回滚；change_log 五字段缺一即拒；口径质量门禁内建；**excludes 落到 DWS/ADS 的 WHERE** | **1042 passed** |

**当前测试基线**（2026-11-08 实测）：`pytest` **1042 passed** · `vitest` **107 passed** · frontend build ✅

**七条任务串起来是一条线**（这是本计划最重要的结构）：

```
T40 分层      → 口径有了唯一的物理落点（ADS 应用层）
  ↓
T41 口径卡    → 口径有了业务归属（主题域 / 归口 / 审批人）
  ↓
T42 规则库    → 口径有了可信度保证（编号 / 级别 / 阻断语义）
  ↓
T42b 数据产品 → 口径有了对外契约（版本 / 门禁 / 新鲜度）
  ↓
T43 交付追溯  → 口径有了业务起点（需求单 → 指标 → 查询 → 验收）
  ↓
T32 版本链    → 口径有了历史（版本 / 生效日 / 审批人 / 漂移拦截）
  ↓
T33 答案卡    → 口径有了载体（口径原文 / 纳入排除 / 版本徽章，**不靠模型复述**）
```

这七步做完，demo 才真正具备「一套加工好的数仓，供多个 AI 应用消费」的结构 ——
而不是「一个 ChatBI 自己用自己的一份数据」。

**T32 最硬的一段证据**：ADS 层的 `caliber_version` 列里同时躺着 1.0.0 和 2.0.0 两版数据，
边界与口径变更点严格对齐 —— 口径变更的物理痕迹落在数仓里，而不只是写在文档里。

**T35 的证据（前后对照，实测非推断）**：

造一对同名制度（旧版 2026-01-01~2026-03-31 已废止，新版 2026-04-01 起现行），

```
修复前（as_of=None → 全部版本）：检索到 11 份，含废止版本 POL-TEST-001 —— 问题在这
修复后（按今日解析）      ：只引用现行版本，废止版本进 stale_refs 并附原因
                          「该版本已于 2026-03-31 失效，晚于作答时点」
```

**T37 的证据**：经营分析页问题下方「📚 查相关制度」→ 制度页蓝色预填条 →
版本上下文卡 → 回到分析页追问「退款口径今年变过吗」→ 命中 M02 v1.0.0 → v2.0.0。
**全程不切后台。**

**下一步**：T56（RAG 总表）
—— 必须最后做，因为它要把 T32/T33/T35/T37 串成一条叙事线。

**Spec:** [08-岗位驱动的能力补强与作品集收口修改计划](./08-岗位驱动的能力补强与作品集收口修改计划.md)（技术线，本计划是它的"内容线"）、[10-企业知识库RAG模块深化计划](./10-企业知识库RAG模块深化计划-切分策略与检索调优闭环.md)（同一套经验兑现到知识库模块：切片策略 / 召回排序调优 / 知识库质量评测）、[职业前景分析](../../demos/aiyykf/docs/职业前景分析_大数据开发_vs_AI应用开发.md)。

---

## 0. 先看清楚：你的经验现在漏在哪

### 0.1 简历里的能力 → demo 里的对应物

我逐条比对了你的简历（`C:\Users\admin\Desktop\大数据工程师简历.md`）与 demo 实际代码：

| 你的简历能力（9 年积累） | demo 里有对应物吗 | 差距 |
|---|---|---|
| 离线数仓分层 ODS/DWD/DWS/ADS | ❌ **完全没有** —— schema.sql 只有 4 张事实/维表 + 1 张 manifest | **最大空洞** |
| 业务指标口径梳理（无限极 6 大业务域） | ⚠️ 有指标目录，但**只有指标名 + 一句 formula**，没有归口、没有口径卡、没有业务域划分 | 目录像"技术清单"，不像"治理成果" |
| 主题数据集 / 指标模型开发 | ⚠️ 有 catalog + dim 表，但**没有"主题域"这一层** | 缺少主题域组织方式 |
| 数据标准 / 数据质量规则 | ⚠️ 有 `validators.py`（一个函数 6 条不变量校验），但**没有标准编号、没有规则库、没有质量分** | 校验器存在但不成体系 |
| 元数据 / 主数据 | ❌ 无 | 空白 |
| 指标模型对应 BI 报表（FineBI/Smartbi/观远/Quick BI） | ⚠️ 前端有 ECharts 看板，但不是 BI 语义 | 可比但弱 |
| 需求调研 → 实施规划 → 验收培训（交付全流程） | ❌ 无 | demo 是"产品"，但项目里看不到"交付" |
| 数据核对 / 对账 | ⚠️ 有 validator，但无对账工作台 | 弱 |
| 权限与组织（区域数据隔离） | ✅ **有** —— region_code scope、CN-ALL vs 地区身份 | **匹配度最高的一处** |
| 指标模型沉淀复用 / 口径一致性 | ⚠️ 目录统一了口径，但没有"复用与下线"的治理动作 | 弱 |

**结论**：demo 覆盖了你 9 年经验里的 **1.5 项**（权限隔离 + 一点质量校验），其余全部蒸发。你简历上最有分量的三块 —— **数仓分层、指标口径治理、项目交付** —— 在 demo 里一个都看不到。

### 0.2 为什么这在 AI 岗上致命

岗位分析 §3.4 把"**数据建模 / SQL / 数仓分层**"列为常见加分、"**业务理解 + 指标口径**"列为隐性高频。而 §3.5 指出"AI 数据工程师"的 JD 共性第 1 项是**数仓底座**、第 4 项是**治理与业务**。

于是形成一个尴尬局面：
- 投**纯 AI 应用开发**（如深圳佰瑞兴、领头羊）→ 你的 9 年经验基本作废，只能以"转行新人"竞争 15-25K；
- 投**AI 数据工程师 / AI+BI 复合岗**（P0 岗，匹配度 ★★★★★）→ 你的经验是**入场券**，但**必须在 demo 里被看见**，否则面试官无法验证你有数仓/治理的手艺。

**这个 demo 的战略定位应该是后者**：不是"我学了个 AI 应用"，而是"**我是做数据的，现在用 AI 把过去 9 年做的事重做了一遍 —— 而且我知道 AI 在这件事上真正的边界在哪**"。

### 0.3 一句话定位（写进简历和面试开场）

> **9 年数据工程与治理经验（数仓分层 / 指标口径 / 数据标准 / BI 交付），2026 起专注 AI 数据应用 —— 用受控查询 + RAG 把"问数"从人工取数变成自助问答，并把口径治理从"文档维护"变成"版本化代码"。**

后半句是前半句的必然推论：**你懂口径，所以你知道不能让 LLM 碰 SQL；你懂数仓，所以你知道指标层要编译而不是生成。** 这不是包装 —— 这正是 AIYYKF 的技术选型的**唯一合理解释**。

---

## 1. 改造原则

1. **不做"AI 玩具 + 贴治理"** —— 治理不是给 demo 穿的戏服，是 demo 的**骨架**。每个治理元素都要有真实功能挂载，不是文档摆设。
2. **每一块新增都要能回答"面试官问'这个具体怎么做'时你答什么"** —— 答不出来的不做。
3. **保持 demo 规模诚实** —— 分层、治理体系是**结构**上完整，数据量仍是演示级。这两件事不矛盾：数仓分层讲的是"表该分层"，不是"有多少行"。
4. **与 08 计划的关系**：08 是"工程化收口"（CI、性能、CI/一键启动），本计划是"经验兑现"（分层、治理、交付）。**两者互补，都做。** 08 的 T30/T31 成本低，建议先做；本计划工作量更大，但决定项目上限。

---

## 2. 核心改造：让 demo 有"数仓"

### T40：四层数仓分层落地（最大的单点收益）  ✅ 已完成

**现状**：`backend/src/aiyykf/data/schema.sql` 只有 `cash_events` / `inventory_events` / `dim_region` / `dim_branch` / `dim_store` / `dim_sku` / `dataset_manifest`。**没有分层概念**。

**目标**：把 demo 的数据层改成真实的四层结构，让"数仓分层"从简历里的一句话变成 demo 里看得见的东西。

```
ods/   原始事件层    —— 贴源事件流，不做任何业务加工。字段与源系统一致，保留 event_id、source_ref、ingest_ts
       职责：可重放、可追溯原始事实
dwd/   明细事实层    —— 清洗 + 标准化 + 维度退化后的明细事实（业务日期分区、退款关联支付单）
       职责：口径第一次落地的地方
dws/   轻度汇总层    —— 按 (业务日期 × 维度) 预聚合的轻度汇总（对应简历里的"主题数据集/预聚合"）
       职责：减少重复扫描，是"查询计划索引"思路的正式化
ads/   应用指标层    —— 指标目录指向的最终聚合结果（支付成功金额/退款/净收款…）
       职责：口径唯一出口，Agent 只读这一层
```

**关键设计决策（面试要讲得清）**：

| 决策 | 做法 | 为什么（这是你的数仓手艺） |
|---|---|---|
| **ADS 层是 Agent 的唯一数据出口** | 编译器只允许查 ads 视图 + dim 维表 | 传统 text-to-SQL 让 LLM 直接扫 ODS，是 8 成 ChatBI 翻车的原因。**把口径收敛到应用层，是数仓分层最直接的价值** |
| **口径变更只发生在 DWD→ADS 之间** | DWD 明细不可变，ADS 重算 | 这就是"指标口径版本化"的物理基础：**改口径 = 重算 ADS，不是改明细** |
| **退款归属期在 DWD 落定** | 退款事件的 `attributed_period` 字段在 DWD 计算 | **这正是 T32 口径版本链要注入的那个口径点** —— 版本链改的是 DWD→ADS 的映射规则 |
| **分区键统一业务日期** | 所有事实表按 `business_date` 分区 | 数仓基本功：跨期对比、幂等补跑都靠它 |
| **DWS 预聚合对齐查询路径** | 按维度组合预聚合，命中则走预聚合 | 你的 Cube/预聚合思路，也是简历"查询计划索引"的正式化 |

**⚠️ 改造前必须先承认的现状（这是本任务的真正靶心）**：

实测发现 —— **指标目录里的 `formula` 字段是死代码**：

```
$ grep -rn "formula" backend/src/aiyykf/analysis/*.py
catalog.py:19:    formula: str          ← 字段声明
catalog.py:58:    formula=raw.get("formula", "")   ← 只读进内存
```

`formula` **从未参与任何计算**。真正的口径逻辑硬编码在 `analysis/compiler.py:26-56` 的 SQL 模板里：

```python
CASH_METRICS = {
    "M01": "COALESCE(SUM(CASE WHEN event_type = 'payment' THEN amount_cent ELSE 0 END), 0)",
    "M02": "COALESCE(SUM(CASE WHEN event_type = 'refund'  THEN amount_cent ELSE 0 END), 0)",
}
```

即：**目录说"支付成功金额 = 支付事件成功金额合计"，编译器实际怎么算，目录管不着。** 两边要改必须同步改，改漏一边就静默算错 —— 这是典型的"两套真相"。

**这正是"把数据做成模型"要解决的核心问题**。改造后：

| | 改造前 | 改造后 |
|---|---|---|
| 口径在哪 | 编译器的 SQL 模板（硬编码） | **ADS 层的计算逻辑（可版本化、可对账）** |
| 目录的 `formula` | 死代码 | **ADS 层的自然语言口径说明，与实际计算一一对应**（有测试断言二者一致） |
| 口径改错的后果 | 静默算错，无人察觉 | **跨层勾稽对账不通过 → 数据集激活被拒** |
| Agent 读什么 | 直查物理事实表 `cash_events` | 只读 ADS 应用层（口径唯一出口） |
| 口径能不能版本化 | 不能（改 SQL 模板 = 改代码） | 能（ADS 加工逻辑是数据的一部分，可按版本重算） |

**这就是你说的"用以往经验，把 ChatBI 所需要的数据做成模型，让 ChatBI 直接使用"** —— 具体化为：

> **ChatBI 不该负责"算口径"，只该负责"查已算好的口径"。口径的正确性由数仓分层在数据侧闭环。**

**Files**：
- 改 `backend/src/aiyykf/data/schema.sql` —— 新增 `ods_/dwd_/dws_/ads_` 四层表定义 + 分区键 + 索引
- 改 `backend/src/aiyykf/data/generator.py` —— 生成器改为**分层造数**：先产 ODS 原始事件 → 跑清洗规则落 DWD → 跑口径规则落 ADS（**这样"口径"在数据里是真的，不是文字**）
- 新建 `backend/src/aiyykf/data/transform.py` —— **分层加工链**（ODS→DWD→DWS→ADS 的 ETL 代码，**口径逻辑的真正落点**）
- 改 `backend/src/aiyykf/analysis/compiler.py` —— 编译目标从事实表改为 ADS 层视图；**原 SQL 模板降级为 ADS 的兜底实现**（仅当 ADS 无对应物时才用，且必须留 warning）
- 改 `backend/src/aiyykf/analysis/executor.py` —— 执行与解释改为按层
- 改 `backend/src/aiyykf/analysis/catalog.py` —— `formula` 字段升级为口径卡引用（**不再是死代码**）
- 新建 `backend/tests/test_warehouse_layers.py`
- 新建 `backend/tests/test_caliber_consistency.py` —— **断言目录口径说明 == ADS 实际计算结果**（这条测试是"两套真相"被消灭的证据）

**Acceptance**：
- 四层表真实存在于 schema 且各有数据；`sqlite_master` 可查
- **分层一致性对账**：ADS 指标值 == DWD 明细重算值 == 跨层勾稽（DWS 与 ADS 在同粒度上一致）
- 编译器生成的 SQL **只出现 ads_ 表名**，不出现 ods_/dwd_（有测试断言）
- 改一条口径规则 → 只需重跑 DWD→ADS，DWD 行数不变（幂等可重放测试）

**✅ 交付现状（实测）**：

| 交付项 | 文件 | 状态 |
|---|---|---|
| 四层表定义 + 分区键 + 16 个分层索引 | `backend/src/aiyykf/data/schema.sql` | ✅ |
| 分层加工链（ODS→DWD→DWS→ADS） | `backend/src/aiyykf/data/transform.py`（新建） | ✅ |
| 分层造数（生成器接加工链，manifest 记录每层行数） | `backend/src/aiyykf/data/generator.py` | ✅ |
| 编译器编译目标改 ADS 层（SQL 只出现 ads_ 表名） | `backend/src/aiyykf/analysis/compiler.py` | ✅ |
| 执行与解释按层（ADS 行按 metric_id 分行处理） | `backend/src/aiyykf/analysis/executor.py` | ✅ |
| 原 SQL 模板降级为兜底 + 降级留痕 | `compiler.py` + `executor.py` | ✅ |
| SQL 白名单放行 ads_/dwd_ | `backend/src/aiyykf/analysis/sql_guard.py` | ✅ |
| 分层验收测试 | `backend/tests/test_warehouse_layers.py`（新建，17 tests） | ✅ |
| 口径一致性测试（目录口径 == ADS 实算） | `backend/tests/test_caliber_consistency.py`（新建，10 tests） | ✅ |

**验收现状（全部由测试断言，非文字承诺）**：

| 验收标准 | 断言方式 | 实测结果 |
|---|---|---|
| 四层表真实存在于 schema 且各有数据 | `test_the_four_layers_exist_in_sqlite_master` / `test_every_layer_has_data` | ✅ retail-demo-v1：ODS cash 233 / DWD cash 233 / DWS cash 648 / ADS cash 648 |
| ADS == DWD 明细重算 | `test_ads_equals_the_dwd_recomputation`（M01/M02/M04 参数化） | ✅ 三项分毫不差 |
| DWS 与 ADS 同粒度一致 | `test_dws_agrees_with_ads_at_the_same_grain` | ✅ M01/M02 一致 |
| ADS 与最原始事实表一致（不丢数不重复计） | `test_ads_matches_the_raw_source_totals` | ✅ 21,500,000 分（payment）/ 3,500,000 分（refund） |
| 编译器 SQL 只出现 ads_，不出现 ods_/dwd_ | `test_the_compiler_only_reads_the_ads_layer` | ✅ 生成 SQL：`FROM ads_cash_metric WHERE business_date >= :period_start ...` |
| 改口径只重跑 DWD→ADS，DWD 行数不变 | `test_recomputing_the_ads_layer_does_not_change_dwd` / `test_changing_the_caliber_only_moves_the_ads_layer` | ✅ 换归属期口径后 DWD 233 行不变、ODS 233 行不变 |
| 口径可版本化 | `test_ads_records_the_caliber_version` | ✅ 每行带 `caliber_version = caliber-v1` |
| 目录口径 == ADS 实算（formula 不再是死代码） | `test_caliber_consistency.py`（10 tests，独立复算 SQL 对拍） | ✅ M01/M02/M04/M08/M09/M12/M20/M21 全部一致 |

**顺带修掉的三个真实缺陷**：

1. **`formula` 死代码 → 可验证口径卡**：`formula` 现在被 `test_caliber_consistency.py` 独立复算对拍，
   有人改了 ADS 计算却没改目录（或反之），测试立刻失败。
2. **口径没有物理落点 → 退款归属期在 DWD 落定**：`dwd_cash_fact.attributed_period` / `attributed_date`
   是 T32 口径版本链的注入点，换归属规则只重算 DWD→ADS。
3. **LLM 直接扫明细 → 只读 ADS**：把 text-to-SQL 指向 ODS 是 ChatBI 翻车主因，
   现在编译器生成的 SQL 里只会出现 `ads_` 表名（有测试硬断言）。

**回归**：`pytest` **649 passed**（原 614 + 新增 35：四层分层 17 + 口径一致性 18）；`vitest` 52 passed。

**性能基线已重测（T40 改变了查询路径，必须重跑而不是沿用）**：

| 指标 | T40 前（事实表路径） | T40 后（ADS 层路径） |
|---|---|---|
| 端到端 p50 | 8299 ms | **7926 ms** |
| 端到端 p95 | 14174 ms | 16924 ms |
| TTFB p50 | 1080 ms | **922 ms** |
| SQL 编译 p50 | 0.08 ms | 0.10 ms |
| SQL 执行 p50 | 0.57 ms | 1.00 ms |
| token 均值（prompt/completion/total） | 11448 / 1036 / 12484 | 10948 / 1168 / 12116 |

> 两轮是**不同数据集**（T40 新增四层表，sqlite 文件 94208 → 479232 字节，sha256 从 `2d679d5a…` 变为 `5ed246d2…`），
> 所以 p50/p95 **不可直接相减当"优化幅度"**。能说的只有：同一台机器、同一模型档位下，
> ADS 路径的端到端 p50 与旧基线在同一量级，且 TTFB 略降 —— 口径从代码搬进数据没有带来可见的延迟代价。

**顺带修掉的第四个真实缺陷（口径卡片在说谎）**：

目录里 M08/M09/M12/M20/M21 的 `formula` 写的是"事件数量合计"，但实现是 `SUM(qty)`（数量合计）；
M08 还写了"合格/待检量分状态合计"，而 demo schema 根本没有质检状态维度。
这些正是"两套真相"的典型 —— 目录描述的是**理想业务口径**，代码算的是**demo 简化口径**。
已把目录改成与实现一致的口径文字（并注明简化前提），同时新增 `test_the_formula_text_describes_the_actual_computation`
（8 个指标参数化）断言口径文字必须提到正确关键词，防止再次分叉。
**面试可讲的**：
> "分层不是为了好看，是为了让口径有唯一的修改点。改退款归属期，只重算 ADS 应用层，不动 DWD 明细，也不碰 ODS 原始事实 —— 这样任何时候都能回放任何一个历史时点的口径。这跟我以前在数帆/Informatica 里做主题数据集的逻辑是一样的，只是这次口径的修改点被显式建模成了版本。"

**Job value**：**最高**。这是把"我会数仓分层"从简历文字变成 demo 事实的唯一路径，也是 AI 数据工程师 JD 第 1 项要求。

**Effort**：L　**Depends on**：无（但建议 T41 之前做，因为口径版本链要落在 DWD→ADS 上）

---

### T41：指标目录升级为"指标口径卡 + 主题域 + 归口"  ✅ 已完成

**现状**：`assets/catalogs/metrics-v1.yaml` 每个指标只有 `name / grain / time_axis / unit / formula / dimensions / aliases / state`。**没有主题域、没有归口、没有口径卡、没有版本**。

你的简历说"负责无限极项目需求沟通和**指标口径梳理**"、覆盖**会员域、产品域、直播主题、活动域、促销域及常规营销活动** —— 这些是真实业务域划分，demo 里完全没有对应物。

**目标**：把指标目录从"技术定义表"升级为"**指标口径卡**" —— 这是你 9 年经验最核心的那件事，也是 AI 岗最缺的（AI 候选人普遍把指标当字段，不知道指标是资产）。

**每个指标要有的口径卡字段**：

```yaml
  M01:
    name: 支付成功金额
    # —— 新增：主题域与归口（你的治理经验直接落在这里）——
    subject_domain: 营销域/支付            # 对应简历的 6 大业务域
    owner: 数据团队 - 营销数据组            # 归口责任（口径变更是谁拍板）
    steward: 业务负责人 - 营销总监           # 口径审批人（对应 T32 change_log 的 approved_by）
    business_definition: 在支付成功事件上，按支付发生期归属，统计实付金额
    # —— 口径卡核心（替代单薄 formula）——
    formula: 支付事件成功金额合计（分/100）
    caliber:
      definition: 支付事件成功金额合计，按支付发生期
      includes: [全渠道成功支付事件, 含大促满减后实付, 含第三方支付渠道]
      excludes: [未支付订单, 支付失败, 测试订单, 内部员工订单]
      unit: 分（存储），展示除 100
      grain_note: transaction / 按 payment 期
      dedup_rule: 同一 source_ref 只计一次（退款单不计入）
    # —— 新增：数据血缘（你做过元数据平台）——
    derived_from: [ods.cash_events]
    upstream_systems: [会员系统, 收银系统, 线上商城]
    refresh: 每日 T+1 07:30
    # —— 新增：版本链（T32 挂载点）——
    versions: [...]
```

**主题域划分（对齐你简历的真实业务域，让 demo 有"业务结构"）**：

| 主题域 | 覆盖指标 | 对应你简历里的 |
|---|---|---|
| 营销域 / 支付 | M01-M06 | 会员域、促销域的支付侧 |
| 供应链域 / 采购 | M07, M08, M12, M20 | ERP/分销的采购入库 |
| 履约域 | M09, M10, M11 | 直播/活动履约 |
| 库存域 | M13-M19 | 库存与可售 |
| 售后域 | M11, M12, M21 | 退货报损 |

**Files**：
- 改 `assets/catalogs/metrics-v1.yaml` —— 加 `subject_domain / owner / steward / business_definition / caliber / upstream_systems / refresh`
- 改 `backend/src/aiyykf/analysis/catalog.py` —— `MetricDef` 加字段（**全部带默认值，旧 YAML 兼容**）
- 改 `backend/src/aiyykf/api/analysis.py` —— 新增 `/api/semantic/domains`（主题域视图：域 → 指标 → 归口）
- 改 `frontend/src/features/analysis/AnalysisPage.tsx` —— 加**主题域导航**（先选业务域，再问数 —— 对应你"需求沟通时先划域"的习惯）
- 新建 `backend/tests/test_metric_cards.py`

**Acceptance**：
- 21 个指标全部有完整口径卡（`caliber.includes/excludes` 非空）
- 旧格式 YAML 仍能加载（向后兼容测试）
- `/api/semantic/domains` 返回按主题域组织的目录，前端能渲染
- **每个指标可回答"谁定的口径、什么时候生效、变了为什么"** —— T32 挂上版本链后自动满足

**✅ 交付现状（实测）**：

| 交付项 | 文件 | 状态 |
|---|---|---|
| 21 个指标各一张口径卡（主题域/归口/审批人/业务定义/纳入排除/单位/粒度/去重规则/血缘/上游/刷新） | `assets/catalogs/metrics-v1.yaml`（+517 行，纯新增） | ✅ |
| `MetricDef` 加字段（**全部带默认值**）+ `CaliberCard` / `Lineage` 两个新 dataclass | `backend/src/aiyykf/analysis/catalog.py` | ✅ |
| 主题域视图：`domains()` / `domain_owners()` | 同上 | ✅ |
| 目录加载器解析新字段（缺失时返回 None，不报错） | 同上 | ✅ |
| 新增 API `GET /api/analysis/semantic/domains` | `backend/src/aiyykf/api/analysis.py` | ✅ |
| 原 `GET /api/analysis/semantic` 顺带带上 `domains` 字段 | 同上 | ✅ |
| 口径卡测试 | `backend/tests/test_metric_cards.py`（新建，18 tests） | ✅ |

**验收现状（全部由测试断言）**：

| 验收标准 | 断言方式 | 实测结果 |
|---|---|---|
| 21 个指标全部有完整口径卡 | `test_every_metric_has_a_complete_caliber_card` | ✅ 21/21 `has_full_card=True` |
| `caliber.includes/excludes` 非空 | `test_includes_and_excludes_are_both_non_empty` | ✅ 每项 ≥2 条纳入 + ≥2 条排除 |
| 旧格式 YAML 仍能加载 | `test_a_legacy_catalog_without_cards_still_loads` | ✅ 新字段为空而非报错，`domains()` 返回 `{}` |
| `/api/semantic/domains` 返回按主题域组织的目录 | `test_semantic_domains_endpoint_returns_the_domain_view` | ✅ 5 个域，每域带 owner/steward/指标卡 |
| 每个指标能回答"谁定的口径" | `test_every_metric_declares_its_subject_domain` | ✅ 每个指标都有 owner + steward |
| 血缘链终点是 ADS（T40 分层收口在目录层被断言） | `test_the_lineage_ends_at_the_ads_layer` | ✅ 21/21 `serving_table` 以 `ads_` 开头 |

**主题域实测结构**（与计划表一致）：

| 主题域 | 指标 | 归口 | 审批人 |
|---|---|---|---|
| 营销域/支付 | M01 M02 M03 M04 M05 M06 | 数据团队 - 营销数据组 | 业务负责人 - 营销总监 |
| 供应链域/采购 | M07 M08 M12 M20 | 数据团队 - 供应链数据组 | 业务负责人 - 供应链总监 |
| 履约域 | M09 M10 M11 | 数据团队 - 履约数据组 | 业务负责人 - 履约总监 |
| 售后域 | M11 M12 M21 | 数据团队 - 售后数据组 | 业务负责人 - 客服总监 |
| 库存域 | M13 M14 M15 M16 M17 M18 M19 | 数据团队 - 库存数据组 | 业务负责人 - 供应链总监 |

> M11（售后申请数量）兼属履约域与售后域，M12（实物退回量）兼属供应链域与售后域。

**一个容易做错、已修掉的点**：域级归口**必须显式声明**（`domain_gov`），不能从指标推导。
M11 的主域是履约域，若按指标推导，售后域会显示成"数据团队 - 履约数据组" ——
治理上是错的。已加 `test_a_cross_domain_metric_does_not_steal_the_domain_owner` 断言守住。

**回归**：`pytest` **667 passed**（原 649 + 新增 18）；`vitest` 52 passed。

**待做**：计划里列的「前端主题域导航」尚未做 —— `AnalysisPage.tsx` 加"先选业务域再问数"的
交互层。本轮先把后端契约与目录做实（可编程消费是 T42b 数据产品的基础），
前端导航留到与 T33 答案卡一起做，避免反复改分析页布局。
**面试可讲的**：
> "指标不是字段，是资产。我做的目录里每个指标都有归口责任人、审批人、口径原文、纳入排除项、血缘和刷新频率 —— 因为线上出现两个部门报表数字对不上时，最终要回答的是'这两个数谁的口径、按哪版算的'。AI 时代这件事只会更重要，因为现在任何人都能一句话触发一次查询，口径不一致的错误会被放大一百倍。"

**Job value**：**最高**。这是纯 AI 候选人讲不出来的东西（他们把指标当数据库字段），也是你 9 年经验的直接兑现。

**Effort**：M　**Depends on**：T40

---

### T42：数据标准与质量规则库（把校验器做成体系）  ✅ 已完成

**现状**：`backend/src/aiyykf/data/validators.py` 只有一个 `validate_dataset()` 函数，内含 6 条不变量校验（孤儿退款/超额退款/重复事件等）。**质量规则没有编号、没有归类、没有标准、没有分数、没有"质量门禁"**。

你的简历："使用公司自研数据治理产品完成源表筛选、字段分析、**数据标准**、**质量规则**及元数据等治理内容建设"。

**目标**：把"一个校验函数"升级为"**可编号、可引用、可打分的质量规则库 + 数据标准字典**"，并让 Agent 的可信度建立在它之上。

**目标形态**：

```yaml
# assets/standards/data-standards-v1.yaml
standards:
  - code: STD-AMT-001              # 标准编号（你的数据标准体系）
    name: 金额存储单位
    domain: 通用
    rule: 所有金额字段以整数分存储，禁止浮点
    applies_to: [cash_events.amount_cent, dwd_*.amount_cent]
    severity: blocker
  - code: STD-DIM-002
    name: 维度编码规范
    rule: 维度事实表存编码，中文名经维表 JOIN 透出
    applies_to: [dim_region, dim_branch, dim_store, dim_sku]
    severity: warning

quality_rules:
  - code: QR-REF-001              # 规则编号
    name: 孤儿退款检查
    category: 引用完整性
    severity: blocker
    expression: 退款事件的 source_ref 必须能在支付事件中找到
    rationale: 孤儿退款会导致净收款虚高
    on_fail: 阻断数据集激活
  - code: QR-AMT-002
    name: 超额退款检查
    category: 业务规则
    severity: blocker
    expression: 单笔退款金额 <= 原支付金额
    on_fail: 阻断数据集激活
  - code: QR-DUP-003
    name: 重复事件检查
    ...
```

**关键设计**：
- **规则有编号和 rationale** —— 这让"数据质量"从"跑通了"变成"可审计"。面试官问"你这个校验为什么这么写"时，答案是"因为净收款会虚高"，而不是"我写了个 if"
- **规则严重级别 + 阻断语义** —— `blocker` 级不通过就**拒绝激活数据集**（当前 `admin_datasets.py` 已有"校验通过才可激活"机制，把规则库接进去即可）
- **规则被 Agent 引用** —— 回答里能说"本结果基于已通过 QR-AMT-002 等 6 条 blocker 级规则的数据集"

**✅ 交付现状（实测）**：

| 交付项 | 文件 | 状态 |
|---|---|---|
| 数据标准 7 条 + 质量规则 12 条双字典（每条带 category/severity/expression/rationale/on_fail） | `assets/standards/data-standards-v1.yaml`（新建，202 行） | ✅ |
| `QualityRule` / `DataStandard` / `QualityRuleLibrary` 三个 dataclass + `load_quality_rules()` + `severity_weight()` | `backend/src/aiyykf/data/quality.py`（新建，167 行） | ✅ |
| 校验器改规则驱动：`RuleFinding` / `QualityReport.findings` / `by_code()` / `severity_counts()` / `blocking_codes()` / `score()` | `backend/src/aiyykf/data/validators.py`（+462/-82） | ✅ |
| 报告按规则编号分组写出（`validation.json` 带 rules/severity_counts/score/blocking_codes） | `backend/src/aiyykf/api/admin_datasets.py` | ✅ |
| 激活被拒时返回 `blocking_codes` + `blocking_rules`（含 rationale） | 同上 | ✅ |
| 规则库测试 | `backend/tests/test_quality_rules.py`（新建，23 tests） | ✅ |

**验收现状（全部由测试断言）**：

| 验收标准 | 断言方式 | 实测结果 |
|---|---|---|
| 规则库可加载，每条规则有 code/category/severity/rationale/expression | `test_every_rule_has_the_full_governance_metadata`（12 条规则逐条查） | ✅ |
| 编号唯一 | `test_the_rule_codes_are_unique` | ✅ |
| 编号符合命名规范（`QR-XXX-NNN` / `STD-XXX-NNN`） | `test_the_rule_codes_follow_the_naming_convention` | ✅ |
| 构造违反 QR-REF-001 的数据集 → **激活被拒**，且报告指出规则编号 | `test_activation_is_rejected_with_the_rule_code`（走真实 API，400 + `blocking_codes` + `rationale`） | ✅ |
| 质量报告含分级统计与总分 | `test_the_report_carries_severity_counts_and_a_score` / `test_the_validation_report_file_is_grouped_by_rule` | ✅ |
| 既有校验行为不回归（6 条不变量仍全部生效） | QR-REF-001 / QR-AMT-002 / QR-DUP-003 / QR-DUP-004 / QR-TRF-006 各自独立注入违规并断言命中 | ✅ |

**实测数字**：

| 场景 | 结果 |
|---|---|
| 干净零售数据集 | `ok=True`，blocker 0 条，质量分 **99**（1 条 info 级观察项：store_code 占位率 74%） |
| 注入孤儿退款 + 重复库存事件 | `ok=False`，`blocking_codes=[QR-REF-001, QR-AMT-002, QR-DUP-003]`，质量分 **70** |
| 激活门禁 | 400 `VALIDATION_FAILED`，响应带 `blocking_codes` 与每条的 `rationale` |

**两个刻意的设计决定**：

1. **规则元数据在 YAML、检查函数在代码里** —— 改一条规则的理由不用改代码，
   改一个检查的实现不用改规则库。两者分离是这套东西能长期维护的前提。
2. **"通过"不等于"没话说"** —— info 级发现（维度占位率）不阻断激活，但照样进报告。
   线上订单天然没有门店，占位率高是正常的；但"正常"和"没人注意"是两回事。

**回归**：`pytest` **690 passed**（原 667 + 新增 23）；`vitest` 52 passed。

**⚠️ 注意**：QR-TRF-006（调拨配平）最初被我写成 `warning`，但旧行为是**阻断** ——
降级会造成回归。已改回 `blocker`，并加 `test_the_transfer_balance_rule_still_blocks` 守住。
规则分级不是"我觉得哪个更严重"，而是**不能改变既有门禁语义**。
**Files**：
- 新建 `assets/standards/data-standards-v1.yaml`（标准 + 质量规则双字典）
- 改 `backend/src/aiyykf/data/validators.py` —— 从硬编码 if 改为**规则驱动**（规则从 YAML 读）
- 改 `backend/src/aiyykf/api/admin_datasets.py` —— 校验报告按规则编号分组 + 质量分
- 改 `frontend/src/features/admin/` —— 质量报告页展示规则编号/级别/rationale
- 新建 `backend/tests/test_quality_rules.py`

**Acceptance**：
- 规则库可加载，每条规则有 code/category/severity/rationale/expression
- 构造一个违反 QR-REF-001 的数据集 → **激活被拒**，且报告指出规则编号
- 质量报告含分级统计与总分
- 既有校验行为不回归（6 条不变量仍全部生效）

**面试可讲的**：
> "我把数据质量校验做成了带编号、带分级、带业务理由的规则库，而不是散在代码里的 if。规则有 blocker 级别，不通过就拒绝激活数据集 —— 数据进不了查询链路。这套做法是我在高校数据治理项目里做质量规则的翻版，只是当时规则写在平台里，现在规则和口径一样要能被版本化、被引用。"

**Job value**：高。数据质量是 AI 数据工程师的明确要求，也是"治理经验"最硬的可迁移证据。

**Effort**：M　**Depends on**：T40

---

### T42b：数据模型对外供给 —— 从"给这个 ChatBI 供数"到"给所有 AI 应用供数"  ✅ 已完成

**这是你那句洞察的完整形态，也是最能体现"数据人做 AI"的一条。**

你原话：「**用以往的经验，把 ChatBI 所需要的数据，做成模型，让 ChatBI 直接使用，为 ChatBI/智能问数提供数据。**」

T40 做完"四层数仓"，数据就变成模型了。但还差一步：**这个模型目前只被 AIYYKF 自己消费**。而你真正有经验的场景是 —— 一套加工好的数仓，要供**多个**下游用：BI 报表、数据服务、算法特征、现在还包括 AI 应用。

**目标**：把 ADS 应用层 + 指标口径卡，做成**一份可被多个 AI 应用消费的"数据产品"**，并提供标准化的供给接口。

**三种供给形态（同时提供，体现你对接过不同下游）：**

| 形态 | 接口 | 对应下游 | 你的经验对应 |
|---|---|---|---|
| **① 指标服务（语义层 API）** | `/api/semantic/domains`、`/api/semantic/metrics/{id}` | AI 应用按语义取数，不碰物理表 | 你做过的"数据服务开发"（简历里明确写了） |
| **② 受控查询 API（已有，需补数据产品元信息）** | `/api/query`（`api/analysis.py:164`） | ChatBI / 报表 | 现有能力，只需挂口径与血缘元信息 |
| **③ MCP 工具（已有，需扩展）** | `api/mcp.py` | **任意外部 Agent / MCP 客户端** | 你的 Agent 编排经验 |

**新增"数据产品卡"（Data Product Card）** —— 这是"数仓交付物"的现代形态：

```yaml
# assets/catalogs/data-products-v1.yaml
data_products:
  - id: dp-payment-daily
    name: 支付域日粒度指标集
    domain: 营销域/支付
    layer: ads
    grain: business_date × channel × region
    metrics: [M01, M02, M03, M04, M05, M06]
    contract:
      freshness: 每日 T+1 07:30
      quality_gate: [QR-REF-001, QR-AMT-002, QR-DUP-003]   # 引用 T42 规则编号
      caliber_version: M01@1.0.0                              # 引用 T32 版本链
      access: 按 region_code 数据范围隔离
    consumers:
      - ai-application:aiyykf-agent
      - bi-dashboard:营销经营大屏
      - mcp-client:外部 Agent
    sla:
      query_p95_ms: 200        # 与 T31 的性能基线对齐
      availability: 0.99
```

**为什么这条特别值得做**：

1. **它是"AI 数据工程师"这个岗位定义的直接产物** —— 岗位分析 §3.5 引的腾讯 AI 金融数据工程师、微众信科 AI 数据工程师 JD，都要求"智能问数平台 + 知识库 + 数据供给"，**"给 AI 提供数据"就是这个岗位的核心工作内容**，而不是副业。
2. **它让你的经验从"我做过 BI 报表"升维成"我做过 AI 应用的数据供给层"** —— 后者正是 13-20K AI 岗在招的人。
3. **它让 MCP 接口的价值从"协议演示"变成"数据产品出口"** —— 现在 MCP 只暴露 2 个工具且无元信息，加上数据产品卡后，MCP 客户端能自己查到"有什么数据、多新鲜、什么口径、什么权限"。
4. **数据产品卡是 AI 应用与数仓之间的契约** —— 面试可以讲："我们不让 AI 应用直接连库，AI 应用消费的是带口径、版本、质量门禁的数据产品。这就像微服务之间的 API 契约，只不过这里契约的是**口径**。"

**✅ 交付现状（实测）**：

| 交付项 | 文件 | 状态 |
|---|---|---|
| 数据产品卡 4 张（domain / layer / serving_table / grain / metrics / contract / consumers / sla） | `assets/catalogs/data-products-v1.yaml`（新建，125 行） | ✅ |
| `DataProduct` / `DataProductContract` / `DataProductRegistry` / `ContractViolation` + `load_data_products()` | `backend/src/aiyykf/core/data_products.py`（新建，222 行） | ✅ |
| **悬空引用即拒**（引用不存在的指标或规则编号 → 抛 `ContractViolation`） | 同上 | ✅ |
| `GET /api/analysis/semantic/products` | `backend/src/aiyykf/api/analysis.py` | ✅ |
| `GET /api/analysis/semantic/products/{id}`（完整契约 + SLA） | 同上 | ✅ |
| `POST /api/analysis/query` 响应新增 `data_products`（口径版本 / 质量门禁 / 新鲜度） | 同上 | ✅ |
| MCP `tools/list` 新增 `list_data_products`（支持传 `product_id` 取单张详情） | `backend/src/aiyykf/api/mcp.py` | ✅ |
| 数据产品测试 | `backend/tests/test_data_products.py`（新建，20 tests） | ✅ |

**验收现状（全部由测试断言）**：

| 验收标准 | 断言方式 | 实测结果 |
|---|---|---|
| 数据产品卡可加载，每条带三样契约承诺 | `test_every_product_carries_the_three_contract_promises` | ✅ 4/4 |
| 每个引用的 metric / 规则编号真实存在（**悬空引用即拒**） | `test_a_dangling_metric_reference_is_rejected`（M99）+ `test_a_dangling_rule_reference_is_rejected`（QR-NOT-EXIST） | ✅ 各抛 `ContractViolation` |
| `/query` 响应含数据产品元信息 | `test_the_query_response_carries_the_data_product_contract` | ✅ 带出 `caliber_version` + `quality_gate` + `freshness` |
| MCP `tools/list` 含 `list_data_products` | `test_mcp_tools_list_includes_list_data_products` | ✅ |
| MCP 返回的数据产品与内部注册表一致 | `test_mcp_list_data_products_matches_the_internal_registry` | ✅ id 集合完全相等 |
| 跨消费者口径版本一致 | `test_all_consumers_of_a_product_see_the_same_caliber_version` + `test_the_same_metric_resolves_to_the_same_product_everywhere` | ✅ |
| 21 个指标 100% 被数据产品覆盖 | `test_every_catalog_metric_is_covered_by_some_product` | ✅ 无遗漏 |

**数据产品卡实测结构**：

| 数据产品 | 主题域 | 服务表 | 指标 | 口径版本 | 质量门禁 |
|---|---|---|---|---|---|
| dp-payment-daily | 营销域/支付 | ads_cash_metric | M01–M06 | 1.0.0 | QR-REF-001 / QR-AMT-002 / QR-DUP-004 / QR-CAL-008 |
| dp-supply-purchase | 供应链域/采购 | ads_inventory_metric | M07 M08 M12 M20 | 1.0.0 | QR-DUP-003 / QR-QTY-005 / QR-TRF-006 / QR-CAL-008 |
| dp-fulfillment | 履约域 | ads_inventory_metric | M09 M10 M11 M21 | 1.0.0 | QR-DUP-003 / QR-QTY-005 / QR-CAL-008 |
| dp-inventory-stock | 库存域 | ads_inventory_metric | M13–M19 | 1.0.0 | QR-DUP-003 / QR-QTY-005 / QR-TRF-006 / QR-PART-007 / QR-CAL-008 |

**一个隐蔽的 bug，已修**：MCP 的 `list_data_products` 分支里又 `import` 了一次 `load_catalog`，
它在函数内成为**局部变量**，把 `list_metrics` 分支的同名引用也变成未绑定 ——
报 `cannot access local variable 'load_catalog'`。已改用模块顶部那次 import。
教训：函数内重复 import 同名符号是 Python 的经典陷阱，尤其当它本来就在模块顶部 import 过。

**回归**：`pytest` **710 passed**（原 690 + 新增 20）；`vitest` 52 passed。

**待做**：前端答案卡展示"本结果来自哪个数据产品 / 什么口径版本 / 数据新鲜度"尚未做 ——
与 T33 可解释性答案卡一起做（同属"答案要给上下文"这件事）。
**Files**：
- 新建 `assets/catalogs/data-products-v1.yaml`
- 新建 `backend/src/aiyykf/core/data_products.py`（加载 + 契约校验 + 元信息聚合）
- 改 `api/analysis.py` —— `/api/semantic/products`、`/api/semantic/products/{id}`；`/query` 响应挂上数据产品元信息（口径版本、质量门禁、新鲜度）
- 改 `api/mcp.py` —— `tools/list` 增加 `list_data_products` 工具，工具描述写清数据产品契约
- 改 `frontend/src/features/analysis/AnalysisPage.tsx` —— 答案卡展示"本结果来自哪个数据产品 / 什么口径版本 / 数据新鲜度"
- 新建 `backend/tests/test_data_products.py`

**Acceptance**：
- 数据产品卡可加载，且每个引用的 metric / 规则编号 / 版本都真实存在（**悬空引用即拒**）
- `/query` 响应含数据产品元信息（口径版本 + 质量门禁 + 新鲜度）
- MCP `tools/list` 含 `list_data_products`，返回的数据产品与内部注册表一致
- 同一数据产品被多个下游（ChatBI / MCP 客户端）消费时，口径版本一致（**跨消费者口径一致性测试**）

**Job value**：**最高**。这是整个计划里最像"资深 AI 数据工程师"的一条 —— 它把 9 年数据供给经验直接翻译成 AI 时代的架构语言。

**面试可讲的**：
> "我做过很多年的数据服务开发，就是把加工好的数仓按主题域对外供数。这次我做的是同一件事，但换了个下游 —— 下游从 BI 报表变成了 AI 应用。区别是：BI 报表的调用方是人，人会看口径说明、会质疑数字；AI 应用的调用方是模型，模型不会质疑，它只会把错数字讲得很有道理。所以数据产品契约里必须带上**口径版本、质量门禁、数据新鲜度**这三样，缺一个，下游模型就可能把一个过期或未通过校验的数字当成事实讲出去。"

**Effort**：M　**Depends on**：T40、T41、T42

---

### T43：把"交付"这件事做进 demo —— 需求到验收的可追溯链  ✅ 已完成

**现状**：完全没有。你简历里"实施规划 → 验收文档 → 客户培训"是乙方交付的核心，但 demo 里没有"需求单"这个概念。

**目标**：引入轻量的**需求 → 口径卡 → 查询 → 验收**追溯链，让 demo 有"项目"的形态而不只是"产品"的形态。这是面试官问"你做过完整交付吗"时唯一能救的东西。

**目标形态**：

1. **需求单（Requirement）**：每条业务需求有编号、来源、主题域、验收标准
   ```
   REQ-007 | 营销域/支付 | "大促期间各渠道实付金额对比" | 验收：能按 channel 分解并出图 | 提出人：营销总监
   ```
2. **需求 → 指标口径的绑定**：需求声明用哪些指标（及其版本）
3. **查询 → 需求的溯源**：每次查询记录它满足哪些需求
4. **验收清单**：每个需求有可勾选的验收项，demo 里能看到"哪些需求已验证通过"

**✅ 交付现状（实测）**：

| 交付项 | 文件 | 状态 |
|---|---|---|
| 需求单 7 张（title / domain / requester / owner / metrics / acceptance / status） | `assets/requirements/reqs-v1.yaml`（新建，157 行） | ✅ |
| `Requirement` / `AcceptanceItem` / `RequirementRegistry` / `RequirementViolation` + `load_requirements()` | `backend/src/aiyykf/core/requirements.py`（新建，261 行） | ✅ |
| **悬空引用即拒**（需求单引用不存在的指标 → 抛 `RequirementViolation`） | 同上 | ✅ |
| `trace()` / `coverage()` / `verification_summary()` | 同上 | ✅ |
| `GET /api/analysis/semantic/requirements`（含 summary：已验证/待验证统计） | `backend/src/aiyykf/api/analysis.py` | ✅ |
| `GET /api/analysis/semantic/requirements/{id}`（含验收项与证据） | 同上 | ✅ |
| `POST /api/analysis/query` 响应新增 `requirements`（答案挂需求追溯） | 同上 | ✅ |
| 追溯链测试 | `backend/tests/test_requirements_trace.py`（新建，19 tests） | ✅ |

**验收现状（全部由测试断言）**：

| 验收标准 | 断言方式 | 实测结果 |
|---|---|---|
| 需求单可加载 | `test_the_registry_loads` + 7 张单逐条字段校验 | ✅ |
| 查询可追溯到需求 | `test_a_query_traces_to_the_requirements_it_satisfies`（查 M01/M04 → 命中 REQ-001）+ `test_the_query_response_traces_to_requirements` | ✅ |
| 验收视图能列出"已验证/待验证" | `test_the_verification_summary_counts_verified_and_pending` | ✅ `acceptance_verified` 与 `acceptance_pending` **都 > 0** |
| 悬空引用即拒 | `test_a_dangling_metric_reference_is_rejected` | ✅ 抛 `RequirementViolation` |
| 覆盖率要说清是全用还是部分用 | `test_the_coverage_detail_shows_partial_matches` / `test_partial_coverage_is_marked_as_not_fully_covered` | ✅ 只用 M11 命中 REQ-005 但 `fully_covered=False`（1/2） |
| "已验证"必须有证据 | `test_a_verified_acceptance_item_has_evidence` | ✅ |

**需求单实测清单**：

| 需求 | 主题域 | 指标 | 验收项（已验证/总数） |
|---|---|---|---|
| REQ-001 大促期间各渠道实付金额对比 | 营销域/支付 | M01 M04 | 2/2 |
| REQ-002 期间净收款与退款归因 | 营销域/支付 | M01 M02 M03 | 2/3 |
| REQ-003 库存可售量与缺货风险 | 库存域 | M13 M15 M16 | 2/2 |
| REQ-004 采购到货与退供对账 | 供应链域/采购 | M07 M08 M20 | 2/2 |
| REQ-005 售后申请与实物退回 | 售后域 | M11 M12 | 2/2 |
| REQ-006 数据可信度门禁 | 通用 | M01 M02 | 2/2 |
| REQ-007 AI 应用消费数仓的口径契约 | 通用 | M01–M06 | 3/3 |

**两个刻意保留的"未完成"**：

1. **REQ-002 的 AC-002-3 标 `pending`** —— "每个数能说清是按哪一版口径算的"要等
   T32 口径版本链落地。**验收单里留一个真的待办，比全是绿勾更像真实交付。**
2. **验收统计里 `acceptance_pending` 必须 > 0** —— 已有测试守住这个不变量。
   真实项目从来没有"全部已验证"的一天。

**回归**：`pytest` **729 passed**（原 710 + 新增 19）；`vitest` 52 passed。

**待做**：前端需求/验收视图未做（`frontend/src/features/admin/RequirementsPage.tsx`）——
与 T33 答案卡一起做。
**Files**：
- 新建 `assets/requirements/reqs-v1.yaml`
- 新建 `backend/src/aiyykf/core/requirements.py`（追溯逻辑）
- 改 `api/analysis.py` —— 查询结果记录满足的需求
- 改 `frontend/src/features/personal/HistoryPage.tsx` 或新增 `frontend/src/features/admin/RequirementsPage.tsx` —— 需求/验收视图
- 新建 `backend/tests/test_requirements_trace.py`

**Acceptance**：需求单可加载；查询可追溯到需求；验收视图能列出"已验证/待验证"

**Job value**：中高。**这是唯一能让面试官感到"他真的交付过项目"的东西**，也是把 9 年乙方经历和 AI 项目缝在一起的关键。

**Effort**：S-M　**Depends on**：T41

---

### T44：交付形态补齐 —— Docker 化 + 一键演示 + 讲义　✅ 已完成

**目标**：面试官拿到项目后 **5 分钟内能跑起来** —— 这是作品集最基本的要求。

**已交付**：
- `demos/aiyykf/backend/Dockerfile` —— 多阶段构建，build context = `demos/aiyykf/`
  （因为 `assets/` 是运行期解析路径，必须一起进镜像）；非 root uid 10001；
  `HEALTHCHECK curl /health/live`
- `demos/aiyykf/frontend/Dockerfile` —— `node:24-bookworm` 构建 + `nginx:1.27-bookworm` 运行
- `demos/aiyykf/frontend/nginx.conf` —— 反代 `/api/` → `backend:8765`，`/healthz` 探活，gzip
- `demos/aiyykf/infra/compose.yaml` —— 三服务（qdrant / backend / frontend）；
  `depends_on: condition: service_healthy` 保证 nginx 在 backend 起来后才启动
- `demos/aiyykf/scripts/demo-one-command.sh` —— 一条命令：读 .env → 查端口冲突 →
  `compose up --build` → 等健康 → 两个账号分别登录 → 造数 → 激活 → 真问一句并打印答案
- `demos/aiyykf/scripts/print_demo_answer.py` —— 答案打印器（UTF-8 输出 + stub 提示）
- `README.md`（根 + demo）—— 快速开始改成"只需 Docker，一条命令"

**Acceptance（实测）**：

| 验收项 | 现状 | 证据 |
|---|---|---|
| 干净机 `docker compose up` 后可提问 | ✅ | 本机实跑 `demo-one-command.sh`，exit 0，
  真模型返回 **53,050 元**（= 2026-02 CN-EAST 5,305,000 分），与数据集事实一致 |
| 三服务健康 | ✅ | `docker compose ps` 三个容器全 healthy；
  `/health/ready` 返回 `{"status":"ready","dependencies":{"business_db":true,"qdrant":true,"model_config":true}}` |
| 前端只连一个 origin | ✅ | nginx 反代；从 backend 容器访问 `frontend/` 拿到的是
  **构建产物**（含 `index-*.js`，无 `@vite/client`），`/api/auth/login` 经 nginx 可达 |
| README 命令逐条可复制 | ✅ | 根 README 与 demo README 的 Docker 段已按实测路径改写 |
| 无模型密钥时也不谎称成功 | ✅ | 脚本额外打印 `[!] 本次回答来自脚本化 stub` |

**T44 顺带修掉的三个真实缺陷**（都不是打包问题，是代码本身错了）：

1. **资源路径写死目录深度** —— 全部 11 处 `Path(__file__).resolve().parents[4]`。
   开发机成立，容器里 `parents[4]` = `/`，指标口径卡被找成 `/assets/catalogs/metrics-v1.yaml`，
   **每个问题都 500**。已抽 `core/assets.py` 统一解析（`AIYYKF_ASSETS_DIR` →
   开发机 checkout → `$AIYYKF_ROOT/assets`），并加测试禁止回退到 `parents[4]`。
2. **`AIYYKF_QDRANT_HOST` 只在 `.env.example` 里文档化，代码从不读** ——
   probe 永远连 127.0.0.1，容器里的 qdrant 服务形同虚设。
3. **知识检索链路从不传 `vector_store=`** —— dense 检索一直静默回落到本地 cosine，
   Qdrant 只在测试里被用到过。

**Job value**：中。**低但必要** —— 面试官不会花时间手工配环境。

**Effort**：S　**Depends on**：08 的 T31（一起做）

---

### T45：经验映射总表 —— 把 9 年经历逐条对上 demo（文档任务，收益极高）

**这是本计划性价比最高的一项**，因为它**不写代码，但直接产出简历和面试的弹药**。

**目标**：产出一张双向映射表，让每一句简历都能指向 demo 里一个具体的、可演示的事实。

**示例（这张表就是简历改写的依据）**：

| 你的简历原话 | demo 里的对应实现 | 面试可追问 | 可演示的证据 |
|---|---|---|---|
| 离线数仓分层 ODS/DWD/DWS/ADS | T40 四层表 + 分层加工链 | "分层怎么防口径漂移？" | `sqlite .schema` + 跨层勾稽对账 |
| 业务指标口径梳理 | T41 指标口径卡（归口/审批/纳入排除/血缘） | "口径改了谁拍板？" | 口径卡页 + 版本链 |
| 数据标准 / 质量规则 | T42 规则库（编号/级别/理由）+ 阻断激活 | "规则怎么定的？" | 故意造坏数据 → 激活被拒 |
| 指标模型开发 / 主题数据集 | T41 主题域 + T40 DWS 预聚合 | "预聚合怎么对账？" | DWS↔ADS 一致性测试 |
| **数据服务开发（给下游供数）** | **T42b 数据产品卡 + 三种供给形态** | "供给契约里放了什么？" | MCP 客户端查 `list_data_products` |
| **"口径不一致"的终极解法** | **T40 把口径做进数据 + 目录口径与实际计算一致性测试** | "你的口径说明和实际算法怎么保证一致？" | `test_caliber_consistency.py` 跑通 |
| 权限与数据隔离 | **已有** region_code scope + CN-ALL | "越权怎么拦？" | 换账号登录试越权 |
| 需求沟通 → 实施 → 验收 | T43 需求追溯链 | "怎么证明做完了？" | 验收清单页 |
| 数据核对 / 对账 | T42 对账 + T40 跨层勾稽 | "数字对不上怎么查？" | 对账报告 |
| BI 看板交付（FineBI/Smartbi/观远） | React + ECharts 对话画布 | "和 Smartbi 有什么不同？" | 现场演示自然语言出图 |
| 活动 ROI / 节点复盘 | 指标域 + 追问下钻 | "怎么支撑大促复盘？" | 演示多轮追问 |
| Docker 部署 / 环境联调 | 09-T44 compose 三服务 + 08-T31 一键脚本 | "新人怎么跑起来？" | 干净机 5 分钟 |
| Python / 工程能力 | 600+ 测试、CI、类型标注、Pydantic 契约 | "代码质量怎么保证？" | CI 绿灯 + 覆盖率 |

**Files**：
- 新建 `demos/aiyykf/docs/experience-mapping.md`（**这张表**）
- 改 `demos/aiyykf/docs/interview-pack.md` —— 按映射表重写简历 bullets 与深挖问答
- 改 `C:\Users\admin\Desktop\大数据工程师简历.md` —— 产出**双版本**（AI 应用版 / 数据治理版），按 08 计划 §1.1 与岗位分析 §5.4

**Acceptance**：简历每一条技术描述都能在 `experience-mapping.md` 里找到对应实现与证据；interview-pack 的每个深挖问答答案都有代码依据

**Job value**：**最高**。这是"不浪费 9 年经验"的直接兑现 —— 不是让你重写简历，而是**先把 demo 补成能接住那些话，再让简历去引用它**。

**Effort**：S（代码部分完成后写文档）　**Depends on**：T40-T43、T42b

---

## 3. 明确不做（诚实边界）

1. **不做真实的生产数仓规模** —— 分层结构完整、数据量演示级（233 条事件）。话术："分层讲的是表的职责划分，不是行数；数据规模是演示级的，但数据工程的做法是生产做法。"
2. **不做 ODS→DWD 的完整 ETL 引擎** —— 用 SQLite + Python 实现加工链，不引入 Spark/Flink。
3. **不做元数据平台/血缘可视化** —— 只做指标级 `derived_from` + `upstream_systems` 声明，不做表级血缘图。
4. **不编造工作经历** —— demo 是个人项目，简历里必须标"个人项目"。**T45 的所有映射只用于证明"我会这些事"，不改写"我在哪家公司做过这些事"。**
5. **不做主数据管理（MDM）** —— 维度表编码规则够用，不做主数据申请/审批流。

---

## 4. 与 08 计划的关系与合并执行顺序

| | 08（工程化/技术线） | 09（本计划：经验兑现线·经营侧） | 10（经验兑现线·知识库侧） |
|---|---|---|---|
| 目标 | 让项目"像工程产物" | 让项目"像你的作品"（数仓/治理） | 让项目"像你的作品"（知识库/检索） |
| 任务 | T30-T37 | T40-T45（含 T42b） | T50-T56 |
| 简历作用 | 支撑"工程化能力" | 支撑"9 年经验 + AI 能力" | 支撑"9 年数据质量/持续调优经验 + RAG 全链路" |
| 优先级 | 低垂果实，先做 | 决定项目上限 | 决定 RAG 侧可信度 |

> **为什么有 10 这条线**：09 兑现的是"数仓分层 / 口径治理 / 数据质量"这条经验链；企业制度 RAG 模块对应的是同一条经验链的另一面 —— **切片策略 = 数据建模，召回排序调优 = 索引优化，知识库体检 = 数据质量巡检**。两个模块共享同一套方法论，才构成"9 年经验在 AI 时代的形态"这个完整叙事，而不是两个孤立的技术演示。

**建议合并执行顺序**：

| 阶段 | 任务 | 理由 |
|---|---|---|
| **第一批（1 天）** | 08-T30 文档一致性 + 08-T31 CI/性能 + 09-T44 Docker | 成本最低、立刻可见 |
| **第二批（1 周）** | 09-T40 四层数仓 + 09-T41 口径卡 + 09-T42 质量规则库 | **核心三件**：把 9 年经验装进 demo |
| **第三批（2-3 天）** | 09-T42b 数据产品对外供给 | **你那句洞察的完整落地**：数据做成模型，供多个 AI 应用消费 |
| **第四批（3-4 天）** | 08-T32 口径版本链 + 08-T33 可解释性答案卡 | 建立在分层和口径卡之上，顺序不能颠倒 |
| **第五批（2-3 天）** | 09-T43 需求追溯 + 08-T35 制度模块 + 08-T36 工具补齐 | 补齐叙事与旧账 |
| **第六批（2 天）** | 09-T45 经验映射表 + 简历双版本改写 | **收口**：此时简历每个字都有 demo 支撑 |
| **第七批（1.5 周，可与前六批并行）** | 10-T50 检索层指标 → 10-T51 切片策略 → 10-T52 切片调优 → 10-T53 召回排序 → 10-T54 体检门禁 → 10-T55/T56 | 知识库侧的经验兑现，与经营侧互不依赖 |

**关键依赖约束**：
- 08-T32（口径版本链）**必须**在 09-T40（四层）和 09-T41（口径卡）之后 —— 版本链要落在 DWD→ADS 的口径规则上，挂在旧的扁平指标上就错了
- 09-T42b（数据产品）必须在 T40/T41/T42 之后 —— 数据产品卡要引用指标、质量规则编号和口径版本
- 09-T45（映射表和简历）**必须最后做** —— 在代码到位前写映射表等于写愿望清单
- 10 线（知识库侧）**与 09 线无代码依赖**，可完全并行；但 **10-T54（知识库体检门禁）应复用 09-T42（质量规则库）的门禁语义**，避免两套阻断逻辑
- **09-T45 收口时，经验映射表要同时引用 09 与 10 两条线的证据** —— 只有经营侧证据，说服力不足

**一条贯穿全计划的因果链**（面试时按这个顺序讲最有说服力）：

```
T40 四层数仓          → 口径有了物理落点（DWD→ADS）
T41 指标口径卡        → 口径有了归属与审批（谁定的、谁批的）
T42 质量规则库        → 数据进链路前先过闸（blocker 阻断激活）
T42b 数据产品         → 数据成为可被多个 AI 应用消费的契约
08-T32 口径版本链     → 口径有了历史（改口径不静默、跨版本必拦截）
08-T33 可解释性答案卡 → 口径被投影到每一个答案上
T45 经验映射 + 简历   → 9 年经验第一次有了 demo 支撑
```

---

## 5. 验收标准

1. demo 中存在真实的四层数仓结构，且跨层勾稽对账通过。
2. **指标目录的 `formula` 不再是死代码** —— 目录里的口径说明与 ADS 层实际计算结果有测试断言一致（"两套真相"被消灭的证据）。
3. 21 个指标全部有口径卡（归口/审批/纳入排除/血缘/主题域）。
4. 质量规则库有编号、级别、业务理由，blocker 级不通过时数据集**无法激活**。
5. **数据产品卡可被至少两个下游消费**（ChatBI + MCP 客户端），且跨消费者口径版本一致。
6. 需求 → 口径 → 查询 → 验收的追溯链可查。
7. `docker compose up` 5 分钟内可演示。
8. `experience-mapping.md` 覆盖简历全部技术主张，每条有代码依据与可演示证据。
9. 简历双版本产出，每个技术断言都能被 demo 支撑。
10. **面试自检**：面对"这个你具体怎么做的"，每个回答都能落到一个文件、一段代码、一个可现场演示的动作上。

---

## 6. 求职叙事（这是本计划真正的产出）

**开场定位（写进简历第一行）**：
> 9 年数据工程与治理经验（数仓分层 / 指标口径 / 数据标准 / BI 交付），2026 起专注 AI 数据应用 —— 用受控查询 + RAG 把"问数"从人工取数变成自助问答，并把口径治理从"文档维护"变成"版本化代码"。

**为什么这个项目可信**（面试核心论证）：
> 我不是先学 AI 再找场景。我做了 9 年数据，最痛的永远是两件事：**报表口径对不上**，和**业务问个数要排队等取数**。所以我做这个项目时，选的不是"让 LLM 写 SQL"，而是"**把指标口径做成可编译的资产，让 LLM 只负责提问**" —— 这是数仓分层思维在 AI 时代的直接推论，不是技术选型偏好。
>
> 更进一步：AI 让人人都能触发查询，**口径不一致的错误会被放大一百倍**。所以我在做治理的升级版 —— 口径版本化（semver + 生效区间 + change_log 审批）、变更只重算应用层、质量规则带编号且 blocker 级阻断数据集激活。这些不是加的装饰，是我 9 年踩过的坑在 AI 场景下的复现。

**一条完整的主线（面试 3 分钟版）**：
> **"我做了一件事：把 ChatBI 需要的数据，用我 9 年数仓经验做成模型，让 ChatBI 直接消费。"**
>
> 展开三层：
> 1. **做模型**（T40/T41/T42）：ODS→DWD→DWS→ADS 四层，21 个指标配口径卡（谁定的、谁批的、纳入什么、排除什么），质量规则带编号且 blocker 阻断数据集激活。**口径的正确性在数据侧闭环，不靠 ChatBI 自觉。**
> 2. **供数**（T42b）：把 ADS + 口径卡做成数据产品契约（口径版本 + 质量门禁 + 新鲜度），通过语义层 API、受控查询 API、MCP 三种形态供**多个** AI 应用消费 —— 因为我做过多年数据服务开发，只是下游从报表变成了 AI 应用。
> 3. **让 AI 安全消费**（08-T32/T33）：LLM 只产查询意图，SQL 由模型编译；跨口径版本对比自动拦截并给三选一；每个答案都投影出它用了哪个口径版本。
>
> **一句话收尾**："BI 报表的调用方是人，人会质疑数字；AI 应用的调用方是模型，模型只会把错数字讲得很有道理。所以我做的不是'一个聊天机器人'，是**一条让模型能安全拿到正确口径的数据供应链**。"

**三段式深挖准备**：
1. **为什么不用 text-to-SQL** → "口径一致性"。追问：口径怎么管的 → 版本链 + 审批 + 漂移拦截
2. **数字怎么保证不是编的** → 三层来源 + 结构化投影 + 证据矛盾回喂。追问：SQL 怎么保证安全 → 白名单 + EXPLAIN 预检 + 只读连接 + 预算
3. **你怎么保证项目能落地** → 分层 + 质量规则 + 需求追溯 + CI + 性能基线。追问：分层有什么用 → "让口径有唯一的修改点"

**必杀问题（多数 AI 候选人答不出）**：
> **"口径改了，历史数据怎么办？"**
> → "这正是我做版本链的原因。口径变更有 change_log（谁改的、为什么、谁批的、什么时候生效），历史数据不重算（demo 里 migration_note 说明但不真实回填），跨版本对比默认拦截并给三选一：按新口径重算历史 / 按旧口径重算当期 / 分别标注。**直接给一个混淆口径的数字，是 ChatBI 最阴险的失败模式 —— 它不报错，它只是悄悄错了。**"

> **"你的数据模型和普通的数据库表有什么区别？"**
> → "区别在口径的所有权。表是给所有人看的，模型是带口径版本的 —— 我能告诉你这个数是哪个版本、哪条规则、谁审批的、过了哪几条质量门禁算出来的。**AI 场景下这个区别是生死线**：模型不会自己去怀疑数字，但契约会强制它带着口径一起回答。"

> **"9 年经验做这个项目有什么不一样的？"**
> → "我做这个项目时只有一个判断标准：**这个设计在数仓里成不成立**。如果它在一个真实的数仓里站不住，那它也不该出现在 AI 项目里。反过来也一样 —— 我知道 AI 会放大哪些数仓里的老问题（口径不一致、取数排期、口径变更没人审批），所以我知道该在哪里加防线。**这是我最核心的优势：不是我会用 LLM，是我懂 LLM 该被放在哪个位置。**"

