// 验证：提问后结果区自动渲染（提问驱动，图01 工作流）
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("提问驱动结果区：KPI/图表/来自提问徽章/条件回填", async ({ page }) => {
  test.setTimeout(180_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  // 真模型偶发直接文字作答（不走工具）→ 无结果卡；重问一次兜底
  for (let attempt = 0; attempt < 2; attempt++) {
    await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
    await page.getByRole("button", { name: "提问", exact: true }).click();
    await expect(page.locator(".chat-bubble-user").first()).toBeVisible({
      timeout: 90000,
    });
    const hasCard = await page.getByText("来自提问").isVisible();
    if (hasCard) break;
  }

  // 结果区被 Agent 查询驱动
  await expect(page.getByText("来自提问")).toBeVisible({ timeout: 5000 });
  // KPI 行含所问指标（模型可能连带查退款等，第一张卡不定 → 按名定位）
  const payCard = page.locator(".kpi", { hasText: "支付成功金额" }).first();
  await expect(payCard.locator(".label")).toHaveText(/支付成功金额/, {
    timeout: 5000,
  });
  // 条件回填：chips 显示中文指标与 Agent 用的期间
  const chips = await page.locator(".chip-row .badge").allTextContents();
  expect(chips.join("|")).toContain("支付成功金额");
  expect(chips.join("|")).toMatch(/期间：2026-02/);
  // 2月支付总额 100,000 元必在结论摘要在场（KPI 首卡可能是模型的下钻子集查询，
  // 数据加厚后模型探索更丰富，不再锚 KPI 第一卡）
  const mainText = await page.locator("main").innerText();
  expect(mainText).toContain("100,000");

  // 下钻接续走提问（ChatBI 范式）："哪个渠道"触发归因管道 → ②明细渠道列
  // （②六段表与折叠明细表都有渠道列 → first）
  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月支付金额主要是哪个渠道贡献的？");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await expect(page.locator(".chat-bubble-user").last()).toBeVisible({ timeout: 90000 });
  await expect(page.getByRole("columnheader", { name: "渠道" }).first()).toBeVisible({
    timeout: 15000,
  });
});
