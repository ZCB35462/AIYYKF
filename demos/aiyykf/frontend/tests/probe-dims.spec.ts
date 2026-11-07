// 截图：维度表扩充后——分公司/地区中文维度出图
import { test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("分公司维度截图", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  for (let i = 0; i < 2; i++) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月各分公司的支付金额分别是多少？哪个分公司最高？");
    await page.getByRole("button", { name: "提问" }).click();
    await page.waitForTimeout(3000);
    if (await page.getByText("来自提问").first().isVisible()) break;
  }
  await page.waitForTimeout(2500);
  const main = await page.locator("main").innerText();
  console.log("HAS_BRANCH:", main.includes("分公司"));
  console.log("HAS_CN_REGION:", /华东|华南|华北|华西/.test(main));
  await page.screenshot({ path: "test-results/dims-card.png", fullPage: true });
  console.log("DIMS_CAPTURED");
});
