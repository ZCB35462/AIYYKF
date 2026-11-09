// 验证：few-shot 面板渲染 + 提问后收割刷新
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("few-shot 面板可见且提问后刷新", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  // 面板存在（例库可能为空或已有条目）
  await expect(page.getByText(/示例库 · 自学习飞轮/)).toBeVisible();
  // 展开面板
  await page.getByText(/示例库 · 自学习飞轮/).click();
  // 提问（真实模型，重试一次）。
  // 条件等待：先挂 ask 响应监听再点击，回答完成后等结果卡 ——
  // 替代固定 sleep(3000)（真模型观测延迟 6.6–13.2s，气泡出现≠回答完成）。
  for (let i = 0; i < 2; i++) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月期间净收款是多少？");
    const askResp = page.waitForResponse(
      (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
      { timeout: 90_000 }
    );
    await page.getByRole("button", { name: "提问" }).click();
    await askResp;
    const cardReady = await page
      .getByText("来自提问")
      .first()
      .waitFor({ state: "visible", timeout: 20_000 })
      .then(() => true)
      .catch(() => false);
    if (cardReady) break;
  }
  await expect(page.getByText("来自提问").first()).toBeVisible({ timeout: 60000 });
  // 例库应含该问句（收割是回答后的异步动作）：显式 30s 等计数从 0 变为 ≥1，
  // 替代 sleep(1500)+5s 短等的固定组合。
  await expect(page.getByText(/示例库 · 自学习飞轮（[1-9]/)).toBeVisible({ timeout: 30000 });
  await expect(page.getByText("2月期间净收款是多少？").first()).toBeVisible();
  await page.screenshot({ path: "test-results/fewshot-panel.png", fullPage: false });
  console.log("FEWSHOT_PANEL_OK");
});
