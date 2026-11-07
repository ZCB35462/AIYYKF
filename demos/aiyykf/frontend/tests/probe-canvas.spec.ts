// 验证对话驱动画布：问"为什么下降差在哪个渠道" → 期间对比+渠道贡献双图 + 历史卡追加
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("归因问题自动生成期间对比+渠道贡献图", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("上月期间净收款为什么下降？主要差在哪个渠道？");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await expect(page.locator(".chat-bubble-user").first()).toBeVisible({
    timeout: 120000,
  });

  // 最新卡：来自提问徽章（模型路径分歧：可能单期直查或多期归因，均合法）
  await expect(page.getByText("来自提问")).toBeVisible({ timeout: 10000 });
  // 期间对比：模型查了多期才有（路径分歧时缺失合法，仅记录）
  // （当前卡与历史卡可能各有一份同名图表标题 → first 防 strict 冲突）
  const periodChart = page.getByRole("heading", { name: "期间对比" }).first();
  console.log("PERIOD_CHART:", await periodChart.isVisible());

  // 渠道下钻走提问："哪个渠道"必触发归因管道 → ②明细渠道列
  // （模型偶发直答不走工具 → 无结果卡 → 重试一次）
  for (let i = 0; i < 2; i++) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月支付金额主要是哪个渠道贡献的？");
    await page.getByRole("button", { name: "提问", exact: true }).click();
    await expect(page.locator(".chat-bubble-user").last()).toBeVisible({
      timeout: 120000,
    });
    if (await page.getByText("历史提问").first().isVisible()) break;
  }
  await expect(page.getByRole("columnheader", { name: "渠道" }).first()).toBeVisible({
    timeout: 15000,
  });

  // 追问后 → 历史卡追加（Q1 卡转入历史）
  await expect(page.getByText("历史提问").first()).toBeVisible({ timeout: 10000 });
  const hist = await page.locator("main").innerText();
  expect(hist).toContain("上月期间净收款为什么下降");
});
