// 截图：⑥口径无指标编号 + 查询 SQL 技术核对区
import { test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("SQL核对区截图", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  for (let i = 0; i < 2; i++) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月期间净收款为什么下降？主要差在哪个渠道？");
    await page.getByRole("button", { name: "提问" }).click();
    await page.waitForTimeout(3000);
    if (await page.getByText("来自提问").first().isVisible()) break;
  }
  await page.waitForTimeout(2500);
  await page.getByText(/查询 SQL 与受控图表定义/).click();
  await page.waitForTimeout(400);
  const sqlBox = page.locator("details", { hasText: "查询 SQL 与受控图表定义" });
  console.log("SQL_PRE_COUNT:", await sqlBox.locator("pre").count());
  console.log("SQL_HEAD:", (await sqlBox.locator("pre").first().textContent() || "").slice(0, 120));
  const method = await page.locator(".six-h", { hasText: "统计口径" }).first().isVisible();
  console.log("METHOD_OK:", method);
  await sqlBox.scrollIntoViewIfNeeded();
  await page.waitForTimeout(300);
  await page.screenshot({ path: "test-results/sql-area.png", fullPage: false });
  console.log("SQL_CAPTURED");
});
