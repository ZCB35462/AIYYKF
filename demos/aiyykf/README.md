# AIYYKF — 全渠道零售经营分析 Agent + 企业制度 RAG 助手

> 一个**受控查询**的中文 ChatBI：模型不写 SQL，只产出「查什么指标 / 什么期间 / 按什么维度」的查询意图；
> SQL 由指标目录编译生成，经白名单守卫 + 计划预检 + 只读连接三道防线执行。
> 配套企业制度知识库 RAG（bge-m3 + 混合检索 + 引用溯源），以及一套真实模型评测体系。

个人项目 · Python 3.12 / FastAPI / LangGraph / React / TypeScript / Qdrant

![受控查询问数界面：六段式回答 + ECharts 渠道对比图](docs/screenshot-analysis.jpg)

---

## 目录

- [为什么不做 text-to-SQL](#为什么不做-text-to-sql)
- [系统架构](#系统架构)
- [核心能力](#核心能力)
- [防幻觉的五道防线](#防幻觉的五道防线)
- [评测体系](#评测体系)
- [快速开始](#快速开始)
- [项目结构](#项目结构)
- [测试与质量](#测试与质量)
- [诚实的边界](#诚实的边界)

---

## 为什么不做 text-to-SQL

调研 GitHub 60+ 同类开源项目（Vanna / DB-GPT / WrenAI / SuperSonic 等，逐仓核验许可证）后，选了第三条路：

| 路线 | 问题 |
|---|---|
| 纯 text-to-SQL（Vanna / Dataherald 线） | 大部分项目已归档或停更；生成 SQL 不可控，注入面与口径漂移难收敛 |
| 重型语义层（SuperSonic，Java 栈） | 接入成本高，本项目规模撑不起 |
| **指标目录 + 受控查询（本项目）** | 模型只产意图；SQL 由目录编译，口径定义一次、全局共享 |

行业内 Cube / MetricFlow / Lightdash / Rill 全部收敛到语义层路线，也是这个判断的旁证。

---

## 系统架构

```
                    ┌──────────────────────────────────────────┐
   用户自然语言  ──▶ │  FastAPI  /api/analysis/ask             │
                    │  LangGraph 工具循环（预算封顶 8 次模型请求）│
                    └────────────────┬─────────────────────────┘
                                     │
              ┌──────────────────────┴──────────────────────┐
              ▼                                             ▼
   ┌────────────────────┐                     ┌────────────────────────┐
   │ 分析 Agent          │                     │ 知识 Agent（企业制度）  │
   │                    │                     │                        │
   │ 查询意图            │                     │ 文档切分 → Embedding    │
   │  ↓                 │                     │  ↓                      │
   │ 指标目录校验        │                     │ Qdrant 向量库 + BM25    │
   │  ↓                 │                     │  ↓                      │
   │ SQL 编译器          │                     │ RRF 混合检索 → 重排      │
   │  ↓                 │                     │  ↓                      │
   │ sqlglot 白名单守卫  │                     │ 引用溯源作答            │
   │ + EXPLAIN 计划预检  │                     └────────────────────────┘
   │ + 只读连接          │
   └────────────────────┘
              │
              ▼
   ┌────────────────────┐
   │ 六段式回答范式       │
   │ 结论摘要 → 数据明细   │
   │ → 可视化 → 业务推演   │
   │ → 推荐追问 → 统计口径 │
   └────────────────────┘
```

**数据侧**：轻数仓设计——事件表（现金事件 / 库存事件）+ 四张维度表（地区 / 分公司 / 门店 / 商品）。
事实表存编码（`CN-EAST` / `BR-E1`），中文经 LEFT JOIN 透出，筛选值编码/中文双兼容。

**权限**：数据范围挂在 `region_code` 上，`CN-ALL` 为全局范围，地区身份只能看到自己的数据，
并在 **SQL 层强制注入**过滤条件（无 region 列的数据集直接拒绝执行，避免越权）。

---

## 核心能力

### 1. 受控查询（模型不写 SQL）

模型产出结构化意图，经指标目录校验后由编译器生成 SQL：

```
查询意图  →  指标目录校验  →  SQL 编译（只允许受控标识符 + 绑定参数）
          →  sqlglot 白名单守卫  →  EXPLAIN 计划预检  →  只读连接执行
```

- 未知指标、指标与维度不兼容、混合粒度 → **计划期拒绝**（400），不留到执行期
- SQL 永不含模型生成的自由文本标识符，全部走绑定参数
- 维度筛选同时接受编码与中文名（图表点击回传、模型参数两种形态都认）

### 2. 企业制度 RAG 助手

| 环节 | 实现 |
|---|---|
| 解析切分 | Markdown 结构感知切分，保留标题层级与表格行 |
| 向量 | `bge-m3`（OpenAI 兼容接口），本地 hash-v1 兜底 |
| 检索 | Qdrant 向量检索 + BM25 关键词检索，**RRF 融合** |
| 重排 | 可插拔 rerank provider |
| 作答 | 强制携带 `doc_id` + `version` + `effective_range` + chunk 引用 |
| 版本 | 制度按生效日期区间管理，跨生效日查询按 as_of 判定适用版本 |

### 3. 六段式回答范式

结论摘要 → 数据明细 → 可视化 → 业务推演·潜在风险（可选模块）→ 推荐追问 → 统计口径

- **事实与推演强制隔离**：推演区带固定免责句 + 风险分级 🔴🟡🟢，关闭推演时整块不输出
- **数字不经模型转述**：KPI / 表格 / 图表直接由前端渲染结构化查询结果
- **推荐追问是自然语言 chips**，点击即下钻，替代传统 BI 手动筛选器

### 4. few-shot 自学习飞轮

成功提问自动积累「问句 → 查询参数」对，相似问题检索后注入 prompt。
实测：预置一条「各分公司净收款」示例后，相似问题由**多次工具试错降为单次精准命中**。

污染防护三闸门：仅在 `completed` 且有成功受控查询时收割；问句 UNIQUE 去重、首源为准；
检索有相似度阈值（0.12），完全相同问句排除（防自我复读）。

### 5. MCP 问数接口

问数能力封装为 MCP 工具，任意支持 MCP 的 Agent 均可调用（`POST /mcp`）。

### 6. 反馈闭环

用户「指出问题」→ 关联 `result_id` → 进入复核工作台 → 沉淀为 few-shot 候选 → 评测门禁通过后发布。

---

## 防幻觉的五道防线

| # | 防线 | 作用 |
|---|---|---|
| 1 | **数据源绑定**写进 system prompt | 只能推演当前查询返回的维度，缺数据就说缺，不编 |
| 2 | **查询意图经指标目录校验** | 未知指标 / 不支持维度组合 / 混合粒度 → 计划期 400 |
| 3 | **SQL 编译 + 白名单守卫 + EXPLAIN 预检** | 语法 / schema 错误在计划期拦截，不留到执行期 500 |
| 4 | **只读连接 + 预算封顶** | 单轮模型请求 ≤8、工具调用 ≤12、SQL 执行 ≤40、行数上限 1000 |
| 5 | **结果校验回喂** | 模型结论与查询证据矛盾时 graph 打回重答，仍不符则回退为证据陈述 |

模型输出容错（边界收敛在服务端，不假设模型总是听话）：

- 操作符别名归一化：`=` `==` → `eq`，`>=` → `gte` …（未知操作符原样透传，由下游显式报错）
- 期间左闭右开自愈：`end` 写成当月最后一天时自动补齐到下月 1 号（避免静默少一天）
- 指标发现兜底：`topic` 命中为空时回退全量（避免模型误判「无可用指标」而放弃）

---

## 评测体系

三套评测，全部跑**真实模型**（非 mock）：

| 套件 | 规模 | 判定方式 | 结果 |
|---|---|---|---|
| holdout | 20 题 | 期望值以 **SHA256 哈希**存独立文件（防泄题），题目本身不含答案 | 20/20 |
| dev | 40 题 | 题目内联期望值，按题型（单值 / 期间 / 拒绝 / 制度引用）分组出分项报告 | 40/40 |
| RAG 引用 | 36 题 | 按 **doc_id 引用判定**，非文本匹配 | 36/36 |

- 每次评测报告绑定**指标目录 SHA256**，口径变更后证据链可追溯
- normalize 层适配回答格式变化（六段式输出后先截取结论摘要段再比对）
- `candidate_hash` + `suite_hash` 双门禁：候选数据集必须与资产哈希一致才允许评审

---

## 快速开始

### 方式一：Docker 一条命令（推荐给面试官）

**环境要求：只有 Docker。**不需要装 Python、不需要装 Node。

```bash
cd demos/aiyykf

# 1) 配好模型密钥（不配也能跑，但 Agent 会用脚本化 stub 作答并明说）
cp .env.example .env        # Windows: copy .env.example .env
# 编辑 .env，填入 AIYYKF_MODEL_PROVIDER / _NAME / _API_KEY / _BASE_URL

# 2) 一条命令：起服务 + 造数 + 激活 + 冒烟问一句
bash scripts/demo-one-command.sh
```

脚本会依次做六件事，每步单独打印结果：

| 步骤 | 做什么 | 看到什么 |
|---|---|---|
| 1 | `docker compose up -d --build` | 三个容器起来（backend / frontend / qdrant） |
| 2 | 等后端健康 | `[OK] backend is live` |
| 3 | 用 `ops_east` 登录 | `[OK] logged in as ops_east` |
| 4 | 生成零售演示数据（233 条现金事件，固定种子） | `[OK] dataset generated` |
| 5 | 激活该数据集 | `[OK] dataset activated` |
| 6 | 真问一句「2月的支付成功金额是多少？」 | 打印答案原文 |

完成后打开 **http://127.0.0.1:5173** ，用 `ops_east` / `demo-ops-east` 登录。

> **诚实说明**：脚本第 6 步打印的就是接口返回的原文。如果没配模型密钥，
> 返回的是脚本化 stub 的答案，脚本会额外打一行 `[!] 本次回答来自脚本化 stub`——
> 演示不会假装真模型答过。

停掉整套：

```bash
docker compose -f infra/compose.yaml down
```

### 方式二：本地开发（要改代码时用）

**环境要求**：Python 3.12+ / Node 20+ / Docker（Qdrant 向量库）。

#### 1. 启动向量库

```bash
docker compose -f infra/compose.yaml up -d qdrant
```

#### 2. 启动后端

```bash
cd backend
python -m venv .venv && source .venv/Scripts/activate   # Windows
pip install -r requirements.lock
```

复制 `.env.example` 为 `.env` 并填入模型配置：

```bash
AIYYKF_MODEL_PROVIDER=openai-compatible
AIYYKF_MODEL_NAME=Anthropic-flash
AIYYKF_MODEL_API_KEY=sk-xxx
AIYYKF_MODEL_BASE_URL=https://api.Anthropic.com
```

> 模型走 OpenAI 兼容协议，Anthropic / GPT 转发 / 本地推理均可接入，
> 换模型只需改这几行——评测体系与模型无关。
>
> Embedding 需单独配置（Anthropic 无 embeddings API）：
> `AIYYKF_EMBEDDING_PROVIDER=openai-compatible` + `AIYYKF_EMBEDDING_BASE_URL` / `_API_KEY` / `_MODEL`
> 留空时知识库走本地 hash-v1 兜底，功能可用、召回质量下降。

启动：

```bash
export PYTHONPATH=backend/src
python -m aiyykf.main          # http://127.0.0.1:8765
```

#### 3. 启动前端

```bash
cd frontend
npm install
npm run dev                     # http://127.0.0.1:5173
```

#### 4. 一键全链路校验

```bash
bash scripts/verify-all.sh              # Linux / CI
powershell -File scripts/verify-all.ps1  # Windows
```

九步同序同语义：装依赖 → 起 Qdrant → 生成数据集 → 全量测试 → 前端构建 → 启服务 → 冒烟问一句。
跳过的步骤标 **SKIP**，**不算通过**。

#### 5. 生成并激活演示数据集

```bash
# 登录（内置演示账号）
curl -X POST http://127.0.0.1:8765/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"permission_admin","password":"demo-admin"}'
```

调用 `POST /api/admin/datasets/jobs` 生成零售演示数据（233 条现金事件，固定种子），
待 `state=succeeded` 后调用 `POST /api/admin/datasets/activate` 激活。
### 演示账号

| 账号 | 密码 | 能力 |
|---|---|---|
| `ops_east` | `demo-ops-east` | 分析、提交反馈、查看历史 |
| `ops_west` | `demo-ops-west` | 分析、提交反馈、查看历史 |
| `content_editor` | `demo-content` | 文档与指标编辑 |
| `technical_reviewer` | `demo-tech` | 技术评审 |
| `permission_admin` | `demo-admin` | 配置发布、身份与授权管理 |

---

## 项目结构

```
aiyykf/
├── backend/src/aiyykf/
│   ├── analysis/      # 受控查询：目录 / 编译器 / 白名单守卫 / 图编排 / 渲染
│   ├── knowledge/     # RAG：切分 / 向量 / 检索 / 重排 / 溯源 / 版本
│   ├── agents/        # 模型网关 / 工具注册 / LangGraph 运行时
│   ├── improvement/   # few-shot 飞轮 / 评测 / 偏好 / 候选发布
│   ├── data/          # 数据生成器 / 校验器 / schema
│   ├── api/           # FastAPI 路由（41 个端点）
│   └── core/          # 契约 / 身份 / 审计 / 预算 / 配置
├── backend/tests/     # 548 个测试
├── frontend/src/
│   ├── app/           # API 客户端 / 契约 / 对话 / 图表规格 / 权限
│   └── features/      # analysis / knowledge / admin / personal
├── assets/
│   ├── catalogs/      # 指标目录（21 指标）+ 服务端策略
│   └── reviewed-corpus/  # 企业制度知识库语料
├── eval/              # dev / holdout / RAG 三套评测集
├── infra/compose.yaml # Qdrant
└── scripts/           # 启动、探针、评测、验收脚本
```

---

## 测试与质量

```bash
# 后端 548 个测试
cd backend && pytest -q

# 前端 52 个测试
cd frontend && npm test
```

覆盖：查询编译与白名单、指标目录校验、权限与数据范围、RAG 检索与版本判定、
模型输出容错（操作符归一化 / 期间自愈 / 指标发现兜底）、评测门禁、反馈闭环。

---

## 诚实的边界

这个项目刻意把「做了什么」和「没做什么」分开说：

- **数据是造的**：233 条现金事件、固定种子生成、2 个月窗口。*数据规模是演示级的，
  但数据工程的做法是生产做法*——校验器不变量、维表建模、生成器可重放。
- **没有真实生产流量**：无并发 / 延迟 / 成本治理经验。few-shot 检索是进程内 SQLite +
  字符重合度，不是向量库集群（知识侧已用 Qdrant + bge-m3）。
- **模型调用是单模型**（deepseek）：多模型路由未做；评测体系设计上与模型无关，换模型即测。
- **单人项目**：没有协作 / Code Review 流程证据。可展示的是独立完成度与测试纪律。

---

## 相关材料

- `docs/interview-pack.md` — 简历 bullets、3 分钟 / 10 分钟面试叙事、追问预判与诚实边界稿
- `../../docs/plans/` — **全部计划文档的唯一编辑源**（08 工程化线 / 09 ChatBI 侧经验兑现 / 10 知识库侧深化）
- `docs/职业前景分析_大数据开发_vs_AI应用开发.md` — 广州/深圳两个市场的岗位前景调研
- `reports/acceptance-matrix.md` — 验收矩阵
- `reports/eval/` — 真实模型评测报告

> **计划文档**：全仓库只有 `docs/plans/` 一个计划目录，没有镜像副本。
> 早期版本把同一批计划文件手工复制在两处、靠脚本单向同步，
> 曾经导致 09 计划静默丢失一整节（T42b 数据产品对外供给）—— 现已合并为单目录单源。
