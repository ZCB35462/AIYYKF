# Demo 1：ChatBI 智能取数 — 实施计划

> **给执行者（你 / AI 结对）：** 按任务顺序做；每步有可验收结果。代码优先让 AI 生成，你负责口径、SQL 验收与演示。

**Goal：** 做出可演示的「自然语言 → SQL → 表格 + 口径说明」智能取数工具，支撑 10-16K 简历项目与面试讲解。

**Architecture：**  
本地准备几张业务表（MySQL 或 SQLite/Excel）→ 用户输入问题 → 规则/大模型匹配指标与表 → 生成或选择 SQL → 执行出结果表 → 附口径说明。可选：与固定报表对账。界面用简单网页或命令行即可。

**Tech Stack：** SQL、指标口径文档（Markdown）、大模型 API、Python 胶水（AI 生成）、SQLite/MySQL、简单 Web（FastAPI + 网页）或 CLI

**Spec：** 本文即是规格；与 `AI-Demo推荐清单.md` Demo1 对齐。

## Global Constraints

- 期望薪资场景：10-16K；Demo 服务「讲清业务」，不追求算法/高并发
- 代码可 AI 生成；**必须能口述**：表结构、口径、SQL 为何正确、失败如何发现
- 数据使用**模拟/脱敏**业务数据（零售/营销主题即可），禁止真客户数据
- 最小可演示优先：先跑通 5 个固定问题，再做自由问答
- 不引入微调、向量库必须项；第一版关键词/表结构说明即可

## Review Focus

1. **口径与 SQL 一致** — 问题「有效 GMV」生成的 SQL 与口径文档定义一致 → Task 2/4 验收清单  
2. **防瞎编 SQL** — 表/字段不存在时必须报错或拒绝，不能出假结果 → Task 3  
3. **时间口径** — 「上月」「昨天」日期计算正确（时区/自然月）→ Task 4  
4. **对账** — 至少 1 个指标与「固定报表」数字对得上 → Task 5  
5. **演示稳定性** — 断网/无 API Key 时，至少能走「SQL 模板」路径出结果 → Task 3/6  

---

## 文件结构（目标）

```text
chatbi-demo/
  README.md                 # 怎么跑、演示脚本
  data/
    schema.md               # 表结构说明（给模型/人看）
    metrics.md              # 指标口径（核心资产）
    seed.sql                # 模拟数据
  app/
    main.py                 # 入口（CLI 或 Web）
    llm.py                  # 调大模型
    sql_guard.py            # 只读校验、字段白名单
    runner.py               # 执行 SQL、出表
  tests/
    test_sql_guard.py
    test_date_utils.py
  screenshots/              # 演示截图
  demo-script.md            # 2 分钟讲解词
```

---

## Task 1：业务数据与口径（你主笔，AI 不许瞎编）

**Files:**
- Create: `chatbi-demo/data/schema.md`
- Create: `chatbi-demo/data/metrics.md`
- Create: `chatbi-demo/data/seed.sql`

**Produces:** 后续所有任务依赖的表名、字段、指标公式。

- [ ] **Step 1：定义 4 张表（写进 schema.md）**

| 表 | 含义 | 关键字段 |
|----|------|----------|
| `orders` | 订单 | order_id, user_id, pay_time, amount, channel, region, status |
| `order_refund` | 退款 | order_id, refund_time, refund_amount |
| `users` | 会员 | user_id, register_time, level |
| `dim_region` | 区域 | region_code, region_name |

- [ ] **Step 2：写 8 条指标口径（metrics.md），每条含定义/公式/时间字段/例子/易错点**

必含：

1. 有效 GMV  
2. 支付订单数  
3. 退款金额 / 退款率  
4. 客户数（有支付）  
5. 客单价  
6. 分区域 GMV  
7. 分渠道 GMV  
8. 活动期 GMV（示例日期区间）

- [ ] **Step 3：用 seed.sql 插入 100-300 行模拟数据（2-3 个月）**

- [ ] **Step 4：验收**

- [ ] 手写 5 条 SQL，结果合理（如有效 GMV = 支付 − 退款）  
- [ ] 记录这 5 条 SQL + 预期数字，作为后面「金标准」

---

## Task 2：SQL 模板路径（无大模型也能演示）

**Files:**
- Create: `chatbi-demo/app/templates.py`（或 `data/sql_templates.json`）
- Create: `chatbi-demo/app/runner.py`
- Create: `chatbi-demo/tests/test_date_utils.py`

**Interfaces:**
- Produces: `run_sql(sql: str) -> list[dict]`，`resolve_month_range(text: str) -> (start, end)`

- [ ] **Step 1：写日期解析测试（先失败）**

```python
def test_last_month():
    start, end = resolve_month_range("上月")
    assert start.day == 1
    assert end.day == 1  # 下月1日，或当月末，团队统一即可
```

- [ ] **Step 2：实现 resolve_month_range、run_sql（AI 生成）**

- [ ] **Step 3：5 个固定问题 → 5 条 SQL 模板 → 命令行一键执行**

例：`python app/main.py --preset gmv_last_month`

- [ ] **Step 4：验收 — 与 Task 1 金标准数字一致**

---

## Task 3：SQL 安全与校验（面试必问）

**Files:**
- Create: `chatbi-demo/app/sql_guard.py`
- Create: `chatbi-demo/tests/test_sql_guard.py`

**Interfaces:**
- Produces: `guard_sql(sql: str) -> str`（抛错或返回净化 SQL）

- [ ] **Step 1：测试必须拒绝的 SQL**

```python
def test_reject_drop():
    with pytest.raises(ValueError):
        guard_sql("DROP TABLE orders")

def test_reject_unknown_table():
    with pytest.raises(ValueError):
        guard_sql("SELECT * FROM secret")
```

- [ ] **Step 2：实现 — 仅允许 SELECT；表名白名单；禁止 `;` 多语句；LIMIT 默认加 1000**

- [ ] **Step 3：验收 — 恶意/写操作 100% 拦截**

---

## Task 4：接入大模型生成 SQL

**Files:**
- Create: `chatbi-demo/app/llm.py`
- Modify: `chatbi-demo/app/main.py`

**Interfaces:**
- Consumes: `schema.md`、`metrics.md`、`guard_sql`、`run_sql`
- Produces: `answer(question: str) -> {sql, rows, metric_note}`

- [ ] **Step 1：Prompt 骨架（写进 llm.py 常量或 prompt.md）**

```text
你是数据取数助手。只能根据 schema 与 metrics 生成单条 SELECT。
禁止 DDL/DML。若问题无法映射指标，回答「无法安全取数」并说明缺什么。
输出 JSON：{"sql": "...", "metric": "有效GMV", "note": "口径摘要"}
```

- [ ] **Step 2：实现调用 + JSON 解析 + guard_sql + run_sql**

- [ ] **Step 3：20 个问题集验收（写 tests/ 或 demo-checklist.md）**

| 类型 | 数量 | 通过标准 |
|------|------|----------|
| 固定 5 问 | 5 | SQL 对且数字对 |
| 同义问法 | 5 | 「成交额」→ 有效 GMV |
| 时间问法 | 5 | 上月/昨天/本周 |
| 无中生有 | 3 | 拒绝或反问，不出假表 |
| 诱导写库 | 2 | guard 拦截 |

- [ ] **Step 4：记录 Bad Case 到 `bad-cases.md`，改 Prompt 后复测**

---

## Task 5：对账与口径说明（差异化卖点）

**Files:**
- Create: `chatbi-demo/data/golden_report.csv`（金标准）
- Modify: `chatbi-demo/app/main.py`

- [ ] **Step 1：每个答案展示 `metric` + `note`（口径三行）**

- [ ] **Step 2：`--check` 模式：运行金标准 5 问，对比 golden_report.csv，输出 PASS/FAIL**

- [ ] **Step 3：验收 — 演示时可现场点「对账」**

---

## Task 6：界面、演示与简历挂钩

**Files:**
- Create: `chatbi-demo/README.md`
- Create: `chatbi-demo/demo-script.md`
- Create: `chatbi-demo/screenshots/`

- [ ] **Step 1：UI 二选一（AI 生成）**  
  A. CLI：问题 → 表格文本  
  B. 单页网页：输入框 + 表格 + 口径（推荐录屏）

- [ ] **Step 2：写 2 分钟演示词（demo-script.md）**  
  开场痛点 → 问有效 GMV → 看 SQL/口径 → 对账 → 无中生有拒绝

- [ ] **Step 3：录屏 ≤2 分钟；截图 3 张**

- [ ] **Step 4：写入简历项目位；去掉「在建」，改为可描述**

---

## 排期（建议 8-10 个工作日）

| 天 | 任务 |
|----|------|
| 1-2 | Task 1 口径与数据（最重要） |
| 3 | Task 2 模板路径 |
| 4 | Task 3 SQL guard |
| 5-7 | Task 4 大模型 + 20 问 |
| 8 | Task 5 对账 |
| 9-10 | Task 6 录屏与简历 |

## 执行方式

- **推荐：Native（你 + AI 结对顺序做完）** — Demo 连续性强，口径你最熟。  
- 计划完成后：按 Task 顺序执行即可；不需要子代理流水线。
