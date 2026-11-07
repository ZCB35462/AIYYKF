// 截图：期间列中文 + 计数指标原值（问订单数和客单价，覆盖 M04/M06）
import { test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("期间列与计数指标截图", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  for (let i = 0; i < 2; i++) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月的支付订单数和客单价是多少？跟1月比怎么样？");
    await page.getByRole("button", { name: "提问" }).click();
    await page.waitForTimeout(3000);
    if (await page.getByText("来自提问").first().isVisible()) break;
  }
  await page.waitForTimeout(2500);
  const main = await page.locator("main").innerText();
  console.log("PERIOD_CN:", /1月|2月/.test(main), "| BAD_period_EN:", main.includes("period"), "| BAD_112_YUAN:", /1\.12\s*元/.test(main));
  await page.screenshot({ path: "test-results/period-cn.png", fullPage: false });
  console.log("PERIOD_CAPTURED");
});
