# AIYYKF — 经营分析与制度问答

## 本机日常使用（2026-11-30）

正式入口：<http://127.0.0.1:5173>。先启动 Docker Desktop，再双击以下文件：

2026-12-01已在 `5993456` 基础上更新金额问法纠错，原卷及原问答保持。当前运行信息以 `infra/serving.local.yaml` 和 [69 纠错记录](../../docs/plans/69-金额查询入口识别与数据范围纠错.md) 为准；此前基础更新见 [68](../../docs/plans/68-最新代码本机更新与三个入口复验.md)。

- [启动并打开页面](start-serving.vbs)
- [查看运行状态](status-serving.vbs)
- [停止服务](stop-serving.vbs)

这些入口使用已部署的镜像和正式数据卷，按向量库、后端、前端顺序启动；停止时反向执行，保留数据。重复启动不会重建容器。需要本机 Python 3，当前已安装。
`start-demo.bat` 和 `stop-demo.bat` 已改为同一套正式服务的兼容入口。开发环境请使用下文开发命令。

不开机自启。正常提问使用原模型连接并计费；启动、停止和状态检查不发起模型请求。部署配置见 [serving.local.yaml](infra/serving.local.yaml)，启停验证与故障处理见 [66 运维记录](../../docs/plans/66-本地启停入口与运行验证.md)。

## 新环境本机开发

仅用于尚未部署本项目的新环境。需要Python 3.12、Node 24和Docker Desktop；已有正式服务的机器继续使用上面的日常入口，避免端口及数据环境冲突。

在仓库根目录打开PowerShell：

```powershell
cd demos/aiyykf
docker compose -f infra/install.local.yaml up -d qdrant
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock
$env:PYTHONPATH = (Resolve-Path backend/src).Path
$env:AIYYKF_CORPUS_PACK = 'enterprise-demo'
$env:AIYYKF_QDRANT_PORT = '36339'
.\.venv\Scripts\python.exe -m uvicorn aiyykf.main:create_app_factory --factory --host 127.0.0.1 --port 8765
```

首次启动无需造数。后台数据页显示“尚未导入数据”，可直接下载模板、上传并确认首次切换。新安装的向量端口为36339；不要把此新环境命令用于已有正式卷。

### 从提交构建新安装镜像

在仓库根目录执行，输出目录必须尚不存在：

```powershell
python demos/aiyykf/scripts/build_release.py --ref HEAD --output var/releases/my-release
```

脚本仅使用该Git提交的归档，忽略工作区未提交内容；写入提交摘要、源文件哈希、构建日志和双镜像ID，不部署、不读取本机密钥或运行卷。镜像标签为 `aiyykf-backend:git-<12位提交>` 和 `aiyykf-frontend:git-<12位提交>`，以输出的release-manifest.json为准。构建依赖Docker及依赖仓库网络，不要求持有本机serving镜像；不承诺不同时间基础仓库变化后的字节级相同镜像。

新环境可将输出中的两镜像标签分别设为 `AIYYKF_INSTALL_BACKEND_IMAGE` 和 `AIYYKF_INSTALL_FRONTEND_IMAGE`，再依次执行：

```powershell
docker compose -f demos/aiyykf/infra/install.local.yaml up -d --no-deps --wait qdrant
docker compose -f demos/aiyykf/infra/install.local.yaml up -d --no-deps --no-build --wait backend
docker compose -f demos/aiyykf/infra/install.local.yaml up -d --no-deps --no-build --wait frontend
```

新安装页面是 http://127.0.0.1:5211 ，后端8899、向量36339，仅监听本机，使用该新项目的独立卷。未配置模型和数据时ready503属于依赖未就绪；live和后台首次导入仍可用。停止使用该配置的stop，不删除数据卷。已有正式实例仍使用5173日常入口；不要用新安装配置替换它。

### 隔离浏览器验收

安装后端锁定依赖及前端npm ci后，在前端目录执行 `npx playwright install chromium`，再回仓库根目录：

```powershell
.\demos\aiyykf\.venv\Scripts\python.exe demos/aiyykf/scripts/run_workspace_browser_tests.py --output var/browser-check/flows
.\demos\aiyykf\.venv\Scripts\python.exe demos/aiyykf/scripts/run_workspace_browser_tests.py --empty --output var/browser-check/first-install
```

脚本使用独立状态、内建生成的CSV测试包及明确离线模型替身；默认后端18876、页面15199。端口占用即退出，不结束占用进程。报告、trace、截图和日志保存在新输出目录，旧截图及正式库不改写。CI执行相同两条命令；通过不等于真实模型或企业用户验收。

保持后端窗口运行，另开PowerShell，在仓库根目录执行：

```powershell
cd demos/aiyykf/frontend
npm ci
npm run dev -- --host 127.0.0.1
```

打开 http://127.0.0.1:5173 ，用 `demo` / `demo` 登录。在管理后台“数据与指标”下载CSV ZIP模板，上传适配后的数据，经校验、预览后确认切换；“制度资料”维护制度，“系统设置”配置自己的模型连接。没有导入数据或配置模型时，ready503不等于进程启动失败。启动命令不自动提问，后续实际提问按供应商计费。

仓库不包含本机已部署的数据、历史、密钥或数据卷，不能把克隆代码等同为恢复本机现有环境。下文旧一键造数、激活HTTP和模型示例保留作历史说明，以本节为当前开发入口。

## 当前产品范围（2026-11-24）

业务入口是经营分析、制度问答；后台是数据与指标、制度资料、问题反馈、系统设置。
现金指标优先，库存按实际数据契约开放。旧 `/assistant` URL 重定向；旧企业助手、办理方案和直接发布/重建等HTTP写入口在正式应用返回410，不再执行。

数据：下载CSV ZIP模板 → 上传校验 → 预览行数与金额 → 确认切换。制度：新增/替换 → 检查并发布；历史日期保留对应有效版本。检索连接：构建候选索引成功后才启用。
账号模板不自动扩大数据或制度读取范围；导出单独授权，反馈证据重新鉴权。原始数据和历史成绩不删除。

产品边界验收见 [F验收](reports/refactor-f/acceptance.md)，分批方案见 [重构总包](../../docs/plans/27-三个入口重构实施总包.md)。本机正式切换已完成，见 [65 执行记录](../../docs/plans/65-正式本地切换执行与验收.md)；它不代表真实企业新问题准确率或用户访谈已通过。

下文保留旧架构、实验与作品集说明；其中“企业助手默认入口”、六项后台、旧API调用和历史通过数属于旧范围，不能作为当前操作指引。历史工程HTTP测试使用 `Settings.for_test(...).legacy_engineering_http=True`；正式 `Settings(...)` 默认为False，环境变量不能启用历史模式。

> **2026-11-23 第一批重构说明**：当前产品目录按身份与数据集契约投影可用指标；
> 非零售企业多主题查询暂不开放在线入口，离线示例与历史证据保留。
> 现金指标优先，库存按地点/商品/范围与期初依据决定可用性。
> 本批未修改三个入口 UI、未切换活动数据库。实际验证与已知基线失败见
> [Refactor A 验收记录](reports/refactor-a/acceptance.md)，下方旧评测数字仍按原日期理解。

> **这不是两个 demo，是一套供数层的两条消费路径。**
>
> 按真实企业分工划界：ChatBI 的供数形态是**明细宽表 + 口径定义 + 查询时聚合**——
> **本项目的责任边界就是这三件**：
> 供数层：明细宽表（一行一笔业务事件，维度拼列，可自由聚合、可下钻）+
> 口径定义（指标目录：结构化聚合/排除/版本链 = 语义层）+
> 发布态 DM 行级视图（宽表拷贝，聚合由受控编译器查询时生成）+
> 指标口径卡与版本链 + 数据标准与质量规则库 + 数据产品契约。
> 消费侧两个 AI 应用：

| 消费口 | 回答什么 | 怎么保证口径一致 |
|---|---|---|
| **模块一 · 经营分析 Agent** | 「2 月净收款多少、哪些渠道在涨」 | 指标口径卡 + **版本链**（M02 v1.0.0 → v2.0.0）+ 跨期漂移拦截 |
| **模块二 · 企业制度 RAG** | 「病假要什么材料、退款怎么算」 | 制度生效区间 + 过渡安排 + **版本上下文声明** |

（UI 上第三个入口「企业助手」是二者的统一提问编排，同屏返回数据 + 制度双块，不改变模块边界。）

> 两个模块**共用同一套口径叙事**：生效版本 / 生效区间 / 状态 / 变更说明 / 审批人。
> 指标口径有版本链，制度条款有生效期 —— 因为它们回答的是同一个问题：
> **「这个数/这条规则，是哪一版说了算？」**

> 换个说法：**8 成 ChatBI 死于口径混乱和黑盒。**
> 这个项目把口径做成**可执行的语义定义**（指标目录的结构化聚合/排除/版本链，
> 受控编译器按定义生成聚合 SQL，结果随行标注当前口径版本）、做成**接口**
> （数据产品卡 + MCP），而不是做成文档。

---

## 一分钟看懂它做了什么

```
明细宽表（cash_events / inventory_events，一行一笔业务事件，维度拼列）
  维度表 dim_*（中文透出）
  ↓
口径定义（指标目录 = 语义层）：结构化聚合 / 排除条款 / 版本链（变更历史）
  只按当前版出数 —— 全期间同一口径，天然可比
  ↓
DM 行级视图 dm_cash / dm_inventory（宽表拷贝，不聚合）
  ChatBI 唯一入口：缺视图就失败关闭，
  视图被改写报 DM_VIEW_DRIFT，绝不回退物理表
  ↓
受控编译器：按口径定义生成聚合 SQL（查询时 GROUP BY / SUM(CASE…)）
  模型只产意图，不写 SQL
  ↓
指标目录（21 指标 · 5 主题域 · 口径卡 · 版本链 · 归口与审批人）
  ↓
质量规则库（12 条 · 10 条阻断激活 · 7 条数据标准）
  ↓
数据产品卡（4 张 · 口径版本 + 质量门禁 + 新鲜度）
  ↓
━━━━━━━━━ 【消费侧】━━━━━━━━━
  ├─▶ 模块一 经营分析 Agent（受控问数，六段式回答 + 口径卡）
  ├─▶ 模块二 企业制度 RAG（版本上下文 + 引用溯源）
  └─▶ 企业助手（统一提问编排，数据 + 制度同屏）
  ↓
MCP 端点（任意 agent 都能调用同一套语义层）
```

---

## 核心设计（每条都有实测证据）

| 设计 | 解决的问题 | 证据 |
|---|---|---|
| 模型不写 SQL，只产意图 | 口径每次生成都可能略不同 | 指标目录编译 + sqlglot 白名单 + EXPLAIN 预检 + 只读连接 |
| ChatBI 只读已发布 DM 视图 | 旧库回退物理表、视图被悄悄改写 | 编译产物 `layer=dm`；缺视图 `DM_UNAVAILABLE`；定义指纹不符 `DM_VIEW_DRIFT` |
| 口径做成可执行定义 | 文档写的和算的不一致 | 指标目录 computation/排除条款被编译进查询 SQL，独立对拍分毫不差；结果标当前版本，版本链=变更历史 |
| 口径版本链 + 跨期漂移拦截 | 口径变了还给你两个裸数字 | 跨变更点必给警告 + 三选一 |
| 口径是目录的结构化投影 | 模型自己描述口径 = 幻觉 | 六段式 prompt 硬约束；口径原文带版本号、纳入排除、审批人 |
| 质量规则带编号/级别/理由 | 「凭什么拦我」 | 后台质量报告页每条规则可追到 YAML 定义 |
| 数据产品卡声明口径版本 | 契约在骗下游 | 声明版本集合必须 ⊇ 实际服务的版本集合，漏一个即拒 |
| 制度按今日解析生效版本 | 废止制度被当现行制度引用 | 修复前混合检索，修复后废止版本进 `stale_refs` 并附原因 |
| 数据范围在 SQL 层强制注入 | 越权 | 地区身份只能看自己的数据，无 region 列的数据集直接拒绝执行 |

---

个人项目 · Python 3.12 / FastAPI / LangGraph / React / TypeScript / Qdrant

![受控查询问数界面：六段式回答 + ECharts 渠道对比图](docs/screenshot-analysis.jpg)

---

## 目录

- [一分钟看懂它做了什么](#一分钟看懂它做了什么)
- [核心设计（每条都有实测证据）](#核心设计每条都有实测证据)
- [为什么不做 text-to-SQL](#为什么不做-text-to-sql)
- [系统架构](#系统架构)
- [两个模块怎么连成一条线](#两个模块怎么连成一条线)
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

**数据侧**：明细宽表由可重放造数脚本种入（固定种子）——`cash_events` / `inventory_events` 一行一笔事件（维度拼列，可自由聚合、可下钻）+ 四张维度表（地区 / 分公司 / 门店 / 商品）。没有加工链、没有口径表：DM 行级视图做消费边界，指标聚合由受控编译器按指标目录的口径定义**查询时**生成。作品集展示的供数层职责就是这三件：**明细宽表、口径定义、查询时聚合**。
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

### C05：同一答案的单一结果身份

一次提问可能触发多次受控查询（探索/缓存命中），但**答案只有一个结果身份**：

| 字段 | 语义 |
|---|---|
| `answer_result_id` | 答案锚点结果 id；facts / result_evidence / work_package / chart 统一用它 |
| `tool_summaries[].role=answer` | 锚点那次查询，保留 `result_id` |
| `tool_summaries[].role=supporting` | 其余查询（含缓存命中）：id 移到 `related_result_id`，**值保留**（审计不丢） |
| `related_result_ids` | 去重有序的旁证 id；缓存命中复用同 id 时不新增 |

载荷里 `result_id` 恰好一个取值 —— 探针与前端不再被多查询串 run；
每次工具调用的来龙去脉仍可从 related 侧完整归因。

### 7. 企业助手：统一提问，同屏数据 + 制度

一个输入框解决「数字 + 规矩」两类问题，不用先想清楚该去哪个页面。

```
用户提问
   │
   ├─ 路由（规则优先）：data / knowledge / combined / clarification / unsupported
   │
   ├─ 数据侧：受控查询（16 个企业主题 / 96 个指标 + 受治理零售指标目录，与 /analysis 同口径；整数分、左闭右开）
   └─ 制度侧：授权语料检索（100 篇 / 12 类，带 doc_id + version）
   │
   ▼
同一回答：业务数据块 + 制度依据块 + 限制与待核查
```

| 约束 | 实现 |
|---|---|
| 数字只由程序算 | 数据块来自受控查询，模型不改数字 |
| 缺失不补 0 | 无数据 → `no_data` + `facts=null`，前端显示 `—` |
| 单侧失败如实说 | `status=partial`，失败侧明确标注不可用 |
| 两侧分别鉴权 | 数据要 `run_analysis`+`data_scopes`，制度要 `doc_scopes` |
| 注入不改路由 | 文档正文与用户注入文本都改变不了路由与权限 |
| 零泄漏 | 出站统一清洗 SQL / 物理表名 / 路径 / 凭据 |
| 说人话也能查 | 期间支持 上月/本月/今年/去年/本季度/上季度/最近N个月/2月（当年）/1月至2月/2026-02/2026年2月/2026年1月至2月；「各月」→按月序列、「各部门」→部门分组、「前五」→Top 5 |
| 缺信息就问，不硬猜 | 缺期间或指标 → clarification（附可操作示例），不把内部错误码抛给用户；一侧能答一侧待补 → partial，不吞掉能答的部分 |

制度侧还有两条硬规则：**点名但无权的文档明确拒绝**（不拿相近文档顶答），**话题命中 ≠ 动作覆盖**（问「停车位怎么分配」不会用只讲「停车登记」的制度作答）。

### 8. 图表：能出什么、什么时候出

| 形态 | 何时使用 | 硬规则 |
|---|---|---|
| **KPI 卡** | 单值（chart_hint.kind = kpi） | 只显示数字 + 单位 + 期间，不强造图 |
| **折线** | 时间轴分组（trend） | 缺失月份留空，不补 0 |
| **柱状** | 分类分组（category） | Top N 必须写明省略了多少条 |
| **饼/环** | 占比语义、无负值、单系列 | 负值 → 禁用并回退柱图（占比无意义） |
| **表格** | 明细、形状不符、用户主动切换 | 主表/明细粒度分开，不与明细 JOIN 二次求和 |
| **地图** | **未做** | 无合规底图 + 地区编码未归一，不拿示意图冒充地图 |

- 选图由后端 chart_hint（kpi / trend / category + grain + has_negative）驱动，**前端不按标签猜**；没有 hint 时保持柱/表
- 混合单位不得共用同一数值轴；单点数据不出饼图
- 用户可在图表右上角手动切换（柱 / 折线 / 饼 / 表格），个人偏好可设默认，运行时不适用自动回退并说明原因

---

## 两个模块怎么连成一条线

三种连法，从「一次问完」到「分开深挖」：

1. **企业助手（默认入口）**：一个问题同时要数字和制度时，路由在服务端分别调用数据查询与制度检索，同屏返回，不要求用户跳页；
2. **显式预填跳转**：在分析页点「📚 查相关制度」带问题跳到制度页，或反过来带主题跳到分析页；
3. **各自深入**：`/analysis` 改筛选、看图表、钻取明细；`/knowledge` 按部门浏览制度全文与版本历史。

两个模块在服务端**不互调对方的 Agent**，共享同一套口径叙事；组合只在企业助手的编排层发生。

### 连动方式：显式预填跳转

在经营分析页的问题下方点「📚 查相关制度」，会带着当前问题跳到制度问答页：

```
经营分析页                                        制度问答页
  │                                                 │
  │  2 月净收款 8,000,000 分（口径 v2.0.0）          │
  │                                                 │
  │  📚 查相关制度 ──────────────▶ /knowledge?q=...&prefill=1
  │                                                 │
  │                                    📌 已从经营分析预填问题
  │                                                 │
  │                          回答 + 版本上下文卡（按哪一版制度作）
  ▼                                                 ▼
回来追问「退款口径今年变过吗？」
  → 命中 T32 版本链：v1.0.0 → v2.0.0，生效 2026-02-01，审批人 营销总监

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
| holdout | 20 题 | 期望值以 **SHA256 哈希**存独立文件（防泄题），题目本身不含答案 | **20/20**（2026-11-10 实跑并当日修复 A13 证据误判；修复前 19/20×3） |
| dev | 40 题 | 题目内联期望值，按题型（单值 / 期间 / 拒绝 / 制度引用）分组出分项报告 | **40/40**（2026-11-10 实跑） |
| RAG 引用 | 36 题 | 按 **doc_id 引用判定**，非文本匹配 | **36/36**（2026-11-10 实跑并当日修复 rag-dev-017 门禁误拒与 rag-dev-009 打包窗口挤占；embedding=bge-m3；历史 E0-bm25 36/36 为不同检索口径，不择优并列） |
| 企业知识 | 60 题 | 12 类各 4 条 + 跨文档 6 + 无答案 6，按 doc_id 引用判定 | **60/60**（2026-11-10，企业包 100 篇；含权限拒绝与动作覆盖两类负例） |
| 企业数据 | 24 题 | 16 主题中 12 个主题，期望值经干净 CSV 独立求和对齐后冻结 | **24/24**（2026-11-10） |
| 企业组合 | 12 题 | 一句话同时含数据与制度意图，断言两侧都命中 | **12/12**（2026-11-10） |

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
| `demo` | `demo` | 统一演示账号：分析/知识/历史/反馈/文档/评测/后台（含只读），CN-ALL + 显式九文档 scope |

> 其余种子账号（`ops_east` / `ops_west` / `content_editor` / `technical_reviewer` /
> `permission_admin`）**仅测试夹具**（E2E/权限测试依赖，不得删除），**UI 不再展示**。

| 账号 | 密码 | 能力 |
|---|---|---|
| `ops_east` | `demo-ops-east` | 分析、提交反馈、查看历史（测试夹具） |
| `ops_west` | `demo-ops-west` | 分析、提交反馈、查看历史（测试夹具） |
| `content_editor` | `demo-content` | 文档与指标编辑（测试夹具） |
| `technical_reviewer` | `demo-tech` | 技术评审（测试夹具） |
| `permission_admin` | `demo-admin` | 配置发布、身份与授权管理（测试夹具） |

---

## 项目结构

```
aiyykf/
├── backend/src/aiyykf/
│   ├── analysis/      # 受控查询：目录 / 编译器 / 白名单守卫 / 图编排 / 渲染
│   ├── knowledge/     # RAG：切分 / 向量 / 检索 / 重排 / 溯源 / 版本
│   ├── agents/        # 模型网关 / 工具注册 / LangGraph 运行时
│   ├── improvement/   # few-shot 飞轮 / 评测 / 偏好 / 候选发布
│   ├── data/          # 造数脚本（种明细宽表+口径表）/ DM 视图 / 校验 / schema
│   ├── api/           # FastAPI 路由（含 M1 语义资产/发布 API）
│   └── core/          # 契约 / 身份 / 审计 / 预算 / 配置
├── backend/tests/     # 2150 collected（2150 passed / 2 条环境性失败）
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
# 后端全量：2150 collected / 2150 passed / 0 failed
cd backend && pytest -q

# 前端 166 个测试（20 文件）
cd frontend && npm test
```

覆盖：查询编译与白名单、指标目录校验、权限与数据范围、RAG 检索与版本判定、
模型输出容错（操作符归一化 / 期间自愈 / 指标发现兜底）、评测门禁、反馈闭环、
M1 语义资产/发布闭环与业务答案工作包。

> 当前数字（2026-11-10 终版实测）一律取自 `docs/FACTS.json`（单一事实源）；后端 2 条失败为
> `tests/test_data_worker.py` 已知环境性失败（master 同样失败），非产品回归，详见
> `reports/m1/acceptance.md`。

---

## 诚实的边界

这个项目刻意把「做了什么」和「没做什么」分开说：

- **数据是造的**：233 条现金事件、固定种子生成、2 个月窗口。*数据规模是演示级的，
  造数脚本只是可重放的演示种子*（不作为作品集卖点）；
  **生产级做法展示在供数层**——明细宽表建模、口径定义（结构化聚合/排除/版本链）、
  质量规则阻断、数据产品契约、DM 发布守卫。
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
