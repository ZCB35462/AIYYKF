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
  // 提问（真实模型，重试一次）
  for (let i = 0; i < 2; i++) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月期间净收款是多少？");
    await page.getByRole("button", { name: "提问" }).click();
    await page.waitForTimeout(3000);
    if (await page.getByText("来自提问").first().isVisible()) break;
  }
  await expect(page.getByText("来自提问").first()).toBeVisible({ timeout: 60000 });
  await page.waitForTimeout(1500);
  // 例库应含该问句（收割）
  await expect(page.getByText(/示例库 · 自学习飞轮（[1-9]/)).toBeVisible({ timeout: 5000 });
  await expect(page.getByText("2月期间净收款是多少？").first()).toBeVisible();
  await page.screenshot({ path: "test-results/fewshot-panel.png", fullPage: false });
  console.log("FEWSHOT_PANEL_OK");
});
