// 六段式卡片截图：归因提问 → 全卡截图（真实模型）
import { test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("六段式卡片截图", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月期间净收款是多少？为什么下降，主要是哪个渠道？");
  await page.getByRole("button", { name: "提问" }).click();
  await page.getByText(/⑤/).first().waitFor({ timeout: 180000 });
  await page.waitForTimeout(1500);
  await page.screenshot({ path: "test-results/six-card.png", fullPage: false });
  await page.screenshot({ path: "test-results/six-card-full.png", fullPage: true });
  console.log("SIX_CARD_CAPTURED");
});
