// 截图：无"继续下钻"按钮行 + 历史卡带"回到此卡"
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("无下钻按钮行+回到此卡截图", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  // 条件等待：先挂 ask 响应监听再点击，回答完成后等结果卡 ——
  // 替代固定 sleep(3000/2500/8000)（真模型观测延迟 6.6–13.2s）。
  for (let i = 0; i < 2; i++) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月期间净收款为什么下降？主要差在哪个渠道？");
    const askResp = page.waitForResponse(
      (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
      { timeout: 90_000 }
    );
    await page.getByRole("button", { name: "提问" }).click();
    await askResp;
    const cardReady = await page
      .getByText("来自提问")
      .first()
      .waitFor({ state: "visible", timeout: 20_000 })
      .then(() => true)
      .catch(() => false);
    if (cardReady) break;
  }
  await expect(page.getByText("来自提问").first()).toBeVisible({ timeout: 30_000 });
  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月支付金额是多少？");
  const askResp2 = page.waitForResponse(
    (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
    { timeout: 90_000 }
  );
  await page.getByRole("button", { name: "提问" }).click();
  await askResp2;
  // 截图的目标状态：Q2 完成后 Q1 转入历史卡并带「回到此卡」按钮（显式 60s），
  // 条件达成才截屏 —— 替代盲等 8s 拍到中间态。
  await expect(page.getByRole("button", { name: "回到此卡" }).first()).toBeVisible({
    timeout: 60000,
  });
  await page.screenshot({ path: "test-results/nodrill-card.png", fullPage: true });
  console.log("NODRILL_CAPTURED");
});
