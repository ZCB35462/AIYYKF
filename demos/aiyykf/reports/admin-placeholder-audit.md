# 后台示例/占位内容清算 —— 审计清单（L3，task-92）

- 日期：2026-11-11；执行：m0-p01
- 范围：AgentConfigPage / FeedbackPage / ReleasesPage / RuntimePermissionsPage
  （DocumentsMetricsPage 与 L2 冲突部分让行；不动后端接口；未 commit）
- 原则：**不许留无标注的假数据** —— 逐条判定「接真接口 / 删除 / 保留但明确未接入并禁用」；
  删块一律配空态说明（「未接入，仅示意，非实测」）。
- 验证（应 lead 要求拆为两层）：
  - **源码扫描**：独立脚本 `scripts/check_admin_placeholders.mjs`（node 直跑，
    7 组检查全过，exit 0）—— 前端 tsconfig 未开 node types，扫描不放 vitest；
  - **行为测试**：vitest `adminPlaceholder.test.ts` 5 条**纯函数**断言
    （regressionRows：无记录走空态、只出真实改写行、不造权限边界行、
    行结构无假结果/虚构说明字段、缺失不补占位）；
  - `npm test -- --run` **249/249 全绿**（28 个测试文件）；
    `npm run build` **通过**（仅既有 chunk-size 提示）。

## 1. 清算清单（22 条）

| # | 位置 | 性质 | 处理 | 理由 |
|---|---|---|---|---|
| 1 | AgentConfigPage「允许工具」清单（指标目录/受控查数/期间比较/来源摘要、制度检索/段落引用/父段补读） | 假工具清单 | **接真** | 实时读服务器注册表（**POST /mcp** tools/list，MCP 挂根前缀 /mcp 而非 /api/mcp；已实测返回 5 个注册工具）；取不到时显示「未接入」空态，不回退示例名单 |
| 2 | AgentConfigPage 提示词引用「metrics prompt v1」 | 假版本号 | 删除+标注 | 模板版本无接口 → 「未接入，仅示意，非实测」 |
| 3 | AgentConfigPage Agent 列表 meta「当前v1.2 · 草案v1.3」 | 假版本 | 标注 | 版本无接口 → 「版本信息未接入」 |
| 4 | AgentConfigPage「查看差异」按钮（差异视图示例） | 死按钮 | 删除 | 无差异接口 |
| 5 | AgentConfigPage 沙盒测试（示例问题「上月净收…」+「范围：华东 · 示例数据」+ 运行沙盒） | 假数据布局 | 删除+空态 | 沙盒未接入（候选验证通过前不发起真实模型调用），不展示示例问题/范围/结果 |
| 6 | AgentConfigPage 上下文与记忆 tab（跨会话共享记忆开关） | 假交互控件（纯本地态） | 删除+空态 | /api/admin/settings 无该字段；开关不落库 |
| 7 | AgentConfigPage 预算与失败 tab（预算上限 8192 + 失败策略） | 假数据控件（纯本地态） | 删除+空态 | 同上 |
| 8 | AgentConfigPage 数据与知识 tab「上下文」（证据预算上限 8192 + 父段补读） | 假数据控件（纯本地态） | 删除+空态 | 无保存接口（onSaveCandidate 为如实 no-op） |
| 9 | AgentConfigPage 未登录提示「显示示例布局」×2 | 文案 | 标注 | 改为「未接入真实配置，仅显示示意布局」 |
| 10 | FeedbackPage 回归表「示例通过」徽标 ×4 + 虚构说明列（与独立复核一致/同条件结果一致…） | 假成绩 | 删除 | 接口无逐条回归记录；仅保留 accepted_fix 真实改写记录 |
| 11 | FeedbackPage「权限边界」行（内容空 + 虚构「越权请求被拒绝。」） | 假记录 | 删除 | 无真实数据支撑 |
| 12 | FeedbackPage「示例回归状态，非实测成绩」声明 | 文案 | 改写 | 「逐条回归成绩接口未接入，仅示意，非实测」 |
| 13 | FeedbackPage「查看变更差异」按钮（差异视图示例） | 死按钮 | 删除 | 无差异接口 |
| 14 | FeedbackPage「进入发布审核」按钮（示例入口） | 死按钮 | 删除 | 无跳转目标/接口（壳层导航不在本轮范围） |
| 15 | FeedbackPage「原结果 · 原始示例」标题 | **真实语义**（accepted_fix.original_example） | 保留+标注 | 非占位 —— 标注「（真实记录）」 |
| 16 | ReleasesPage 示例回归明细表（SAMPLE_REGRESSION 4 行假问题/假通过/假说明） | 假数据 | 删除+空态 | 接口无逐条回归记录 → 「不展示虚构回归明细与假成绩状态」 |
| 17 | ReleasesPage「查看差异」按钮（差异视图示例） | 死按钮 | 删除 | 无差异接口 |
| 18 | ReleasesPage 兼容检查（数据快照/指标版本/工具版本 +「待检查接口」徽标） | 已标注占位 | 保留（已标注） | 非数据、明确「待检查接口」；「相关验证」是真实门禁（candHasPass/candViews） |
| 19 | RuntimePermissionsPage 预算与计数表（模型请求/工具调用/实际SQL/缓存命中 +「示例计数仅为布局演示」） | 假计数布局 | 删除+空态 | 运行计数接口未提供 |
| 20 | RuntimePermissionsPage「编辑权限」按钮 title「需要权限管理能力（示例布局）」 | 文案 | 改写 | 对齐同页既有措辞「权限管理接口接入后启用」 |
| 21 | RuntimePermissionsPage「越权请求已拒绝（状态示例）」徽标 ×2 | 假状态徽标 | 删除+说明 | 无审计接口 → 「实际拦截以审计日志为准（接口未接入）」 |
| 22 | RuntimePermissionsPage 脱敏SQL/上下文清单「按授权范围隐藏」 | 真实权限语义 | 保留 | 按授权隐藏是如实说明，非假数据 |

**统计：接真 1、删除 13、标注/改写 6、保留（已合规）2。**
补全发现（原清单未列，已一并处理）：#2、#3、#7、#8、#9、#11、#15、#22。

## 2. 测试护栏（两层）

**A. 源码扫描 —— `scripts/check_admin_placeholders.mjs`（独立 node 脚本，7 组检查）**

1. 清单 17 项假数据字面量禁令（范围：华东、示例通过、示例回归明细、差异视图示例、
   示例计数、越权状态示例、8192、虚构说明等）；
2. 保留的「示例/占位」字样必须紧邻「未接入/非实测/示意/真实」标注（注释行豁免）；
3. 每页均有「未接入」空态说明（state-empty）；
4. Agent 工具清单已接真（tools/list + serverTools），无 TOOLS/PROMPT_REF 假名单；
5. FeedbackPage 只留真实改写记录（accepted_fix），虚构说明已删；
6. RuntimePermissionsPage 无假计数表与假状态徽标；
7. ReleasesPage 仅保留已标注「待检查接口」的占位，SAMPLE_REGRESSION 已删。

用法：`node scripts/check_admin_placeholders.mjs`（exit 0/1）。
> 说明：源码级扫描**不放 vitest** —— 前端 tsconfig 未开 node types、vitest 测试
> 不得 import node:fs/process（按 lead 指示改为独立脚本 + 报告证据）。

**B. 行为测试 —— vitest `adminPlaceholder.test.ts`（5 条纯函数断言）**

regressionRows（FeedbackPage 已导出的纯函数）：无记录返回空数组走空态；
只输出原问题/同义改写/相邻反例真实行；不虚构「权限边界」行；
行结构仅 type/content（无假结果列/虚构说明字段）；缺失字段不补占位。
`npm test -- --run` 全绿（249/249，28 文件）。

## 3. 仍缺口（如实记录）

1. **差异视图、发布审核入口无接口** —— 相关按钮已删；接口就绪后再补（不可先放示例）。
2. **运行计数/审计日志/权限管理编辑无接口** —— 相关区块改空态；接入后恢复。
3. **提示词模板版本、Agent 配置版本无接口** —— 已标「未接入」。
4. **工具清单依赖 run_analysis 能力**：实测 demo 账号 POST /mcp tools/list 返回
   5 个注册工具（query_metrics、list_metrics、find_metric_periods、
   list_caliber_versions、list_data_products）；permission_admin 返回
   JSON-RPC -32001 ACCESS_DENIED → 前端按设计显示「未接入」空态（不回退假名单）。
   如需全员可见需后端提供只读注册表接口。
5. **范围外示例占位移交**：DocumentsMetricsPage（「生效(示例)」「虚构制度示例」
   「该文档暂无预览摘录（示例）」等，L2 处理）、DataScenariosPage（「生效(示例)」
   「演示集」）—— 本轮未动（不在 writeScopes / 与 L2 冲突让行）。
