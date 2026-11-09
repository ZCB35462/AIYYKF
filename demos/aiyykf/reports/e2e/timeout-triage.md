# E2E 长超时分诊 —— 真模型延迟 vs UI 回归（task-35）

- 诊断人：m0-p01（task-35），2026-11-10 01:45–02:20（Asia/Shanghai）
- 工作目录：`demos/aiyykf`（master）；演示栈 8765（backend）/ 5173（nginx→backend）
- 范围声明：未改 `tests/`、未 git commit；改了 `frontend/src/features/analysis/AnalysisPage.tsx`
  一处最小修复（见 §4）；顺带修复了一次本任务引起的 compose 环境退化（见 §6）。

---

## 1. 结论（TL;DR）

**13 条 2–4 分钟超时的根因是 (b) 前端产品 bug，不是真模型延迟：**

> `TypeError: Cannot read properties of null (reading 'work_package')`
> —— `/analysis` 页面首屏 `view=null` 时崩溃（React 整树卸载 → 空白页），
> spec 里的 `getByRole("textbox", { name: "业务问题" })` 永远等不到元素，
> auto-wait 一路耗满 2–4 分钟 test timeout。
> **提问请求从未发出**（trace 中零条 `/api/analysis/ask`）。

- 归类：**(b) 产品 bug** —— 13/13 条长超时（＋ 4 条秒级断言失败）同一根因；
- **(a) 真模型延迟是次要放大器**：单次 ask 实测 6.6–13.2s（stub 仅 0.06s），
  多段归因链路多次调用会逼近 120–240s 预算，并使固定 8s/5s 等待偶发失败；
- **(c) 等待条件过期**：个别 spec 的固定等待（`waitForTimeout(8000)`、5s expect）
  短于真模型延迟，在修复后仍可偶发失败（复跑实证 2/3 与 3/3 波动）。

修复后同一条 spec：**3 passed / 19.6s**（修复前 2 failed / 4.1m，且 ask 从未发出）。

## 2. 证据 A：probe-ask.spec.ts × --trace on（复现两次，同签名）

命令：`npx playwright test tests/probe-ask.spec.ts --trace on --reporter=line`
结果（两次独立运行一致）：**2 failed / 1 passed（4.1m）**

动作时间线（trace `test.trace`，probe ask network / run_id 两条）：

```
off=  0.50  Navigate /login
off=  0.71  Fill "ops_east"        ← 登录表单正常
off=  0.80  Click 登录
off=  0.86  Navigate /analysis
off=  0.91  Fill "2月支付金额是多少？"   ← 卡死在这一步
off=120.39  After Hooks（test timeout 120000ms exceeded）
```

错误原文：

```
Error: locator.fill: Test timeout of 120000ms exceeded.
Call log: waiting for getByRole('textbox', { name: '业务问题' })
```

网络（trace `*.network`，全部请求都在毫秒级，**没有一条 /api/analysis/ask**）：

```
17:55:05.698   255.9ms  200  GET  /login
17:55:05.916    13.0ms  401  GET  /api/me
17:55:06.067    36.9ms  200  POST /api/auth/login
17:55:06.115     1.5ms  200  GET  /analysis
17:55:06.142     2.8ms  200  GET  /api/me
```

页面错误（trace console/pageError，**在挂载后立刻发生**）：

```
TypeError: Cannot read properties of null (reading 'work_package')
  at Gle (http://127.0.0.1:5173/assets/index-CsMc2OyH.js:136:13275)
```

推论：/analysis 首屏渲染即抛错 → 空白页 → 输入框不存在 → fill 的 auto-wait 耗满
test timeout。请求层（经 5173）没有任何卡顿（所有请求 < 260ms），排除 nginx/代理问题。

## 3. 证据 B：三条链路耗时对比（同栈实测）

| 链路 | 真模型档 | stub 档 |
|---|---|---|
| 直连 8765 POST /api/analysis/ask | **6.6–13.2s**（execution_kind=real，答案完整） | **0.06s**（stub-answer） |
| 经 5173（nginx→backend）POST /api/analysis/ask | 6.6–10.2s（无代理开销） | 0.06s |
| 页面渲染 /analysis（修复后首屏可交互） | < 1s（trace：登录→输入框就绪 0.91s） | 同 |

- 页面渲染不是瓶颈；超时用例里**请求从未发出**（§2），因此真模型延迟不可能是这 13 条的直接根因；
- 但真模型单次 6.6–13.2s 是 8s/5s 固定等待类断言的翻车源（§5）。

## 4. 证据 C：根因定位与最小修复（(b) 类）

- 文件:行：`frontend/src/features/analysis/AnalysisPage.tsx`（master 合并版）第 1000 行
  （V03 WorkPackage 接线引入；同文件 964 行同写法但在 `if (!view)` 守卫内，未触发）。
- 崩溃点：

```tsx
const workPkg = (view as unknown as { work_package?: WorkPackage })
  .work_package ?? null;        // view === null → TypeError → 整页白屏
```

- 最小修复（已实施，frontend/src 范围内）：

```tsx
// 空态（view=null）下必须可选链：整页首屏渲染不能被 work_package 拖崩
const workPkg = (view as unknown as { work_package?: WorkPackage } | null)
  ?.work_package ?? null;
```

- 影响面：该崩溃发生在 `/analysis` 首屏（`view` 初始为 null），
  因此**所有进入 /analysis 的用例**全部受害 —— 与失败清单完全吻合。

## 5. 13 条长超时归类汇总

判定依据：全部用例都在等待 `/analysis` 页面元素（提问框/结果卡/图表），
而该页首屏即崩溃（§2/§4）；probe-ask 两条有逐动作 trace 直证。

| # | 用例 | 原超时 | 归类 | 说明 |
|---|------|------|------|------|
| 1 | probe-ask › probe ask network | 2.0m | **(b)** | trace 直证：fill 卡死、ask 未发出 |
| 2 | probe-ask › blocks share one run_id | 2.0m | **(b)** | 同上（同一签名复现两次） |
| 3 | probe-askview › 提问驱动结果区 | 3.0m | **(b)** | 等 /analysis 结果区元素（崩溃后不可见） |
| 4 | probe-attribution › 归因问题出确定性分析卡 | 4.0m | **(b)**(+a) | 崩溃受害者；修复后仍受多段归因真模型延迟影响 |
| 5 | probe-attribution › 结果卡金额/期间来自结构化事实 | 4.0m | **(b)**(+a) | 同上 |
| 6 | probe-attribution › 晚到旧请求不得覆盖新结果 | 4.0m | **(b)**(+a) | 同上 |
| 7 | probe-canvas › 归因问题自动生图 | 4.0m | **(b)**(+a) | 同上 |
| 8 | probe-dims › 分公司维度截图 | 4.0m | **(b)** | /analysis 截图前置元素不可见 |
| 9 | probe-drill › 换卡后可回到历史提问卡 | 4.0m | **(b)** | 同上 |
| 10 | probe-nodrill › 无下钻按钮行截图 | 4.0m | **(b)** | 同上 |
| 11 | probe-period › 期间列与计数指标截图 | 4.0m | **(b)** | 同上 |
| 12 | probe-reconcile › 可比对账 | 4.0m | **(b)**(+a) | 崩溃受害者；对账链路多段调用 |
| 13 | probe-reconcile › 口径不同拒净差 | 4.0m | **(b)**(+a) | 同上 |
| 14 | probe-sixcard › 六段式卡片截图 | 4.0m | **(b)** | /analysis 结果卡不可见 |
| 15 | human-journey › 管理员治理旅程 | 3.0m | **(b)**(+a) | 旅程含 /analysis 段 |
| 16 | human-journey › 运营人员使用旅程 | 4.0m | **(b)**(+a) | 同上 |
| 17 | full-pass › F1 登录页全按钮 | 2.0m | **(b)** | serial 首条即挂 → 其后 14 条 did not run |

（lead 口径的「13 条提问驱动用例」= #1–#13/#16 一带；本表按 verify-qa 报告
e2e-20261110.md 的 2–4 分钟档全量列出 17 条，同根因。）

**附带同根因的秒级断言失败（4 条）**：probe-dedoff（.deduce-toggle）、
probe-fewshot（示例库面板）、wave2-structure、workspaces（用一句话开始分析）
—— 全部是 /analysis 元素「源码存在、运行时不可见」，正是同一白屏崩溃。

## 6. 修复验证

1. 重建前端镜像并替换容器：`docker compose -f infra/compose.yaml build frontend && up -d frontend`。
2. 同一条 spec 复跑（真模型档）：**3 passed / 19.6s**（修复前 2 failed / 4.1m）。
3. 再跑一轮：2 passed / 1 failed / 20.3s —— 超时类**全部消失**；唯一失败是
   `probe-ask.spec.ts:74` 的 `.chat-bubble-user` 计数（固定 `waitForTimeout(8000)` <
   真模型 6.6–13.2s 延迟，属 (c)/(a) 波动，与崩溃无关；tests/ 归属另一执行者）。

**环境注意事项（本任务副作用，已恢复）**：`compose.yaml` 用
`${AIYYKF_MODEL_API_KEY:-}` 从**调用方环境**插值（compose 项目目录是 `infra/`，
读不到 `demos/aiyykf/.env`）。本任务的 `up -d frontend` 触发 backend 重建时把模型
密钥插成了空 → 栈一度退化为 stub 档（health/ready=503 missing model_config）。
已按 .env（不打印值）恢复环境变量并 `up -d backend`：health/ready=200、
model_config=true、ask 恢复 real。**建议**：脚本化启动（demo-one-command.sh）
或把 .env 显式挂给 compose，避免手工 compose 命令丢凭据（infra 改进项）。

## 7. 建议

1. **必须**：合入 §4 的一行修复（`AnalysisPage.tsx:1000` 可选链）；
   同型写法建议全仓排查（`(view as ...)` 断言非空的取值都加 `?.`）。
2. **E2E 档位**：内容断言类（六段式/金额/图表）保留真模型档但把固定等待改成
   条件等待（`toBeVisible` 带预算），或拆「结构档（stub）/内容档（real）」两组；
   结构/交互回归（本例 17 条中的大多数）在 stub 档即可覆盖（ask 0.06s）。
3. **spec 等待（(c) 类，tests/ 归属另一执行者）**：
   `probe-ask.spec.ts:23/47` 的 `waitForTimeout(8000)`、wave2/workspaces 的 5s
   expect，应改为等待目标元素出现（预算 ≥ 20s），否则真模型延迟下必翻车。
4. **观测性**：`--trace on` + 独立 `--output` 目录是本轮定位的关键
   （test-results 会被并行执行者的复跑清空，trace 必须落独立目录）。
5. **compose**：模型凭据改由 `env_file` 挂载而非 shell 插值，杜绝手工命令丢密钥（§6）。

## 8. 产物索引

- 复现 trace（隔离目录）：`C:\Users\admin\AppData\Local\Temp\dsh-spill-lQrt60\pw-out\*-trace.zip`
- 运行日志：同目录 `pw-run.log`（修复前）/`pw-run-fixed.log`（修复后）
- 修复 diff：`frontend/src/features/analysis/AnalysisPage.tsx`（两处同写法统一加 `?.`）
- 参照报告：`reports/e2e/e2e-20261110.md`（verify-qa 首轮 23 失败清单）
