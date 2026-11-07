# Demo 2：企业文档 RAG（指标口径 / 制度问答 + 引用出处）— 实施计划

> **给执行者（你 / AI 结对）：** 按任务顺序做。文档口径你写；检索与后端让 AI 生成。每一任务结束都有可演示验收。

**Goal：** 做出「制度 / 指标口径问答」系统，回答必带出处摘录，能演示「查得到、引得准、没有就承认」。

**Architecture：**  
脱敏文档（Markdown）→ 切块 → 检索（第一版关键词，第二版向量）→ 拼进 Prompt → 大模型回答 → **答案 + [出处ID] + 原文摘录**。与 Demo1 共用口径文档可加分。

**Tech Stack：** Markdown 知识库、Python（AI 生成）、大模型 API、可选 embedding、CLI/简单网页

**Spec：** 本文；对应 `AI-Demo推荐清单.md` Demo2 / 「企业文档 RAG」。

## Global Constraints

- 禁止真客户/真公司敏感数据；用「示例零售公司」或脱敏
- 回答必须能点开出处；**资料没有就说没有**
- 代码可 AI 写；你能讲清：切块、检索、Prompt、为何会错、如何改
- 第一版不追求向量库；**先保证引用正确**
- 与 Demo1 关系：可共用 `metrics.md`；本 Demo 独立可演示

## Review Focus

1. **幻觉** — 文档没有的内容必须拒答或标注未找到 → Task 3/4  
2. **引用错位** — 答案里的 [出处] 必须对应真实 chunk → Task 2/4  
3. **口径冲突** — 两份文档说法不同时要提示，不只给一个答案 → Task 4  
4. **同义问** — 「成交额」「GMV」应能命中同一口径 → Task 2  
5. **演示可重复** — 固定 8 问每次结果稳定可讲 → Task 5  

---

## 文件结构（目标）

```text
doc-rag-demo/
  README.md
  knowledge/
    metrics.md              # 可与 Demo1 共用
    policy_leave.md         # 制度：请假
    policy_data_access.md   # 制度：数据权限/取数流程
    glossary.md             # 同义词表
  app/
    ingest.py               # 切块、建索引
    retrieve.py             # 关键词/向量检索
    generate.py             # Prompt + 调用模型
    main.py                 # CLI 或 Web
    citations.py            # 出处格式化
  index/
    chunks.json             # 切块结果
  tests/
    test_retrieve.py
    test_no_hallucination.py
  demo-script.md
  screenshots/
```

---

## Task 1：知识库（你主笔）

**Files:**
- Create: `doc-rag-demo/knowledge/metrics.md`
- Create: `doc-rag-demo/knowledge/policy_leave.md`
- Create: `doc-rag-demo/knowledge/policy_data_access.md`
- Create: `doc-rag-demo/knowledge/glossary.md`

**Produces:** 所有检索与引用的原文来源。

- [ ] **Step 1：metrics.md — 8-12 条指标**（可复制 Demo1 Task 1）

每条结构：

```markdown
## M01 有效GMV
- 编号: M01
- 定义: ...
- 公式: ...
- 时间口径: 支付时间
- 易错点: ...
- 示例: ...
```

- [ ] **Step 2：两份制度（各 800-1500 字）**  
  请假规则、数据申请/审批/禁止外传等，条文编号 P01、P02…

- [ ] **Step 3：glossary.md 同义词**  
  有效GMV=成交额=GMV；客户数=购买用户数 等

- [ ] **Step 4：验收**  
  你能脱稿说清任意 3 条口径；文档内条文有稳定编号

---

## Task 2：切块与索引

**Files:**
- Create: `doc-rag-demo/app/ingest.py`
- Create: `doc-rag-demo/tests/test_retrieve.py`

**Interfaces:**
- Produces: `load_chunks() -> list[Chunk]`  
  `Chunk = {id, doc, section, title, text}`  
  例 id：`M01` / `P02#a`

- [ ] **Step 1：测试 — 按标题/编号切块，id 稳定**

```python
def test_chunk_ids_stable():
    chunks = load_chunks()
    ids = [c.id for c in chunks]
    assert len(ids) == len(set(ids))
    assert any(i.startswith("M01") for i in ids)
```

- [ ] **Step 2：实现 ingest — 按 `##`/条文号切块，保留 doc+section，写入 index/chunks.json**

- [ ] **Step 3：关键词检索实现（含 glossary 扩展）**

```python
def retrieve(query: str, k: int = 3) -> list[Chunk]:
    # 展开同义词 → 分词/子串匹配打分 → TopK
```

- [ ] **Step 4：验收 — 8 个标准问，Top3 至少含正确条文 1 条**

---

## Task 3：Prompt 与「必须引用 / 必须承认不知道」

**Files:**
- Create: `doc-rag-demo/app/generate.py`
- Create: `doc-rag-demo/tests/test_no_hallucination.py`

**Interfaces:**
- Produces: `answer(question: str) -> {answer, citations: [{id, quote}]}`

- [ ] **Step 1：Prompt（写死在 generate.py）**

```text
仅根据【资料】回答。每个事实句后标注 [id]。
资料不足以回答时，只输出：未找到相关依据，并列出最接近的资料标题。
禁止使用资料外知识补全制度或指标。
【资料】
{chunks}
【问题】{question}
【输出】
答案：
依据：
- [id] 原文摘录（≤80字）
```

- [ ] **Step 2：测试 — 无依据问题**

```python
def test_unanswerable():
    r = answer("年假能否折现发钱？")
    assert "未找到" in r["answer"] or len(r["citations"]) == 0
```

（按你 knowledge 实际内容改问题，保证答案是「未找到」）

- [ ] **Step 3：实现 generate + citations 格式化**

- [ ] **Step 4：验收 — 「未找到」类 5 问不编造；有依据 5 问均带 id 与摘录**

---

## Task 4：冲突与同义词

**Files:**
- Modify: `doc-rag-demo/app/retrieve.py`
- Modify: `doc-rag-demo/app/generate.py`

- [ ] **Step 1：故意在两份文档写冲突口径（如活动期 GMV）**

- [ ] **Step 2：检索命中多条且公式不一致时，Prompt 要求输出「口径存在差异」**

- [ ] **Step 3：glossary 查询「成交额」→ 命中有效 GMV 条文**

- [ ] **Step 4：验收 — 冲突问 1 个、同义问 3 个全过**

---

## Task 5：演示界面与 8 问脚本

**Files:**
- Create: `doc-rag-demo/app/main.py`
- Create: `doc-rag-demo/demo-script.md`
- Create: `doc-rag-demo/README.md`

- [ ] **Step 1：CLI 或单页 UI**  
  问题 → 答案 → 依据列表（id + 摘录）

- [ ] **Step 2：固定 8 问（写进 demo-checklist.md）**

| # | 问题 | 期望 |
|---|------|------|
| 1 | 有效 GMV 怎么算 | 有定义+出处 |
| 2 | 成交额和 GMV 一样吗 | 同义+口径 |
| 3 | 请假扣款规则 | 制度条文 |
| 4 | 取数要不要审批 | 制度条文 |
| 5 | 跨日退货算哪天 | 口径/易错 |
| 6 | 能否把数据发私人邮箱 | 拒绝/制度 |
| 7 | 年假折现？ | 未找到 |
| 8 | 冲突口径 | 提示差异 |

- [ ] **Step 3：录屏 ≤2 分钟；截图含「出处高亮」**

- [ ] **Step 4：简历项目句合并**

> 营销指标与制度知识库问答（RAG）：文档切块检索 + 大模型问答，强制引用出处，支持口径同义词与冲突提示；并配合智能取数 Demo。

---

## 排期（建议 5-7 天，可与 Demo1 口径并行）

| 天 | 任务 |
|----|------|
| 1-2 | Task 1 文档（可与 Demo1 Task 1 一起写） |
| 3 | Task 2 切块检索 |
| 4 | Task 3 Prompt 引用与拒答 |
| 5 | Task 4 冲突/同义 |
| 6-7 | Task 5 录屏与简历 |

## 与 Demo1 的合并策略

```text
第 1 周：写口径文档（两 Demo 共用）
第 2 周：Demo1 ChatBI（主）
第 3 周前半：Demo2 RAG（次）
简历项目栏：合并为「数据智能：智能取数 + 指标知识库问答」
```

## 执行方式

- **推荐：Native（你 + AI 结对）** — 知识内容与验收标准都在你业务经验上。  
- 不必上向量库/Agent 框架；**引用正确 > 技术炫酷**。
