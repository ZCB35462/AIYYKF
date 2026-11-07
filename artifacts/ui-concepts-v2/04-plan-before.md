# AIYYKF 界面与交互实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将已认可效果图做成可操作的两工作台和六入口后台，真实展示接口状态与来源。

**Architecture:** 同一React应用、同一登录会话和组件风格。前端消费结构化结果，不生成/运行SQL或任意模型可视化代码；路由保护负责体验，服务器负责实际授权。

**Tech Stack:** React、TypeScript、Vite、React Router、ECharts、fetch、Vitest、Playwright；锁定版本归T01。

**Spec:** [总计划](./00-实施总计划.md)及下列已选效果图；新增页面按同一视觉语言展开。

## Global Constraints

- 使用`03-admin-v2.png`；旧`03-admin.png`不作为实施基准。
- 图片只是布局/视觉依据；数字、制度、权限、进度、绿勾必须来自当前真实状态。
- 已授权明确只读问题自动查询；不存在“确认SQL后执行”按钮。
- 六后台入口是Agent配置、数据与场景、资料与口径、反馈与纠错、评测与发布、运行与权限。
- 普通角色响应体不含技术SQL、内部Prompt、密钥、隐藏答案或其他人的反馈。

## Review Focus

- 条件切换后旧HTTP响应覆盖新图：T15以run_id/条件版本及AbortController处理。
- 业务页按钮隐藏而接口仍可越权：T16联动T02/API权限回归。
- 窄屏引用栏挤掉正文/键盘无法打开来源：T15人工1280/1440及键盘验收。
- 候选改动后仍显示旧绿灯：T16绑定candidate_hash与validation_id。
- 断网/无数据/未安装服务显示空白成功：T14/T15用显式状态测试。

## 1. 视觉基准

![经营分析布局](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v1/01-analysis.png>)

![制度办理布局](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v1/02-knowledge.png>)

![后台采用修正版](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v1/03-admin-v2.png>)

实现前将三图并列在浏览器与本地预览核对。主背景`#F5F7F8`、面板白、正文`#142638`、主色`#087F80`、浅强调`#E5F3F1`、边框`#DDE5E8`作为起始token；实际对比度/字重经截图检查可微调，变动写入`frontend/src/app/tokens.css`。中文字体优先系统可用微软雅黑/苹方，字号正文14–16px、标题24–30px、数据32–48px；主按钮高度40px，键盘focus清楚。上涨/下降颜色配文字和符号，不能只靠颜色表意。

桌面侧栏192–216px，会话栏300–340px，其余为结果区；制度来源栏约320–380px。宽度不足时来源改右侧抽屉，会话可收起，主内容可重排；表格局部滚动，页面不横向溢出。图中顶部全局搜索缩为明确入口内搜索，不造未实现的跨所有资料搜索。通知铃无真实待办则不显示红点；附件上传首版不提供空按钮。

## 2. 页面清单与角色

|路由|使用者/功能|关键交互/状态|数据接口|
|---|---|---|---|
|`/login`|演示账号登录；真实服务器身份|错误凭据、过期会话，不用前端角色开关授权|`POST /api/auth/login`、`GET /api/me`|
|`/analysis`|业务查数、比较、下钻、核对来源|主题/中文期间和范围、会话、结果卡、图表、继续问、纠错、授权汇总导出|runs、analysis/results、records、exports|
|`/knowledge`|业务查规则、材料、草稿、版本对比|九类目录、必要条件、办理步骤、材料状态、原文高亮与复制草稿|runs、knowledge/results、sources|
|`/history`|本人历史会话|恢复时检查当前权限/依赖；过期结果带标记|`GET /api/threads`、thread详情|
|`/my-feedback`|本人反馈处理进展|已提交/核验中/本次已纠正/共享待发布/已发布分别显示|`GET /api/feedback/mine`|
|`/preferences`|金额显示单位、图表、授权默认范围|逐项显式保存、禁用/删除；不保存指标公式更改|preferences CRUD|
|`/admin/agents`|有权配置两个Agent档|五组配置、来源继承、沙盒、候选差异、能力探测、验证链接|admin/agent-configs、model-probes|
|`/admin/datasets`|有权生成/预览候选|数据集/生成器/质量/场景；真实阶段计数、请求取消、激活|admin/datasets、jobs、releases|
|`/admin/assets`|指标/文档维护者|词典、版本、适用、切块预览、索引代/来源校验|admin/catalogs、documents、indexes|
|`/admin/feedback`|有权核验人|列表＋详情、原错/独立复核、根因/候选、回归入口|admin/feedback、candidates|
|`/admin/releases`|有权验证/发布者|题集和候选hash、逐例失败、兼容清单、激活与回滚影响|admin/evaluations、releases|
|`/admin/runtime`|排障/权限管理分别授权|trace、预算、错误ID、脱敏SQL/ContextManifest、账号与范围|admin/runs、identities、grants|

接口公共前缀`/api`，具体方法/响应由[01](./01-共享底座与数据实施计划.md)统一。本人历史/偏好可用路由页＋抽屉复用，不新增一套外壳。菜单由`me.capabilities`构造；链接直达也返回可解释403。

## 3. 工作台布局与行为

### 经营分析

左侧导航→本次会话→结果主屏。主屏依次为标题/条件chips、KPI卡、期间比较、分解图/表、关键发现、继续下钻、数据依据与导出/纠错。金额计算使用后端整数分，显示格式不改变事实。没有趋势的数据用表，不强画折线。期间比较规则在原卡附提示，公开阈值/规则版本，不新增异常平台。

“修改范围”编辑器只列支持且有权维度；修改后发新turn，保留旧结果并显示更新中。每张结果和解释绑定同一`result_id + query_hash + dataset_id`。图表点击仅提交结构化受支持条件；模型不能返JavaScript给ECharts执行。来源抽屉显示中文指标定义、期间/时点、过滤、数据截止和授权单据；业务页面看不到SQL。

### 制度办理

左侧问题和已知条件，中间适用结论/步骤/材料/缺项，右侧原文。不同任务可只返回规则解释或版本差异，不强制生成办理清单。关键步骤有可点击引用；原文显示标题、版本、适用事件、范围和高亮。资料冲突并列两边，证据不足说明缺哪条；服务失败不能伪装“无制度”。

草稿仅复制/本地下载，不代审批、不发送消息、不改考勤/退款。缺字段用显式占位且不能假造负责人。跨工作台跳转只预填业务问题/受支持条件，用户点击后独立新任务并重新授权，不触发Agent互调。

### 统一状态

`idle / running / needs_clarification / completed / no_data / insufficient_evidence / conflict / denied / budget_exceeded / failed / cancelled / interrupted / stale`分别有文案与下一步。状态名中的`no_data`是业务结果，不等于HTTP故障。`interrupted`给出“检查后恢复”动作，恢复请求仍由服务端检查版本/权限；前端显示真实工具动作事件，不展示隐藏推理；首版轮询run状态/事件，不强加token流。

### 后台新增页面

Agent配置五组：基本与模型、提示词与工具、数据与知识、上下文与记忆、预算与失败；右侧沙盒按需展开。共享基础＋场景覆盖显示字段来源，保存草稿不生效；连接测试只发合成探测载荷，密钥仅引用。评测门槛只读链接到评测与发布。

生成器表单：行业包、seed、时钟/期间、规模、S01–S10、强度、正常/隔离负例；预览→生成候选→质量报告→有权激活。只一项任务运行，新独立任务忙碌返回409；同request_id返回旧job。取消按钮先“已请求取消”，收到终态才写“已取消”；浏览器关闭不取消。不要显示虚构百分比、ETA或队列位置。

反馈页沿用效果图左右布局和“核验→准备修复→回归验证→发布”，但每个勾必须有真实记录；核验人无内容阅读权时仅显示脱敏元数据。图中570→565为隔离故障案例，不能作为正常业务数据或跨期下降故事混用。

## 4. 实施任务

### T14：组件外壳、路由与接口状态

**Files:** Create `frontend/src/app/{router.tsx,AppShell.tsx,api.ts,session.ts,tokens.css}`；`src/components/{StatusPanel.tsx,EvidenceDrawer.tsx,VersionBadge.tsx}`；`tests/shell.spec.ts`。

**Interfaces:** Consumes `GET /api/me`和统一ErrorBody；Produces `api<T>(path, options): Promise<T>`、`AppShell`及`StatusPanel({state,message,traceId})`。认证失效跳login且不丢失可恢复thread_id，绝不缓存口令。

- [ ] 用Vitest验证ErrorBody转中文状态、401清理会话；Playwright写下面路由断言，初次因页面未建失败。

```ts
test('业务账号不获得后台内容', async ({ page }) => {
  await loginAs(page, 'ops_east');
  await page.goto('/admin/agents');
  await expect(page.getByRole('heading', { name: '无权访问' })).toBeVisible();
  await expect(page.getByLabel('系统提示词')).toHaveCount(0);
});
```

`loginAs(page, username)`由`frontend/tests/helpers/auth.ts`实现，通过真实演示登录接口获取会话；口令从测试环境读，不改服务器授权。

- [ ] 实现外壳/token、路由和状态组件；先接真实me/健康接口，不用伪数据绿勾标已完成。
- [ ] 执行`npm run test -- tests/api.test.ts`和`npx playwright test tests/shell.spec.ts`；人工1440px核对侧栏/字重/键盘focus。提交本切片。

### T15：两业务工作台与本人记录

**Files:** Create `src/features/analysis/{AnalysisPage.tsx,resultModel.ts,ResultCharts.tsx}`、`knowledge/{KnowledgePage.tsx,SourcePanel.tsx}`、`personal/{HistoryPage.tsx,FeedbackPage.tsx,PreferencesPage.tsx}`；`tests/{workspaces.spec.ts,resultModel.test.ts}`。

**Interfaces:** Consumes `RunView`、`AnalysisResult`、`KnowledgeAnswer`、`SourceView`；Produces UI状态、结构化条件更新、反馈/本地草稿操作。数据格式见02/03，事件只驱动展示，不在前端改后台计算值。

- [ ] 测试旧run响应晚到被丢弃；引用抽屉按source_id请求；未知图表类型降为数据表而非执行脚本。

```ts
test('只接受当前run的结果', () => {
  const state = { activeRunId: 'new', result: null };
  expect(acceptResult(state, { run_id: 'old' })).toEqual(state);
});
```

`acceptResult(state,event)`定义于`resultModel.ts`，仅匹配活动run_id及条件修订号时更新；切换请求同时abort旧fetch，服务器取消另走明确API。

- [ ] 实现两布局及条件/引用/草稿/反馈/个人设置；接入真实T08/T12响应。金额单位切换仅重渲染，业务过滤变化新查询。
- [ ] `npm run test -- tests/resultModel.test.ts`；`npx playwright test tests/workspaces.spec.ts`覆盖成功/澄清/无数据/故障/拒绝/引用失效。人工1280与1440、键盘和缩放检查；各保存一张实际截图再提交。

### T16：六后台入口与候选状态联动

**Files:** Create `src/features/{agents,datasets,assets,feedback,releases,runtime}/*Page.tsx`及各自表单/详情组件；`tests/admin.spec.ts`。

**Interfaces:** Consumes `CandidateView`、`JobView`、`ValidationView`、`ReleaseView`和capabilities；Produces草案编辑/验证/激活/取消请求，所有写请求带预期修订号或candidate_hash。

- [ ] Playwright先写“修改候选使旧验证失效”和“请求取消不立刻显示终态”用例。

```ts
test('草案变更后不能沿用旧验证发布', async ({ page }) => {
  await openValidatedCandidate(page);
  await page.getByLabel('证据top-k').fill('7');
  await page.getByRole('button', { name: '保存草案' }).click();
  await expect(page.getByText('已变更，需要重新验证')).toBeVisible();
  await expect(page.getByRole('button', { name: '激活' })).toBeDisabled();
});
```

`openValidatedCandidate(page)`为测试fixture：创建隔离候选、调用受控验证接口并打开其详情；不伪造实际评测通过。

- [ ] 实现六页面列表/详情和前述配置tab/生成器/反馈布局；把发布、内容阅读、权限管理拆成独立能力。运行日志分页脱敏，不做全聊天检索平台。
- [ ] `npx playwright test tests/admin.spec.ts`；以业务/内容/技术/权限管理账号分别截图并核对响应字段。直接调无权接口仍403后提交。

## 5. 页面人工验收记录

每页记录：视口、账号、数据/资料/发布版本、输入、实际动作、截图、阻断问题。对照效果图只评价层级、间距、颜色、主流程和信息密度；不能要求像素复刻图片中的错误拼字或虚构数值。页面通过与业务/真实模型通过分别打勾，记录归`reports/manual-ui.md`。
