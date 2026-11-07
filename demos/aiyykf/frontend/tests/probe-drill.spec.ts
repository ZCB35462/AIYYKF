// 旧探针（下钻按钮堆叠）随"继续下钻"按钮行移除而退役。
// 新职责：点柱图下钻/换卡把当前 view 换成查询结果后，
// 历史提问卡"回到此卡"能把六段回答卡与查询条件还原（修"点了回不去"）。
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("换卡后可回到历史提问卡（回得去）", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  // Q1：归因问题 → 六段卡 + 渠道列（"哪个渠道"必触发归因管道）
  for (let i = 0; i < 2; i++) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月期间净收款为什么下降？主要差在哪个渠道？");
    await page.getByRole("button", { name: "提问" }).click();
    await expect(page.locator(".chat-bubble-user").first()).toBeVisible({
      timeout: 90000,
    });
    if (await page.getByText("来自提问").isVisible()) break;
  }
  await expect(page.getByText("来自提问").first()).toBeVisible({ timeout: 5000 });
  // 归因管道替换卡面（约1-2s）后再记录 Q1 摘要，作为还原一致性凭据
  await page.waitForTimeout(2500);
  const q1Summary = (await page.locator(".six-summary").first().innerText()).replace(
    /\s+/g,
    ""
  );
  expect(q1Summary.length).toBeGreaterThan(10);

  // Q2：换一个问题 → Q1 转入历史提问卡
  for (let i = 0; i < 2; i++) {
    await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
    await page.getByRole("button", { name: "提问" }).click();
    await expect(page.locator(".chat-bubble-user").last()).toBeVisible({
      timeout: 90000,
    });
    if (await page.getByText("历史提问").first().isVisible()) break;
  }
  await expect(page.getByText("历史提问").first()).toBeVisible({ timeout: 5000 });

  // 回到此卡 → Q1 六段卡恢复为当前结果；历史列表只剩 Q2
  await page.getByRole("button", { name: "回到此卡" }).first().click();
  await expect(
    page.locator(".six-h", { hasText: "结论摘要" }).first()
  ).toBeVisible({ timeout: 5000 });
  await expect(page.getByText("历史提问")).toHaveCount(1);
  // 还原的就是 Q1 那张卡：当前摘要与提问时一致
  // （Q1 问"为什么下降"，模型可能自主补查订单数/客单价，指标集合不定，不按指标断言）
  const main = await page.locator("main").innerText();
  expect(main.replace(/\s+/g, "")).toContain(q1Summary.slice(0, 40));
});
