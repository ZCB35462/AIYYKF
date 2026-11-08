# 面试演示脚本（8–12 分钟）— AIYYKF

> 适用：AI 应用开发面试现场 / 线上共享屏幕。  
> 上下文：plan 05「验收与学习证据」+ v11 32 题追问。  
> 诚实边界见文末「失败边界」；**不得宣称混合总分（如「40/36 得分 XX」）、生产级 embedding 质量或全量 S01–S10**。
> （2026-10-24 评测轮 + 2026-10-23 代理签核后订正：题库已建 40/20/36 并真模型全量跑过；成绩表述必须带 profile 与 provenance 拆读。）

---

## 0. 演示前检查（不计入 12 分钟）

| 步骤 | 命令 / 动作 | 期望 |
|------|-------------|------|
| 依赖与数据库 | `demos/aiyykf/var/toy-lifecycle-v1/business.sqlite` 存在 | toy 数据集就绪 |
| 起 API | `powershell -File demos/aiyykf/scripts/start-local.ps1` | `127.0.0.1:8765`，端口占用会明确报错且不杀进程 |
| 起前端 | `cd demos/aiyykf/frontend && npm run dev` | Vite `http://127.0.0.1:5173`，`/api` 代理到 8765 |
| 冒烟 | 浏览器打开 5173 → 点「登录演示账号」 | 显示「已登录：ops_east」 |
| 可选真模型 | `.env` 已配 DeepSeek；`scripts/probe-model.ps1` | tool roundtrip 通过（离线 stub 不算） |
| 确定性回归 | `scripts/verify-core.ps1` | `169 passed`；skipped 单独列出且**不算通过** |

演示账号（`core/identity.py` seed）：

| user_id | 密码 | data_scopes | doc_scopes | 演示用途 |
|---------|------|-------------|------------|----------|
| `ops_east` | `demo-ops-east` | `{CN-EAST}` | 空 | **主演示**（前端当前硬编码此账号） |
| `ops_west` | `demo-ops-west` | `{CN-WEST}` | 空 | 越权对照（可选口述） |
| `content_editor` | `demo-content` | 空 | `{*}` | 文档全范围（可选） |
| `technical_reviewer` | `demo-tech` | 空 | 空 | 无权限对照（可选） |
| `permission_admin` | `demo-admin` | `{*}` | 空 | 发布门禁讲解（见 §6 限制） |

---

## 0.5 90 秒连贯主线（**新，2026-11-08**）—— 两个模块一个故事

> 这是 10 分钟面试的**骨架**。全程不切后台、一个连贯故事。
> 完整口播稿见 `docs/interview-pack.md`「三之一」。

| 时间 | 动作 | 屏幕上必须能看到的东西 |
|---|---|---|
| 0:00 | 开场 | 「一套加工好的数仓，两个消费口」 |
| 0:15 | 问「2026 年 2 月期间净收款是多少」 | 答案卡 + 口径 **v2.0.0** + 审批人 |
| 0:45 | 点「📚 查相关制度」 | 跳到制度页 + 蓝色预填条 + **版本上下文卡** |
| 1:05 | 回到分析页追问「退款口径今年变过吗」 | M02 **v1.0.0 → v2.0.0** + 变更原因 + 审批人 |
| 1:25 | 收尾 | 「口径做成数据、版本链和接口，不是文档」 |

**三个关键动作**（面试官看的就是这三个）：口径卡展开 → 跨模块跳转 → 追问口径历史。

---

## 1. 开场声明（约 45 秒）

**口述稿：**

> 这是个人实践项目 AIYYKF：**一套加工好的数仓，两个消费口** —— 一边是经营分析 ChatBI，一边是企业制度问答 RAG。它们共用同一套口径叙事（生效版本 / 生效区间 / 变更说明 / 审批人）。  
> 模型负责理解问题、选择下一步工具；**计算、权限、SQL 边界、证据引用全部由程序强制**。  
> 我先说清楚边界：这是可运行 demo 与测试证据，不是生产系统；embedding 已接真实向量（本地 Ollama bge-m3，E2 混合检索在线，管理后台可配），但语料小、未宣称生产级；评测题库已建（dev 40 / holdout 20 / rag 36）并真模型全量跑过，成绩必须带 profile 与 provenance 拆读。下面演示可核对的路径。

**讲解要点：** 一句话业务价值 + 一句话「模型 vs 程序」分工 + 主动交边界（面试加分项，避免被追问打穿）。

---

## 2. 登录与身份（约 45 秒）

1. 打开 `http://127.0.0.1:5173`，左侧导航「经营分析」/「制度咨询」两 tab。
2. 点「登录演示账号」→ `ops_east / demo-ops-east`。
3. 指出：HttpOnly `session` cookie + 响应体里的 `csrf_token`；后续写操作带 `X-CSRF-Token`。

**讲解要点：**
- 登录接口 `POST /api/auth/login`；`GET /api/me` 返回身份与 csrf。
- 身份带三元组：`capabilities` / `data_scopes` / `doc_scopes`。演示用户 `ops_east` 数据范围仅 `CN-EAST`。
- 服务端强制：未登录 / CSRF 失败 → 401/403，不靠前端藏按钮。

---

## 3. ChatBI 结构化查询（约 2 分钟）

路径：`经营分析` tab → 指标 `M01,M02,M03` + 期间 `2026-02-01 ~ 2026-03-01` → 「查询」。

| 期望 KPI（toy oracle，分） | 含义 |
|----------------------------|------|
| **M01 = 30000** | 支付成功金额 |
| **M02 = 10000** | 成功退款金额 |
| **M03 = 20000** | 期间净收款（M01−M02） |

同时展示：表格行、`change_hint`、`evidence`（metric_definitions / period_or_as_of）。

**讲解要点（QuerySpec 安全，挑 3 条现场说）：**

| 规则 | 失败码 | 作用 |
|------|--------|------|
| `period` 与 `as_of` 互斥，且必填其一 | `TIME_MUTEX` / `TIME_REQUIRED` | 防时间口径混用 |
| 流量指标与存量指标不可混查 | `MIXED_GRAIN` | 防错误聚合 |
| 时点指标（库存/可售/预留）必须 `as_of` | `TIME_REQUIRED`（snapshot） | 防把存量加总成流量 |
| 未知维度 / 不支持运算符 | `UNSUPPORTED_DIMENSION` / `UNSUPPORTED_OP` | 白名单 |
| `limit` 必须 1..500；派生指标不可 `order_by` | `BAD_LIMIT` / `BAD_ORDER` | 防排序注入与错误列 |
| 身份 `data_scopes` 下推到 SQL `region` 过滤 | `SCOPE_NOT_ENFORCEABLE` | **无法按范围过滤就拒绝执行**，不静默放行 |

再补一句 SQL 层（`sql_guard.py`，编译后、执行前）：

> 只允许单条 SELECT（可选 WITH）；禁 UNION / 注释 / 模式限定表名 / `SELECT *` / 非白名单表与函数；仅 `:name` 占位参数。不合法 → `SQL_GUARD`。

**证据锚点：** `analysis/query_spec.py`、`analysis/sql_guard.py`、`analysis/compiler.py`（C1 scope）、`tests/test_oracle.py`（独立 SQL 对账，**不 import** generator/compiler 期望值）。

---

## 4. Agent 问真查（约 2 分钟）

路径：同一 tab「自然语言提问（Agent 真问真查）」→ 默认问题「2月支付金额是多少？」→ 「提问」。

演示时：
1. 指出 `tool_summaries` 里真实的 `list_metrics` / `query_metrics` 工具事件（不是写死文案）。
2. 换一个反事实问题，例如「2月净收款是多少？」或把期间改成另一窗口，看工具结果变化导致答案变化。
3. **反向查值（必演，2026-10-23 新）**：问「M03 期间净收款 20000 分对应的是哪个会计期间？」——旧版 Agent 盲目试探窗口烧光 12 次工具预算（holdout-002 唯一失败）；现提供 `find_metric_periods` 专用工具（按月扫描、每月一次受控查询、逐调用重鉴权），Agent 一次调用即答 2026-02。这是「给 Agent 正确的工具比调 prompt 更有效」的实证。
4. 强调闭环：模型只能调注册过的工具；工具结果带 `result_id` 进 `ResultFact`；`derive_facts` **只**来自已执行查询。工具轨迹在卡片下方逐条可见（含 stub/真实模型徽章）。

**讲解要点：**
- 分析图（`analysis/graph.py`）是「结果反馈驱动」：预算耗尽 / 拒绝 / 不支持指标 → 有界终止，不无限循环。
- 缓存 key 绑定 spec/scope/catalog/dataset/tool 版本；**读缓存仍重新授权**。
- 增长场景护栏：数据是增长时，`ground_display_text` 阻断「下降已确认」这类与事实相反的表述。
- 「真 Agent」证据：工具序列由结果驱动可变，而不是固定五问流水线（对照 32 题 Q12）。

**诚实一句：** 真模型轨迹文件见 `reports/trajectories/`（T23）；若尚未录制，现场用 API 实时跑，**不要拿 ScriptedGateway 测试轨迹冒充**。

---

## 5. 制度引用（知识 RAG）（约 1.5 分钟）

路径：左侧「制度咨询」tab → 默认问题「请病假连续两天需要什么材料？」→ 「提问」。

期望：
- 回答**只摘录**已审校语料片段，并带引用：`doc_id` + `version` + `snippet`（例如 `POL-LEAVE-002`）。
- 无可靠证据时：空 `citations` + 明确「未检索到」/ 需澄清，**不编造**。
- 个人余额类问题（如「我还剩几天年假」）→ 澄清，不假装知道个人数据。

**讲解要点：**
- 九类制度语料：`assets/reviewed-corpus/*.md`（company / leave / attendance / expense / procurement / warehouse / sales / aftersales / data）。
- 文档 `read_scopes` 与身份 `doc_scopes` 交集过滤；无读权限文档不进入检索池。
- 检索管线 E0–E3（`knowledge/pipeline.py`）：
  - **E0** BM25（CJK bigram）— 制度问答默认；
  - **E1** dense cosine；
  - **E2** RRF 融合 BM25+dense；
  - **E3** E2 + rerank（默认 `lex-overlap-v1`，可插拔 API rerank）。
- **每条 hit 带 `profile_id`**；讲分数时必须连 profile 一起说。
- embedding 已接真实向量：本地 Ollama bge-m3（dim=1024，OpenAI 兼容端点），**管理后台「连接与密钥」可配、热生效**；配置后面板每条 hit 的 `profile_id` 显示 `E2-rrf/openai-compatible/bge-m3`。未配置时自动回退 E0（BM25）——两档成绩并列记录（E0 36/36、E2 35/36），不择优。

**加演两个新能力（2026-10-23，各约 40 秒）：**

- **办理方案模式**：同页切「办理方案」tab → 生成——真模型从编号检索片段抽取「办理步骤+所需材料」JSON，**程序侧校验每条引用编号**（越界即弃、解析失败回退摘录、无密钥 stub 不伪装）。页面三栏：左上下文（材料勾选进度）、中步骤条+材料清单+引用锚点（点击跳原文卡片高亮）、右原文依据。点「生成草稿」得带依据编号的核对清单（标注模板拼装非正式文书）。
- **超范围拒答**：问「公司食堂这周菜单是什么？」→ 明确「未检索到（相关性不足，已拒答）」徽章 + 空引用——不是把弱相关制度片段硬凑成答案。门控是问题主题二元词组对最优命中的覆盖率（校准：范围内 0.43–1.00 / 范围外 0.00–0.14，阈值 0.3）。

---

## 6. ChangeHint（约 1.5 分钟）

路径：在「经营分析」结果区查看 `change_hint` 卡片；或调用 `POST /api/analysis/change-hint`（需已绑定的 base/current 结果）。

规则（`analysis/comparison.py`）：

```
D = base_cents - current_cents
hit 当且仅当 D ≥ 10000 分 且 100×D ≥ 20×base_cents
      （即绝对降幅 ≥ 100 元，且相对降幅 ≥ 20%）
```

| state | 含义 |
|-------|------|
| `hit` | 显著下降 |
| `not_hit` | 有对比但未达阈值 |
| `not_applicable` | 缺数据 / 不可比 / base≤0 —— **不编造结论** |

**讲解要点：**
- 必须显式 `comparability`（可比性）声明；base/current 必须是**已绑定查询结果**（`ResultFact`/`result_id`），不能传裸数字。
- 导出字段白名单 + 行数上限；清洗因果/金额承诺类表述（T08 review 修复）。
- delta 为整数分，避免浮点金额。

---

## 7. 发布门禁（可选，约 1 分钟）

代码与测试就绪：`improvement/candidates.py`（`compile_candidate` → `candidate_hash`）、`improvement/evaluation.py`（`validate_candidate`）、`core/releases.py`（`ReleaseService.activate/rollback`）。

现场可讲 / 可演示（Python 一行调用或看 `tests/test_release.py`）：

1. **未验证不得激活**：无 passing validation job → `ReleaseBlocked`。
2. **revision 乐观锁**：`expected_base_revision` 不匹配 → 阻断。
3. **capability**：需 `publish_config`；ops 账号拒绝。
4. **回滚保留反馈**：rollback 不删除 feedback/preferences。
5. **READY-only**：非 READY 候选被验证任务挡住。

**可演示（HTTP 已挂载，`main.py` include_router）：**
- `GET /api/admin/config/releases` — 未登录 401；无 `publish_config` 403；admin 200。
- `POST /api/admin/config/activate` — 同上鉴权；无验证 job → 422 `JOB_NOT_SUCCEEDED`；成功 → 200 state=active。
- `POST /api/admin/config/rollback` — revision 不匹配 → 409。
- 回滚保留反馈；READY-only 被验证任务挡住。
- 薄 HTTP 覆盖：`tests/test_admin_config_api.py`（401/403/200 非 404）；服务层细节见 `tests/test_release.py`。

---

## 7b. 管理后台（可选，约 1.5 分钟，强烈建议演示）

**A. 连接与密钥（模型/Embedding 后台化）**
- 第 5 个 Tab「连接与密钥」：两张卡片（模型服务 / Embedding 服务），每个字段带来源徽标（后台/环境变量/默认，优先级 DB>env>默认）。
- 演示「测试连接」：真实调用最长 30 秒（模型 ping / embedding 维度探测），结果内联展示。
- 讲点：密钥只存 `var/app_state.sqlite` 不回显（短掩码）、审计自动剔除密钥、**热生效**——改完配置知识问答立即从 E0 升 E2（看 `profile_id` 变化），无需重启。

**B. 反馈复核工作台（反馈闭环）**
- 「反馈处理」Tab：上方「我的反馈」列表点行 → 详情卡：五段状态时间线（已提交→复核中→本轮已修正→待发布→已发布）+「原始反馈 vs 独立复核」双栏 + accepted_fix 四元组修复前后对照。
- 点顶部「切换演示身份 → 复核员」：出现**复核工作台**——跨用户反馈列表（GET /api/feedback/reviews，review_feedback 能力门禁：提交人 403 / 管理员 403 / 复核员 200），点行就地评审，状态实测推进。
- 讲点：单 session cookie 语义下「切身份=换会话」的诚实设计；提交人互相隔离不被破坏。

## 8. 评测与证据（约 1 分钟）

`improvement/evaluation_runner.py` `run_suite` → `EvalReport`：

- `score = n_pass / n_total`，**skip 计入分母**；skip≠pass。
- 全拒答（`all_rejected`）→ `can_claim_high_score=False`。
- Judge 隔离：invoke 只见 `CasePrompt`（无 expected）；gate 才持有参考答案 / holdout hash。
- 报告绑定 `candidate_hash` + `suite_hash`，换候选/换题集 hash 均变，**旧分数不可复用**。

**可展示文件：**
- `eval/dev_cases.json` — 40 条开发题（含负例），明文 expected，**仅调参，不作泛化结论**；真模型 40/40（2026-10-24 题库修订后，修订前后成绩并列见 `eval/revisions.md`）。
- `eval/holdout_cases.json` + `holdout_hashes.json` — 20 条保留题，**无明文答案**，hash gate 验证；真模型 **20/20（2026-10-23 find_metric_periods 工具修复后）**，并列保留修复前 19/20（拆读：直查 8 + 模型 1 + 检索 5 + harness 6；当时唯一失败 holdout-002 = 反向期间查询烧光工具预算 → 已用专用工具修复，旧报告存 `holdout-run-pre-reverse-tool-2026-10-23.json`）。
- `eval/rag_dev_cases.json` — 36 题，两轮并列：E0-bm25 36/36、E2-rrf/bge-m3 35/36（报告在 `reports/eval/`，不择优）。
- `scripts/verify-core.ps1` — 确定性回归；脚本头部明确「NOT COVERED」清单（真模型 / Qdrant / 前端 E2E / 真实 holdout invoke）。

**严禁表述：** 「40/36 得分 XX」这类混合总分（40 与 36 是两套题库的分母，不能合成一个数）；把 E2 35/36 藏起来只报 E0 36/36（两轮必须并列）；报 holdout 总分不拆 provenance。

---

## 9. 失败边界与未完成项（约 1 分钟，必须讲）

| 项 | 真实状态 | 不要说什么 |
|----|----------|------------|
| 全量业务场景 S01–S10 | **未完成**；当前 toy-lifecycle-v1 演示集 | 「全场景覆盖」 |
| 生产 embedding / 向量质量 | 已接真实向量：本地 Ollama bge-m3（dim=1024），E2 RRF 混合检索在线、管理后台可配；但语料小、未做向量质量基准 → 仍不宣称生产级 | 「生产级 RAG 向量」 |
| 评测题库与得分 | **已建并已真模型跑**：dev 40/40、rag E0 36/36 与 E2 35/36 并列、holdout **20/20**（反向查值工具修复后；修复前 19/20 并列保留） | 混合总分「40/36 得分 XX」；只报择优轮；隐藏修复前成绩 |
| 真实 embedding vendor | 已接本地 Ollama（OpenAI 兼容端点，管理后台可配商业中转）；未接 OpenAI/Cohere 云服务 | 「已接 OpenAI/Cohere embedding」 |
| 发布门禁 HTTP | **已挂载**（`test_admin_config_api.py` 401/403/200） | — |
| 真模型轨迹包 T23 | 见 `reports/trajectories/`；无则 `not_run` | 拿脚本轨迹冒充 |
| UI 截图 / 人工验收 | 截图 16 张已存；2026-10-23 完成**代理签核**（`manual-ui-2026-10-23.md`，有条件通过；四轮 UI 收敛后分析工作台 7.5/10、复核工作台 8/10）；**本人实操验收未做** | 「验收已全部签字」 |
| 多 Agent / 训练 / LoRA / 完整 MCP | 未做（学习路线 C 类暂缓） | 「做过训练流水线」 |

---

## 10. 备用追问速答（对齐 32 题，不逐字背）

| 追问 | 一句话骨架 |
|------|------------|
| 为何不用现成 BI？ | 业务要「问真数 + 比变化 + 引制度」；模型选工具，程序管口径/权限/证据。 |
| 模型能绕过执行器吗？ | 不能：工具注册表 + 参数 schema + 预算 + 只读 SQL guard；模型无 DB 凭据。 |
| 参数化 SQL 为何还要白名单？ | 参数防注入，白名单防越权读表/函数；二者解决不同问题。 |
| embedding 同维为何不能混？ | 向量空间不同语义不可比；故每个 hit 记 `embedding_profile` / `profile_id`。 |
| BM25 与向量为何都试？ | 专名/数字条款偏词法，同义问法偏语义；RRF 融合，再 rerank。 |
| 怎么证明数字正确？ | 独立 oracle SQL（不 import 被测期望值）+ 代理路径与直调双验 + 证据区展示口径与期间。 |
| 评测污染怎么防？ | expected 不进 invoke 输入；holdout 只存 hash；开发集分数不冒充保留集。 |
| 改一个字段会怎样？ | 指标口径改 `metrics-v1.yaml` → 编译层维度/过滤列 → 缓存 key 含 catalog 版本，旧缓存失效。 |
| 为什么金额用分？ | 整数分避免浮点误差；ChangeHint 阈值与导出都按分计算。 |
| 本人动手边界？ | 可诚实说明 AI 辅助生成部分；强调能定位失败点、写测试、改护栏（对照 32 题 Q03）。 |

---

## 附：演示节奏卡（贴屏幕旁）

```
0:00  边界声明（hash-v1 非生产 / 无 40-36 分 / toy 数据）
0:45  登录 ops_east → 指出 cookie+CSRF+scopes
1:30  ChatBI 查询 M01/M02/M03 → 30000/10000/20000
2:00  顺手拒绝一发非法 QuerySpec（period+as_of 同给）
3:30  Agent 问真查 → 指工具事件 → 反事实换问
5:30  制度咨询 → 引用 POL-LEAVE-002 → 提 hash-v1 边界
7:00  ChangeHint 阈值与 not_applicable
8:30  发布门禁（HTTP 已可打：releases 200 / activate 鉴权）
10:00 评测诚实边界（5+6 fixture，skip≠pass）
11:00 未完成清单 + 收尾
```

（完）
