# AIYYKF 双Demo实施总计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 本次仅交付计划；实施时依当前用户授权决定执行方式，不默认派生子Agent。

**Goal:** 做出面向业务可用、本人能够解释修改和排错的“全渠道零售经营分析Agent＋企业制度RAG Agent”，用于AI应用开发求职展示。

**Architecture:** 一个应用、两个独立Agent、两个业务工作台、一个共享管理后台。LangGraph是唯一正式Agent运行时；QuerySpec是唯一业务查询路径。普通程序负责授权、金额、SQL、预算、引用、版本与发布校验，模型根据工具观察决定继续查询、补查、澄清或结束。

**Tech Stack:** Python 3.12、FastAPI、Pydantic、HTTPX、LangGraph与SQLite checkpoint、SQLite、SQLGlot、Qdrant Server、真实embedding/BM25/rerank；前端React＋TypeScript＋Vite＋React Router＋ECharts；pytest、Vitest、Playwright。具体依赖/镜像版本在T01兼容验证后锁定，不使用浮动latest交付。

**Spec:** 当前规格由[v9最终定案](../../../../artifacts/aiyykf-decision-closure-council-20261016-v9/剩余分歧最终定案.md)、[v8业务蓝图](../../../../artifacts/aiyykf-scope-expansion-council-20261016-v8/最终扩展蓝图与分歧记录.md)、[v11学习路线](../../../../artifacts/aiyykf-ai-app-interview-council-20261017-v11/AI应用Demo学习与面试最终路线.md)及[已选效果图说明](../../../../artifacts/ui-concepts-v1/README.md)共同组成；本计划将其收敛为可执行契约。

日期：2026-10-17。状态：**计划完成，尚未实施**。当前`demos/`无产品代码。本次未安装依赖、启动服务、调用业务模型、生成业务数据或执行产品测试。

## Global Constraints

- 一个产品、经营分析与制度办理两个工作台、六个后台入口；无Agent到Agent调用。
- 行业为家居日用品全渠道零售/分销，首版最少两个库存地点；九类制度均有代表资料及可答任务。
- 人民币整数分、数量整数件、`Asia/Shanghai`、左闭右开期间；库存是时点量，资金与实物分别核验。
- 普通授权明确只读请求自动执行；真实歧义才澄清，业务不审SQL。首版不实现grounded_sql及其预留开关。
- LangGraph唯一正式运行时；图状态、生成job、个人偏好分别存储；不把图当造数调度器。
- 同步造数核心＋Web单个本地任务子进程＋持久状态；不引入队列平台，不承诺自动续跑或exactly-once。
- 真实Qdrant Server、embedding、两种切块、上下文组装、E0–E3真实对照均是完整版必需项。
- 反馈不是自动训练；会话纠正、个人偏好、共享事实、代码缺陷分别处理，验证后发布。
- 沿用浅色、青绿色、深色文字效果图；后台采用`03-admin-v2.png`。图中数字、制度、绿勾不是产品实测。
- 所有公司/人员/单据/制度均为虚构合成示例；业务工具不读隐藏expected、评测标签、密钥或任意文件。
- Python/API/Agent/RAG/质量交付是学习主线；影刀为独立扩展R，不挤掉核心能力。

## Review Focus

1. 跨期退款/多对多join：不能漏退款、重复计算或把净收叫利润；归T05/T06测试。
2. 页面改条件后迟到响应：不能用旧图配新条件，不能跨会话复用结果；归T15测试。
3. 索引/制度升版与权限撤销：旧checkpoint、缓存、引用下载不能绕过当前权限；归T04/T10/T12测试。
4. 取消成功竞争/崩溃READY残片：不能误标成功或激活半套数据；归T03/T13测试。
5. 用户纠正与检索评测：不能未经核验全局记忆，不得把隐藏答案泄漏给Agent；归T12/T17测试。

## 1. 计划包与阅读顺序

|文件|实施责任|任务|
|---|---|---|
|[01 共享底座与数据](./01-共享底座与数据实施计划.md)|环境、身份/契约、事件数据、生成job、模型图底座、发布与纠错|T01–T04、T13、T19|
|[02 ChatBI](./02-ChatBI经营分析实施计划.md)|指标、QuerySpec、只读执行、真实Agent、图表事实|T05–T08|
|[03 制度RAG](./03-企业制度RAG实施计划.md)|九类语料、切块、向量生命周期、检索、上下文、知识Agent|T09–T12|
|[04 界面](./04-界面与交互实施计划.md)|效果图映射、两工作台、六后台、配置/纠错/运行体验|T14–T16|
|[05 验收与学习](./05-验收与学习证据计划.md)|自动/真实模型/人工分层验收，独立题集和求职证据|T17–T18|
|[06 影刀扩展](./06-影刀数据来源扩展计划.md)|主链完成后的真实来源回采、候选验证与导入|R01|

本目录是当前实施入口；旧`求职材料/`及历轮讨论保留历史，不在其中夹入另一份正在执行的计划。遇到冲突：本包具体契约→v9已定四项→v8范围→v11学习目标→旧计划；新的范围变更必须记录原因及影响，不能暗删真实Agent/检索实验等核心项。

## 2. 交付效果

### 经营分析完整演示

业务问“上月净收为什么下降，主要哪个渠道？”→模型查指标和期间→程序受控执行→模型观察下降结果，选择渠道分解/必要下钻→页面展示数值、统计贡献、中文口径、来源与继续问入口。用户改“只看线上”后，图表/解释同版本更新。无下降时如实说上升或持平，不强套效果图故事。

### 制度办理完整演示

业务问“退货已到仓，为何还不能上架，应该怎样办理？”→检索仓储/售后制度→发现缺少适用事件或条款则补查/短澄清→展示有引用的步骤、材料和缺项→点击原文高亮→复制本地草稿。请假/考勤/报销均有代表任务，不能只做营销制度后称全面。

### 后台改进完整演示

业务指出错误→本次重答与共享修复分开→维护者核验根因→改候选指标/文档/检索/配置或关联代码修复→原例＋改写＋相邻反例＋相关基线回归→有权激活精确版本→新会话复测，恢复旧会话检查依赖。页面分别显示“已提交”“本次已纠正”“共享候选待发布”“已发布”。

## 3. 技术与文件边界

产品将建立在`demos/aiyykf/`，不放入含讨论CLI依赖的`artifacts/**/runtime/`。

```text
demos/aiyykf/
  backend/pyproject.toml, requirements.lock, src/aiyykf/, tests/
    src/aiyykf/core/          settings, identity, contracts, releases, audit
    src/aiyykf/data/          schema, generator, validators, jobs, worker, fixtures
    src/aiyykf/agents/        model_gateway, registry, runtime, checkpoint
    src/aiyykf/analysis/      catalog, query_spec, compiler, executor, graph, render
    src/aiyykf/knowledge/     corpus, splitters, vector, retrieval, context, citations, graph
    src/aiyykf/improvement/   feedback, preferences, candidates, evaluation
    src/aiyykf/api/           auth, runs, analysis, knowledge, admin
  frontend/package.json, package-lock.json, src/, tests/
    src/app/                 router, shell, api, session, tokens.css
    src/features/            analysis, knowledge, agents, datasets, assets, feedback, releases, runtime
  assets/                    reviewed-corpus, catalogs, scenario-configs (non-secret)
  eval/                      dev cases, protected holdout, independent expectations
  infra/compose.yaml, .env.example
  scripts/                   check-environment.ps1, start-local.ps1, verify-core.ps1
  reports/                   runtime verification and human acceptance (not prefilled)
```

`var/`运行数据、`.venv/`、`.env`、provider密钥、影刀下载原件及评测保留答案不进公开Git。业务SQLite每候选一文件且激活后只读；`app_state.sqlite`存身份、job、反馈、发布清单，`checkpoints.sqlite`由持久适配管理；Qdrant数据单独持久卷。个人偏好不用整个LangGraph checkpoint替代。

React/TS是本计划的新落地选择：两个结果工作台、六后台、候选/发布/任务状态需要共享类型与组件；已有Node可用于实施前核验。旧环境文档的原生HTML/JS是候选而非已开发基线，此处不维护两套前端。先React Router＋fetch和局部状态，不额外搭状态管理平台。

```mermaid
flowchart LR
  UI[React 两工作台与后台] --> API[FastAPI 身份与接口]
  API --> AR[分析图 LangGraph]
  API --> KR[知识图 LangGraph]
  AR --> QS[QuerySpec 只读工具]
  QS --> DB[激活业务SQLite]
  KR --> RET[检索与原文工具]
  RET --> QD[Qdrant与文档快照]
  API --> ST[app_state与发布清单]
  AR --> CP[SQLite checkpoint]
  KR --> CP
  API --> JOB[单子进程 同步生成核心]
  JOB --> CD[隔离候选数据集]
```

## 4. 按可运行切片推进

|阶段|任务/依赖|完成时能演示|当时不能冒称|
|---|---|---|---|
|M0 契约与最小贯通|T01→T02，T04最小模型往返|登录、受控小工具、真实模型工具反馈、基本页面骨架|完整Agent/RAG已完成|
|M1 可信数据与查询|T03核心数据→T05→T06；T03补全job|toy手算、全链事件、受控查数、失败/取消隔离|固定查询接口就是自主Agent|
|M2 经营Agent|T04完整恢复→T07→T08，T14/T15同步接入|结果驱动比较/下钻、图文绑定、来源和反馈|统计贡献就是因果根因|
|M3 知识Agent|T09→T10→T11→T12，T15知识页接入|九类资料、真实向量/两切块/E0–E3、引用与办理任务|向量库装好就代表RAG有效|
|M4 后台闭环|T13→T19→T16，依赖两Agent与资产契约|配置沙盒、生成器、纠错、评测发布、权限排障|聊天自动训练或共享修复无需发布|
|M5 作品验收|T17→T18|自动检查、真实模型报告、页面人工验收、本人现场改动|自动绿灯等于本人掌握/所有场景可靠|
|R 来源扩展|R01，M5后单独验收|影刀真实回采到候选并复用分析|普通CSV导入等于影刀运行通过|

任务编号用于查找，执行按依赖；T14页面骨架可在契约确定后提早做，模型最小往返也应尽早验证。不存在先学完一整套教材才可动手的门槛；无承诺开发天数、学习期限或求职结果。

文档中产品路径均相对`demos/aiyykf/`；`python -m pytest …`的工作目录为其中`backend/`，`npm/npx …`为`frontend/`。项目脚本的路径、参数在所属任务创建后才可执行；当前不是可直接运行的现成项目。每个切片先写有意义的失败检查，再实现、验证、审阅diff并记录提交；不要为纯布局样式写镜像实现的测试。

## 5. 实施前环境与完成标准

T01先复核本机解释器、Node、Docker Server、磁盘和供应商能力；旧环境检查只作线索。文本模型、embedding、rerank分别确认授权/能力，讨论用MiMo连通不等于业务工具链验收。选定一个可用文本连接、一个embedding和一个rerank profile；若未提供有效凭据则相关真实验收保持未完成，离线桩不冒充。

交付须同时有：可复现启动方式、锁定依赖、两业务端和六后台完整状态、全域toy/场景、真实模型与检索记录、独立验证、权限/恢复/纠错回归、人工截图与本人修改证据。性能和答案质量按[05](./05-验收与学习证据计划.md)的协议记录，不能移用历史10题成绩。

## 6. 官方机制依据与本轮核验

本轮查阅：[React组件与状态拆分](https://react.dev/learn/thinking-in-react)、[FastAPI lifespan](https://fastapi.tiangolo.com/advanced/events/)、[LangGraph持久化](https://docs.langchain.com/oss/python/langgraph/persistence)、[Qdrant服务快速入门](https://qdrant.tech/documentation/quickstart/)。仅采用机制，不把文档示例当本项目兼容实测；具体API签名在T01按锁定版本核验。

[计划包校验](./plan-validation.json)只检查文件、链接、任务依赖与历史源文件未变；产品自动测试、真实模型、人工验收分别在实施后记录。本次不延续外部模型讨论，没有新增小米请求。
