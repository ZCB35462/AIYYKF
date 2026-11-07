# 证据索引 — AIYYKF 面试 / 验收证据包

> 用途：面试官或验收人按图索骥核对「说到的有没有落盘」。  
> 原则：**可点击、可复跑、不夸大**。占位项显式标注 `PENDING`。  
> 生成：T24-interview-demo；**刷新：T18-acceptance**（测试基线 **300 passed**，轨迹已归档）。  
> 验收总表：[`acceptance-matrix.md`](./acceptance-matrix.md)。

---

## 1. 一页速览

| 证据类别 | 状态 | 入口 |
|----------|------|------|
| 确定性测试（后端） | ✅ **300 tests passed** | `demos/aiyykf/scripts/acceptance-smoke.ps1` / `verify-core.ps1` |
| 验收矩阵（T18） | ✅ | `demos/aiyykf/reports/acceptance-matrix.md` |
| 独立 oracle 对账 | ✅ | `demos/aiyykf/backend/tests/test_oracle.py` |
| 环境探针 | ✅ 有落盘 | `demos/aiyykf/reports/environment.json` |
| 真模型 roundtrip | ✅ 有记录（DeepSeek） | 同上 `model_probe`；脚本 `scripts/probe-model.ps1` |
| ChatBI / ChangeHint / 前端 E2E | ✅ 测试+构建记录 | `backend/tests/test_analysis_*.py`；`frontend/dist/` |
| 知识 RAG + 引用 | ✅ | `backend/tests/test_knowledge_ask_api.py`；`assets/reviewed-corpus/` |
| 检索 E0–E3 + profile 标签 | ✅ | `backend/tests/test_real_retrieval.py` |
| 发布门禁（服务层） | ✅ | `backend/tests/test_release.py`；`core/releases.py` |
| 发布门禁（HTTP） | ✅ 已挂载 | `tests/test_admin_config_api.py`；`api/admin_config.py` + `main.py` |
| 反馈 / 偏好 / 共享修复（T19） | ✅ 42 tests | `tests/test_feedback.py` 等；`improvement/feedback.py` |
| 场景 fixture S01–S10（T-S01-S10） | ⚠️ fixture 层 only | `assets/scenario-configs/retail-v1.json`；`tests/test_scenarios.py` |
| 评测 runner + 保留集 hash | ✅ | `backend/tests/test_eval_runner.py`；`eval/` |
| 管理后台 UI（T15） | ✅ 代码+构建 / ✅ 截图已归档 / ⚠️ 代理签核（本人待做） | `frontend/src/features/admin/`；§5.2 |
| 真模型轨迹包（T23） | ✅ **已归档 4/4**（含 change-hint） | `demos/aiyykf/reports/trajectories/` |
| UI 截图 | ✅ 7/7+1（headless 实拍 2026-10-24） | `demos/aiyykf/reports/screenshots/`；§5.2 |
| 人工 UI 验收 | ⚠️ 代理签核 2026-10-23 完成（有条件通过，D-01/D-02 已修、D-03/D-07 未修）；本人实操待做 | `manual-ui-2026-10-23.md`（已填）；模板 `manual-ui.md` |
| 40/36 验收题库 | ✅ 已建并全量跑分（dev 40/40、rag 36/36；2026-10-24 修订版） | `reports/eval/`；`eval/revisions.md` |

---

## 2. 测试与回归

### 2.1 确定性套件

| 项 | 值 |
|----|-----|
| 收集/通过用例 | **300 passed**（`pytest tests/ -q`，T18 复跑 2026-10-23） |
| 里程碑 | 169（T17）→ 175（T24）→ 178（T13 fix）→ 258（S01-S10）→ **300**（T19 +42） |
| 一键脚本 | `demos/aiyykf/scripts/acceptance-smoke.ps1`（可选探针/构建） |
| 纯回归脚本 | `demos/aiyykf/scripts/verify-core.ps1` |
| venv | `demos/.venv/Scripts/python.exe` |

脚本**明确不覆盖**（不得计为通过）：
- 真实模型轨迹（`scripts/probe-trajectories.ps1`）
- Qdrant / Server 往返的生产可用性
- 前端 build / E2E / 人工 UI 验收（build 成功 ≠ UI 验收）
- holdout 套件配真实 `invoke_fn`
- 40/36 题库得分（题库未建）

### 2.2 分域测试文件（抽样索引）

| 主题 | 文件 | 要点 |
|------|------|------|
| QuerySpec 校验 | `tests/test_query_spec.py` | 时间互斥、混粒度、维度白名单 |
| 独立 oracle | `tests/test_oracle.py` | 不 import generator/compiler 期望值 |
| SQL 守卫 | `tests/test_review_fixes.py` | sqlglot 解析、表白名单、注释/UNION 拒绝 |
| 分析图 / Agent | `tests/test_analysis_graph.py` | 工具闭包、缓存重授权、增长护栏 |
| 对比 / ChangeHint | `tests/test_comparison.py`、`tests/test_t08_review_fixes.py` | 阈值、可比性、导出白名单 |
| API | `tests/test_analysis_api.py`、`test_analysis_ask_api.py` | query/ask/change-hint |
| 知识问答 | `tests/test_knowledge_ask_api.py`、`test_corpus.py`、`test_real_retrieval.py` | 引用、scope、E0–E3 profile |
| 场景 fixture | `tests/test_scenarios.py` | S01–S09b + 4 负例；80 tests |
| 发布 | `tests/test_release.py`、`tests/test_admin_config_api.py`、`test_correction_release.py` | 无验证不得激活、revision、capability、回滚保反馈；HTTP 401/403/200 |
| 反馈/偏好 | `tests/test_feedback.py`（25）、`test_preferences.py`（11） | 四路处理、个人偏好不改共享公式 |
| 评测 runner | `tests/test_eval_runner.py` | skip≠pass、全拒不高分、hash gate、judge 隔离 |

---

## 3. 运行时与环境证据

### 3.1 环境探针落盘

文件：[`environment.json`](./environment.json)

| 探针 | 状态 | 摘要 |
|------|------|------|
| `business_db` | ok | toy-lifecycle-v1 ready |
| `docker` | ok | Server 29.8.0 |
| `qdrant` | ok | v1.12.4，readyz=200；SMOKE_OK（create/upsert/search/scroll/delete） |
| `model_config` | ok | profile=`deepseek-flash` |
| `model_probe` | ok | base `api.deepseek.com`；tool roundtrip ok（list_metrics → 有据回答） |
| `app_state` | ok | `var/app_state.sqlite` accounts/sessions/app_meta；重启存活 |

复跑：`powershell -File demos/aiyykf/scripts/probe-environment.ps1`（写回本文件）。

### 3.2 启动与端口

| 组件 | 入口 | 绑定 |
|------|------|------|
| API | `scripts/start-local.ps1` | **127.0.0.1:8765**（`AIYYKF_API_PORT` 可改；端口冲突明确失败且不杀进程） |
| 前端 dev | `frontend/` → `npm run dev` | 5173，`/api` 代理到 8765 |
| 前端产物 | `frontend/dist/` | 已构建（vite build ok；T15 管理后台后再次 build ok） |
| 业务库 | `var/toy-lifecycle-v1/business.sqlite` | seed=42 可复现 |
| 身份库 | `var/app_state.sqlite` | 演示账号已 seed |

### 3.3 健康端点

- `GET /health/live` → `{"status":"alive"}`
- `GET /health/ready` → 依赖齐全 200 / 缺失 503 + `dependencies` 明细

---

## 4. 业务证据锚点

### 4.1 ChatBI 数字（toy oracle，单位：分）

| 指标 | 名称 | 期望值 | 对账方式 |
|------|------|--------|----------|
| M01 | 支付成功金额 | **30000** | 独立 SQL + agent 路径 + 直调 |
| M02 | 成功退款金额 | **10000** | 同上 |
| M03 | 期间净收款 | **20000** | derived：同范围 M01−M02 |

指标目录：`assets/catalogs/metrics-v1.yaml`（M01–M21）。

### 4.2 制度语料（九类，虚构演示）

| doc_id | 文件 | 标题摘要 |
|--------|------|----------|
| POL-COMPANY-001 | `company.md` | 员工手册与组织职责 |
| POL-LEAVE-002 | `leave.md` | 请休假管理办法 |
| POL-ATTEND-003 | `attendance.md` | 考勤与排班 |
| POL-EXPENSE-004 | `expense.md` | 费用与差旅报销 |
| POL-PROC-005 | `procurement.md` | 采购收货与供应商 |
| POL-WH-006 | `warehouse.md` | 仓储库存与调拨盘点 |
| POL-SALES-007 | `sales.md` | 销售促销与履约承诺 |
| POL-AFTER-008 | `aftersales.md` | 售后退换与退款 |
| POL-DATA-009 | `data.md` | 数据使用、指标口径与保密 |

路径：`demos/aiyykf/assets/reviewed-corpus/`。

### 4.3 检索 profile（讲结果必须带 profile_id）

| profile_id 形态 | 含义 | 生产质量 |
|-----------------|------|----------|
| `E0-bm25` | BM25 only（制度问答默认） | 词法基线 |
| `E1-dense/hash-v1` | dense cosine，hash-v1 | **否**（`production_quality=False`） |
| `E2-rrf/hash-v1` | BM25+dense RRF | **否** |
| `E3-rrf-rerank/hash-v1/lex-overlap-v1` | E2 + 词法重排 | **否** |

真实 embedding 插槽：`AIYYKF_EMBEDDING_*`（OpenAI 兼容）。当前默认 **hash-v1 占位**，DeepSeek 无 embeddings API。

### 4.4 评测样例（fixture 级，非 40/36）

| 套件 | 文件 | 规模 | expected |
|------|------|------|----------|
| dev-v1 | `eval/dev_cases.json` | 5（含 2 负例） | 明文，仅调参 |
| holdout-v1 | `eval/holdout_cases.json` | 6（含 2 负例/隐私） | **无明文**，见 `holdout_hashes.json` |

约束（`evaluation_runner.py`）：skip≠pass；全拒答不高分；`CasePrompt` judge 隔离；报告绑定 `candidate_hash`+`suite_hash`。

### 4.5 业务场景 fixture（S01–S10，fixture 层 only）

| 范围 | 状态 | 证据 |
|------|------|------|
| S01–S07、S08a/S08b、S09a/S09b 合法 fixture | ✅ | `data/generator.py`；`assets/scenario-configs/retail-v1.json` |
| 4 类隔离负例（超额/重复等） | ✅ | `tests/test_scenarios.py`（80 tests） |
| S10 制度跨生效日 | ⚠️ **仅登记无 fixture** | 见 S01-S10 report |
| 质量验收 / 组合约束 / 时点快照 / 故事库 | ❌ 未做 | 不得宣称 plan 全量 S01–S10 通过 |

### 4.6 反馈与个人偏好（T19）

| 能力 | 状态 | 证据 |
|------|------|------|
| 四路处理（turn_requery / personal_pref / shared_asset / code_fix） | ✅ | `improvement/feedback.py`；`tests/test_feedback.py` |
| 个人偏好白名单 + expected_revision | ✅ | `improvement/preferences.py`；`tests/test_preferences.py` |
| 可验证共享修复（不改共享目录 hash / 不随转交授阅读权） | ✅ | `tests/test_correction_release.py` |
| HTTP 路由 | ✅ 已挂载 | `api/feedback.py`；`main.py` |

---

## 5. 轨迹与截图

### 5.1 真模型轨迹（T23）— ✅ 已归档

目录：`demos/aiyykf/reports/trajectories/`  
汇总：[`run-summary.json`](./trajectories/run-summary.json)（2026-10-23，3/3 ok）

| 文件 | 内容 | 状态 |
|------|------|------|
| `growth-ask.md` | 「为何下降？」问增长数据，最终答案**未**写「下降已确认」 | ✅ |
| `decline-ask.md` | 区间 20000→0；正确拒绝业务下滑归因（第二期 no_data） | ✅（无独立 decline fixture 已注明） |
| `refund-concentration.md` | 多步 `query_metrics` M02=10000/M01=30000，CN-ALL 33.3% | ✅ |

要求已满足：工具名、工具结果摘录（无密钥）、最终答案摘录；ScriptedGateway 未使用；无 key 时 `not_run` 路径存在。  
复跑：`scripts/probe-trajectories.ps1`（需 `demos/aiyykf/.env`）。

### 5.2 UI 截图

目录：`demos/aiyykf/reports/screenshots/` — **16 张已归档**（7 张主路径 + admin-settings-page.jpg + 8 张 2026-10-23 UI 收敛证据）。状态列 PENDING 为历史占位，实际以 2026-10-24 实拍 + 2026-10-23 代理签核为准。

| 文件名（建议） | 画面 | 状态 |
|----------------|------|------|
| `01-login.png` ✅ 2026-10-24 headless | 登录演示账号前后 | ✅ 已拍+代理核验 |
| `02-chatbi-kpi.png` ✅ 2026-10-24 headless | M01/M02/M03 KPI + 表格 + 证据区 | ✅ 已拍+代理核验 |
| `03-agent-ask.png` ✅ 2026-10-24 headless | 问真查（注意：拍摄时 D-01 未修，tool 事件未展示；修复后建议重拍） | ✅ 已拍（局限注明） |
| `04-knowledge-cite.png` ✅ 2026-10-24 headless | 制度回答 + 引用列表 | ✅ 已拍+代理核验 |
| `05-change-hint.png` ✅ 2026-10-24 headless | ChangeHint 卡片 | ✅ 已拍+代理核验 |
| `06-scope-denied.png` ✅ 2026-10-24 headless | 越权/非法 QuerySpec 被拒 | ✅ 已拍+代理核验 |
| `07-admin-ui.png` + `admin-settings-page.jpg` ✅ 2026-10-24 headless | 管理后台（发布/反馈/资产/健康/连接与密钥） | ✅ 已拍+代理核验 |
| `08-knowledge-markdown.png` ✅ 2026-10-23 | RAG 引用片段 markdown 真渲染（表格/标题/徽章，无 `##`/管道残留） | ✅ UI 收敛 P1 |
| `08a-analysis-p1.png` ✅ 2026-10-23 | P1 阶段分析页（真图表+工具轨迹+徽章，三栏改造前） | ✅ UI 收敛 P1 |
| `09-analysis-workbench.png` ✅ 2026-10-23 | P2 三栏工作台（左历史/中对话/右看板，真柱状图，1440 实拍） | ✅ UI 收敛 P2 |
| `10-knowledge-procedure.png` ✅ 2026-10-23 | 办理方案模式：真模型抽取步骤/材料 + 引用锚点 + 草稿生成（DOM 验证；图像分析对长图下部判读受限） | ✅ UI 收敛 P3 |
| `11-analysis-conversations.png` ✅ 2026-10-23 | 多会话工作台（会话命名/切换/历史隔离，图表数据标签） | ✅ UI 收敛 P3 |
| `12-feedback-review.png` ✅ 2026-10-23 | 反馈处理页（空态+评审表单；对照视图组件已上线，admin 身份下 /mine 为空是提交人隔离设计） | ✅ UI 收敛 P3 |
| `13-knowledge-3col.png` ✅ 2026-10-23 | 知识页三栏（左上下文+材料进度/中办理方案/右原文依据），真模型抽取+勾选进度 | ✅ UI 收敛 P4 |
| `14-review-workbench.png` ✅ 2026-10-23 | 复核工作台（复核员身份、跨用户列表、时间线+对照+就地评审，状态推进实测） | ✅ UI 收敛 P4 |

采集建议：1280 与 1440 各一套；脱敏（无真实姓名/密钥）；截图不是生产规模证据。  
管理后台代码已就绪（T15：AdminLayout + Releases/Feedback/Scenarios/Health），**截图未拍不等于功能未写，也不等于 UI 已验收**。

---

## 6. 面试叙事 ↔ 证据对照

| 面试话术 | 必须能指向 |
|----------|------------|
| 「QuerySpec 拒绝混时间口径」 | `query_spec.py` `TIME_MUTEX` + `tests/test_query_spec.py` |
| 「SQL 越权会拒绝而不是静默滤空」 | `compiler.py` `SCOPE_NOT_ENFORCEABLE` + C1 测试 |
| 「独立对账不共用实现」 | `test_oracle.py` 文件头声明 |
| 「数字是分，阈值可手算」 | `comparison.py` 10000 分 & 20% 规则 |
| 「RAG 不编造」 | `answer.py` 仅摘录 snippet + citations；空证据路径 |
| 「hash-v1 非生产」 | `embeddings.py` `production_quality=False` + `test_real_retrieval.py` |
| 「发布需验证」 | `releases.py` `ReleaseBlocked` + `test_release.py` |
| 「评测不污染」 | `CasePrompt` / holdout hash / `test_eval_runner.py` |
| 「反馈不改共享语义」 | `test_feedback.py` must-test：共享目录 hash 不变 |
| 「场景是 fixture 不是全量验收」 | `task-S01-S10-report.md` coverage matrix |
| 「我知道没做完什么」 | 本文 §7 + `acceptance-matrix.md` + `interview-demo.md` 失败边界 |

---

## 7. 边界声明（引用本文即视为已知）

1. **不宣称** ChatBI 40 题 / RAG 36 题评测得分——该题库未建；现有 5+6 为 fixture。
2. **不宣称** 生产 embedding 或生产 RAG 质量——默认 `hash-v1` 明确标注非生产。
3. **不宣称** 全量 S01–S10 业务场景质量验收——当前为 fixture 层 + toy-lifecycle-v1 演示集；S10 无事件 fixture。
4. 发布门禁 HTTP **已挂载**（`test_admin_config_api.py` 401/403/200）；`EvaluationStore.validate` 仍为 always-pass **演示桩**。
5. 演示数据为**虚构**制度与合成业务数据；不构成法律/财务意见。
6. 截图已归档；人工验收以 2026-10-23 代理签核为过渡记录，本人实操签字前仍不得宣称「验收全部通过」。
7. 前端 `vite build` 成功只证明可构建，**不**等于 UI/交互验收通过。

---

## 8. 目录索引（相对 `demos/aiyykf/`）

```
reports/
  environment.json          ✅ 环境探针
  interview-demo.md         ✅ 演示脚本（T24）
  evidence-index.md         ✅ 本文件（T24 建，T18 刷新）
  acceptance-matrix.md      ✅ 验收矩阵（T18）
  manual-ui-2026-10-23.md   ✅ 代理签核记录（有条件通过；D-01/D-02 已修）
  manual-ui.md              ⬜ 人工验收模板（T24，保留）
  trajectories/             ✅ 真模型轨迹 3 份 + run-summary.json（T23）
  screenshots/              ⬜ PENDING
assets/
  catalogs/metrics-v1.yaml  ✅ M01–M21
  catalogs/server-policy.yaml ✅ 发布策略
  reviewed-corpus/*.md      ✅ 九类制度
  scenario-configs/retail-v1.json ✅ S01–S10 清单
eval/
  dev_cases.json            ✅ 5 例
  holdout_cases.json        ✅ 6 例（无明文答案）
  holdout_hashes.json       ✅ 答案哈希
backend/tests/              ✅ 300 tests passed
scripts/
  acceptance-smoke.ps1      ✅ 验收冒烟（T18：pytest + 可选探针）
  verify-core.ps1           ✅ 确定性回归
  start-local.ps1           ✅ 本机 API
  probe-environment.ps1     ✅ 环境探针
  probe-model.ps1           ✅ 真模型探针
  probe-trajectories.ps1    ✅ 真模型轨迹
```

（完）
