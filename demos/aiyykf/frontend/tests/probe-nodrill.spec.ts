// 截图：无"继续下钻"按钮行 + 历史卡带"回到此卡"
import { test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("无下钻按钮行+回到此卡截图", async ({ page }) => {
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
  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月支付金额是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await page.waitForTimeout(8000);
  await page.screenshot({ path: "test-results/nodrill-card.png", fullPage: true });
  console.log("NODRILL_CAPTURED");
});
