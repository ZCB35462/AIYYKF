// 验证：提问后结果区自动渲染（提问驱动，图01 工作流）
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("提问驱动结果区：KPI/图表/来自提问徽章/条件回填", async ({ page }) => {
  test.setTimeout(180_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  // KPI 行含所问指标（模型可能连带查退款等，第一张卡不定 → 按名定位）
  const payCard = page.locator(".kpi", { hasText: "支付成功金额" }).first();
  // 真模型偶发直接文字作答（不走工具）→ 无结果卡；重问一次兜底。
  // 条件等待：先挂 ask 响应监听再点击，等「回答完成」而非固定时长
  // （真模型观测延迟 6.6–13.2s，气泡出现≠回答完成）。
  for (let attempt = 0; attempt < 2; attempt++) {
    await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
    const askResp = page.waitForResponse(
      (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
      { timeout: 90_000 }
    );
    await page.getByRole("button", { name: "提问", exact: true }).click();
    await expect(page.locator(".chat-bubble-user").first()).toBeVisible({
      timeout: 90000,
    });
    await askResp;
    // 本轮成功条件：结果卡在场「且」渲染出所问指标的 KPI 卡 ——
    // 模型偶发直答无卡、或探索出的卡不含所问指标时重试（实测 1/3 轮出现），
    // 否则后续按名定位会在卡缺失上误报。
    const badgeReady = await page
      .getByText("来自提问")
      .first()
      .waitFor({ state: "visible", timeout: 20_000 })
      .then(() => true)
      .catch(() => false);
    const payCardReady = await payCard
      .locator(".label")
      .waitFor({ state: "visible", timeout: 20_000 })
      .then(() => true)
      .catch(() => false);
    if (badgeReady && payCardReady) break;
  }

  // 结果区被 Agent 查询驱动（显式 30s：等 ask 响应到达后的结果卡渲染）
  await expect(page.getByText("来自提问")).toBeVisible({ timeout: 30_000 });
  // KPI 首卡可能是模型的下钻子集查询：显式 20s 按名等目标卡渲染，替代 5s 短等
  await expect(payCard.locator(".label")).toHaveText(/支付成功金额/, {
    timeout: 20000,
  });
  // 条件回填：chips 显示中文指标与 Agent 用的期间
  const chips = await page.locator(".chip-row .badge").allTextContents();
  expect(chips.join("|")).toContain("支付成功金额");
  expect(chips.join("|")).toMatch(/期间：2026-02/);
  // 「所问指标的总额必在结论摘要在场」——原断言硬编码 100,000，数据加厚后 2 月支付成功
  // 金额已变为 53,050（retail-demo-v1 固定 seed），绝对值锚定会随造数演进反复过期。
  // 改为一致性断言：期望值取自受控 KPI 卡（非模型编造），断言结论摘要正文写出同一数字。
  // KPI 首卡可能是模型的下钻子集查询，故按名取「支付成功金额」卡（不锚第一卡）。
  const payValue = (await payCard.locator(".value").first().innerText()).replace(/\s+/g, "");
  const payNum = payValue.replace(/[^\d,]+.*$/, ""); // "53,050.00 元" → "53,050"
  expect(payNum.length).toBeGreaterThan(0);
  // 结论载体兼容两路径：六段式卡（.six-summary）或旧渲染回退（模型未按六段输出时）——
  // 回退路径用助手回答气泡承载结论，否则 .six-summary 不存在时本断言会在内层等待上误报。
  const summaryLoc = page.locator(".six-summary").first();
  const conclusionText = (await summaryLoc.count())
    ? await summaryLoc.innerText()
    : await page.locator(".chat-bubble-assistant").last().innerText();
  expect(conclusionText.replace(/\s+/g, "")).toContain(payNum);

  // 下钻接续走提问（ChatBI 范式）："哪个渠道"触发归因管道 → ②明细渠道列
  // （②六段表与折叠明细表都有渠道列 → first）
  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月支付金额主要是哪个渠道贡献的？");
  const askResp2 = page.waitForResponse(
    (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
    { timeout: 90_000 }
  );
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await expect(page.locator(".chat-bubble-user").last()).toBeVisible({ timeout: 90000 });
  await askResp2;
  // 渠道列随归因结果卡渲染：显式 30s，替代贴着气泡的 15s 短等
  await expect(page.getByRole("columnheader", { name: "渠道" }).first()).toBeVisible({
    timeout: 30000,
  });
});
