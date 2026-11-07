# 营销数据 Agent — 统一实施计划（修订版）

> **For agentic workers / 执行者：** 按 Task 顺序实现。代码优先 AI 生成；口径、确认语义、验收由人负责。步骤用 `- [ ]` 跟踪。

**Goal：** 交付一个可演示的「营销数据 Agent」：一个入口，能查口径（带出处）、准备并经确认后执行取数 SQL、解释结果；金标准对账放在评测与演示按钮，不混进对话工具。

**Architecture：**  
产品与简历只做一个项目。对话层一个 Agent、一个入口。内部三个能力分开实现：知识检索、查询准备、查询执行。执行边界（只读、确认、超时、行数上限）由**程序**强制，不信任模型声明。评测与产品解耦。固定流水线作开发基线；升级后模型可自主选工具（含步数上限）。

**Tech Stack：** 指标/制度 Markdown、SQL（SQLite/MySQL）、大模型 API、Python 胶水（AI 生成）、简单 Web 或 CLI

**Spec：** 本文；与 `求职材料/` 内 Demo 计划、简历 10-16K 定位对齐。旧 Demo1/Demo2 计划中的指标、引用、护栏、测试可迁移。

## Global Constraints

- 数据模拟/脱敏；禁止真客户数据
- 仅允许单条 SELECT；表名白名单；默认 LIMIT
- **execute_query 仅在程序记录「用户已确认」后可调用**；模型不能声称用户同意
- SQL 可运行 ≠ 结果业务正确；正确性靠口径说明 + 评测样本，不靠对话里吹「已对账」
- 步数上限（建议 8）；超限则停止并总结
- 交付文件一律在项目目录（`demos/`、`求职材料/`），不写桌面

## Review Focus

1. **未确认就执行** — 模型说「用户已同意」时 execute 必须失败 → Task 4  
2. **幻觉引用** — 答案 [id] 必须对应真实 chunk → Task 2/3  
3. **口径与 SQL 不一致** — 有效 GMV 等与 metrics 定义一致 → Task 1/4  
4. **时间口径** — 上月/昨天等边界正确 → Task 4  
5. **金标准误用** — 对话中不把「SQL 能跑」标成「对账通过」→ Task 5  

---

## 产品结构（目标）

```text
营销数据 Agent（唯一产品/简历项目）
│
├── 对话与决策：一个 Agent、一个入口
│     固定流水线（基线）→ 可升级为模型选工具
│
├── 内部模块（职责分离）
│     search_knowledge()   指标/制度/版本，返回证据
│     prepare_query()      生成并校验 SQL，返回预览（不执行）
│     execute_query()      执行「已确认」查询，返回结果
│
├── 程序强制（非模型）
│     SQL guard、只读库账号、超时、行数上限、confirmed 标志
│
└── 评测（独立于对话工具）
      search/引用/SQL结果/完整任务 分维
      演示按钮「运行样本对账」→ 调金标准，不在聊天里当工具
```

**工具契约（摘要）**

```text
search_knowledge(query) -> {items: [{id, doc, title, quote, score}]}

prepare_query(question, context) -> {
  need_clarify?: [{field: "时间"|"指标"|"区域", options: [...]}],
  sql?, metric?, note?, status: "need_clarify"|"ready"|"refuse"
}

execute_query(prepared_id) -> {
  ok, rows, row_count, error?
}
# 仅当 prepared_id 对应 status=ready 且 confirmed_at 非空
```

**示例任务（端到端）**

> 「上月华南成交额」→ 歧义则追问 → search_knowledge 定口径 → prepare_query 出 SQL 预览 → 用户确认 → execute_query → 解释结果 + [M01] 摘录

---

## 文件结构（目标）

```text
demos/marketing-data-agent/
  README.md
  demo-script.md
  knowledge/
    metrics.md
    policy_data_access.md
    glossary.md
  data/
    schema.md
    seed.sql
    golden_report.csv
  app/
    knowledge/search.py
    query/prepare.py
    query/execute.py
    query/guard.py
    agent/orchestrator.py    # 基线流水线 / 可切换 tool-calling
    agent/prompts.py
    program/confirm_store.py # confirmed 标志（程序侧）
    main.py
  eval/
    cases_retrieval.jsonl
    cases_sql.jsonl
    cases_e2e.jsonl
    run_eval.py
  tests/
    test_guard.py
    test_confirm_gate.py
    test_retrieve.py
```

---

## Task 1：共享口径与数据（人主笔）

**Files:**
- Create: `knowledge/metrics.md`（8-12 条，编号 M01…）
- Create: `knowledge/policy_data_access.md`、`glossary.md`
- Create: `data/schema.md`、`seed.sql`、`data/golden_report.csv`

- [ ] 指标含定义/公式/时间口径/易错点/示例  
- [ ] 同义词表（成交额=有效GMV 等）  
- [ ] 金标准：固定 5 问 + 期望数字  
- [ ] 验收：手写 5 条 SQL 与金标准一致  

**Produces:** 所有模块共用的知识与数据。

---

## Task 2：search_knowledge

**Files:**
- Create: `app/knowledge/search.py`、`tests/test_retrieve.py`
- Create: `eval/cases_retrieval.jsonl`

- [ ] 切块 id 稳定（M01 / P02#a）  
- [ ] 关键词 + glossary 扩展；TopK 返回 quote  
- [ ] 测试：标准 8 问 Top3 含正确条文  
- [ ] 评测：检索命中率、引用可追溯  

---

## Task 3：对话回答（引用 / 拒答）— 可先与 search 串联

**Files:**
- Create: `app/agent/prompts.py`（知识回答段）

- [ ] Prompt：只依据资料；事实句标 [id]；不足则「未找到相关依据」  
- [ ] 测试：无依据不编造；有依据必有 id + 摘录  
- [ ] 冲突口径提示「存在差异」  

---

## Task 4：prepare_query / execute_query / 确认门闩

**Files:**
- Create: `app/query/guard.py`、`prepare.py`、`execute.py`
- Create: `app/program/confirm_store.py`
- Create: `tests/test_guard.py`、`tests/test_confirm_gate.py`

- [ ] guard：拒 DDL/DML/多语句；表白名单；LIMIT  
- [ ] prepare：澄清字段（时间/指标/区域）→ SQL 预览 + metric + note；不执行  
- [ ] confirm_store：用户点「确认执行」才写 `confirmed_at`  
- [ ] execute：无 confirmed → 抛错；有则跑 SQL（超时/行数上限）  

```python
def test_execute_requires_confirm():
    p = prepare_query("上月华南有效GMV", ...)
    with pytest.raises(PermissionError):
        execute_query(p["prepared_id"])  # 尚未确认
```

- [ ] 时间工具：上月/昨天 边界测试  

---

## Task 5：评测系统（含样本对账，非对话工具）

**Files:**
- Create: `eval/run_eval.py`、`cases_sql.jsonl`、`cases_e2e.jsonl`
- Create: 演示按钮调用的 `eval/run_golden.py` 或菜单项

- [ ] 分维：检索、引用、SQL 结果、完整任务  
- [ ] 「运行样本对账」：跑金标准 5 问 → PASS/FAIL 表  
- [ ] 验收：改 Prompt/模型后回归，防结果漂移  

---

## Task 6：Agent 编排（基线 → 可选自主）

**Files:**
- Create: `app/agent/orchestrator.py`
- Modify: `app/main.py`

- [ ] **基线流水线：** clarify → search → prepare → 等待确认 → execute → 解释+引用  
- [ ] **可选 tool-calling：** 模型选 search/prepare/execute；**步数上限 8**；execute 仍走确认门闩  
- [ ] 界面：单入口对话 + 确认按钮 + 「运行样本对账」  

---

## Task 7：演示与简历

**Files:**
- Create: `README.md`、`demo-script.md`、`screenshots/`

- [ ] 2 分钟脚本：歧义追问 → 口径出处 → SQL 预览 → 确认 → 结果解释 → 拒答样例 → 样本对账  
- [ ] 简历项目名：**营销数据 Agent**（检索 / 准备 / 确认执行 / 评测）  

---

## 开发顺序（执行你的表）

| 阶段 | 内容 |
|------|------|
| 1 | 共享口径与数据（Task 1） |
| 2 | 检索工具（Task 2-3） |
| 3 | 查询工具 + 确认门闩（Task 4） |
| 4 | Agent 编排（Task 6） |
| 5 | 完整任务验收 + 评测（Task 5）+ 录屏（Task 7） |

## 与旧计划关系

- Demo1（ChatBI）/ Demo2（RAG）内容：**保留**口径、引用、护栏、测试思路  
- **重写**应用结构、工具契约（prepare/execute/confirm）、评测位置、端到端任务  
- 不必两个独立 Agent 入口；统一入口 + 内部模块分离  

## 执行方式

- **Native（你 + AI 结对）** 顺序做完即可；本计划按 Task 自包含。  
- 优先保证：确认门闩、引用正确、金标准评测——这三项是面试与安全底线。
