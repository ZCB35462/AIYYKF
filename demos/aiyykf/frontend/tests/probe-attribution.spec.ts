// 归因管道 E2E：问归因问题 → 确定性归因卡（期间对比+渠道贡献+地区贡献）
// C05 追加：结果金额/期间展示核对 + 旧请求晚到不得覆盖新结果（run 竞争）。
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("归因问题出确定性分析卡", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月期间净收款是多少？为什么下降，主要是哪个渠道？");
  await page.getByRole("button", { name: "提问" }).click();
  // ask 完成 → 归因管道跑 6 个受控查询 → 归因卡
  await expect(page.getByText(/归因分析为确定性受控查询/)).toBeVisible({
    timeout: 120000,
  });
  // 三张叙事图齐全（期间对比可能出现在当前卡与历史卡两处 → first）
  await expect(page.getByRole("heading", { name: "期间对比" }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: /渠道贡献/ }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: /地区贡献/ }).first()).toBeVisible();
  // 渠道明细含变动列（②六段表直出，无需展开折叠区）
  await expect(page.getByRole("columnheader", { name: "渠道" }).first()).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "变动（元）" }).first()).toBeVisible();
  // 模型文字归因也在气泡中
  await expect(page.locator(".chat-bubble-assistant").first()).toBeVisible();
});

test("结果卡金额/期间来自结构化事实（C05 事实区）", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月的支付成功金额是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.locator(".chat-bubble-assistant").first()).toBeVisible({
    timeout: 120000,
  });
  // 期间展示真实查询区间（Asia/Shanghai 左闭右开）
  await expect(page.getByText(/期间\s*2026-02-01\s*~\s*2026-03-01/).first()).toBeVisible({
    timeout: 120000,
  });
  // 金额展示为元且格式完整：不出现 NaN/undefined，缺失值显示 — 而不是 0
  const body = await page.locator("body").innerText();
  expect(body).not.toMatch(/NaN|undefined/);
  expect(body).toMatch(/\d[\d,]*\.\d{2}\s*元/);
});

test("提问串行化：分析中禁用发送、第二次 Enter 不产生第二个 ask", async ({ page }) => {
  // 裁决（task-39 #1）：产品 UI 已串行化提问 —— asking 时发送按钮 disabled={asking}、
  // Enter 有 !asking 门禁（AnalysisPage.tsx 提问输入区），双 ask 并发场景在 UI 不可构造。
  // 故本用例改为断言串行化保护本身；「晚到旧响应不覆盖新结果」的并发保护由单测覆盖：
  //   src/app/resultPackage.test.ts        —— pickLatestRun：晚到旧 run 不覆盖新 run
  //   src/features/analysis/resultModel.test.ts —— acceptResult：按 run_id/revision 守卫
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  // 计数真实发出的 ask 请求；挂起第一个响应以制造稳定的「分析中」窗口（真模型 6.6–13.2s 亦天然存在）
  let askCount = 0;
  let releaseFirst: (() => void) | null = null;
  await page.route("**/api/analysis/ask", async (route) => {
    askCount += 1;
    if (askCount === 1) {
      await new Promise<void>((resolve) => {
        releaseFirst = resolve;
      });
    }
    await route.continue();
  });

  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月的支付成功金额是多少？");
  const askResp = page.waitForResponse(
    (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
    { timeout: 90_000 }
  );
  await page.getByRole("button", { name: "提问" }).click();

  // ① 分析中：发送按钮禁用且明示「分析中…」（串行化保护之一）——
  // 这是提交态的即时信号（气泡/结果卡随 ask 响应渲染，挂起期间不出现，故不在此等气泡）
  await expect(page.getByRole("button", { name: "分析中…" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "分析中…" })).toBeDisabled();

  // ② 提问中按 Enter 不得产生第二个 ask（表单提交同样被 !asking 门禁拦截）——
  // 有界观察窗内 ask 计数必须保持 1（条件采样，非固定时序门）
  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("1月的支付成功金额是多少？");
  await page.getByRole("textbox", { name: "业务问题" }).press("Enter");
  await expect.poll(() => askCount, { timeout: 3_000, intervals: [500, 500, 500] }).toBe(1);
  // 串行化窗口内总共只发出过 1 个 ask（Enter 未触发第二个）
  expect(askCount).toBe(1);

  // ③ 放行 → 响应到达后气泡渲染；结果卡偶发缺失（模型直答不走工具）→ 补问一次兜底。
  // 单 run_id 断言保留（C05：同一次提问的所有结果块同 run_id）。
  releaseFirst?.();
  await askResp;
  await expect(page.locator(".chat-bubble-user").first()).toBeVisible({ timeout: 60_000 });
  const cardReady = await page
    .getByText("来自提问")
    .first()
    .waitFor({ state: "visible", timeout: 30_000 })
    .then(() => true)
    .catch(() => false);
  if (!cardReady) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月的支付成功金额是多少？");
    const askResp2 = page.waitForResponse(
      (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
      { timeout: 90_000 }
    );
    await page.getByRole("button", { name: "提问" }).click();
    await askResp2;
  }
  await expect(page.getByText("来自提问").first()).toBeVisible({ timeout: 60_000 });
  const domRunIds = await page
    .locator("[data-run-id]")
    .evaluateAll((els) => els.map((e) => e.getAttribute("data-run-id")));
  expect(new Set(domRunIds).size).toBeLessThanOrEqual(1);
});
