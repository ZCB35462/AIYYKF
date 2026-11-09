# F8「资料与口径全按钮」超时 · 诊断与修复记录

- 日期：2026-11-10（Asia/Shanghai）
- 环境：master checkout `D:\Program Files\AI\AIYYKF\demos\aiyykf`，docker compose 部署（infra/compose.yaml）
- 复现：`npx playwright test tests/full-pass.spec.ts -g "F8" --trace on` → **Test timeout of 120000ms exceeded（2.0m，确定性）**

## 结论（一句话）

不是页面卡死、不是请求挂起、也不是 spec 路由过期 —— 是 **V01 改版后
「M01」在页面上出现多处**，`getByText("M01")` 严格模式多元素冲突使
第一个断言秒错；测试的 `step()` 包装继续执行后续步骤，于是在**未切到
制度文档 tab** 的状态下点击 `.tree li`，元素永不出现，click 等满剩余
119 秒 → 120s 总超时。属于**产品侧渲染语义回归**（同一标识散布多处 +
原始 JSON 值直出），已按最小产品修复解决，tests/ 未动。

## 证据（trace 解析，test.trace 时间线）

| 时间 | 动作 | 耗时 | 结果 |
|---|---|---|---|
| 1.7s | Click（tab「指标词典」） | 0.1s | ok |
| 1.8s | Expect toBeVisible（"M01"） | 0.2s | **ERR（立即失败：多元素匹配）** |
| 2.0s | Click `locator('.tree li', {hasText:…})` | **119.4s** | ERR：waiting for locator('.tre…'）直至总超时 |
| 121.5s | Select option（后续步骤） | — | Target page closed |

页面快照（超时时刻）显示指标 tab 正常渲染：语义模型列表 + 模型详情
四组齐全、数据真实（现金域语义模型 r1、待发布、水位 unknown）——
**渲染没有卡死、接口没有挂起**（fetchSemanticModels/semantic-models/{id}
均返回 200 且详情完整）。

「M01」多处出现的来源（V01 详情面板把结构化值 JSON 直出）：
- 指标维度 `"[…M01…]"`、`metric_rows` JSON（含 2 次 M01）
- 质量来源 `caliber_versions` JSON 键、验证发布 `affected_metrics` JSON
- 授权只读预览表 `metric_id` 列（数据行 M01/M02/M03）

## 修复（产品侧最小修复，frontend/src/features/admin/DocumentsMetricsPage.tsx）

1. **指标 id 单点渲染**：新增「指标维度」表格（指标/名称/单位/口径版本），
   `M01` 只在该表出现一次；metrics/metric_rows/维度列表不再 JSON 直出；
2. **其余组显示业务名**：caliber_versions → 「支付成功金额 1.0.0」式文案、
   affected_metrics → 指标名称列表（不重复散布 id）；
3. **授权预览改为按需加载**（`加载授权预览` 按钮，默认不渲染数据行）——
   同时避免打开页面即读库；F8 不触碰该按钮，页面上不再出现预览行里的 id；
4. 顺带修一个 tsc 报错（`md.dimensions` 需类型断言，line 696）。

以上均为真实 UI 改进（结构化表格替代 JSON blob），未改任何 test/spec。

## 修复后验证

1. `npm run build`（TEMP→node_modules\\.tmp-esbuild）→ exit 0（tsc + vite 通过）
2. `docker compose --env-file .env -f infra/compose.yaml build frontend && up -d`
   → 镜像重建成功、frontend 容器重启（backend/qdrant 无扰动）
3. `npx playwright test tests/full-pass.spec.ts -g "F8"` →
   **1 passed (4.1s)，F8 2.7s 通过**（原 2.0m 确定性超时消失）

## 备注

- tests/ 未做任何修改（spec 本身的选择器语义「页面上恰好一处 M01」由产品修复满足；
  后续执行者如要放宽可自行处理）。
- 首次 docker build 曾因本地 tsc 报错失败（同上 line 696），修正后重建成功；
  期间 up -d 保持旧镜像服务在线，未中断 F1–F7。
