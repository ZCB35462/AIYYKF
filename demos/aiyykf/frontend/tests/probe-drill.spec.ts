// 旧探针（下钻按钮堆叠）随"继续下钻"按钮行移除而退役。
// 新职责：点柱图下钻/换卡把当前 view 换成查询结果后，
// 历史提问卡"回到此卡"能把六段回答卡与查询条件还原（修"点了回不去"）。
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("换卡后可回到历史提问卡（回得去）", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  // Q1：归因问题 → 六段卡 + 渠道列（"哪个渠道"必触发归因管道）。
  // 条件等待：先挂 ask 响应监听再点击，等「回答完成」而非固定时长
  // （真模型观测延迟 6.6–13.2s，气泡出现≠回答完成）。
  for (let i = 0; i < 2; i++) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月期间净收款为什么下降？主要差在哪个渠道？");
    const askResp = page.waitForResponse(
      (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
      { timeout: 90_000 }
    );
    await page.getByRole("button", { name: "提问" }).click();
    await expect(page.locator(".chat-bubble-user").first()).toBeVisible({
      timeout: 90000,
    });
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
  // 归因管道异步替换卡面（约1-2s）：以「摘要文本连续两次采样一致」作为卡面定稿条件，
  // 替代固定 sleep(2500) —— 防止把中间态摘要当作还原一致性凭据。
  const summaryLoc = page.locator(".six-summary").first();
  await expect(summaryLoc).toBeVisible({ timeout: 30_000 });
  await expect
    .poll(
      async () => {
        const a = (await summaryLoc.innerText()).replace(/\s+/g, "");
        await page.waitForTimeout(400); // 仅作两次采样的间隔，不做时序门
        const b = (await summaryLoc.innerText()).replace(/\s+/g, "");
        return a.length > 0 && a === b;
      },
      { timeout: 20_000, intervals: [500] }
    )
    .toBe(true);
  const q1Summary = (await summaryLoc.innerText()).replace(/\s+/g, "");
  expect(q1Summary.length).toBeGreaterThan(10);

  // Q2：换一个问题 → Q1 转入历史提问卡（同样按 ask 响应 + 历史卡出现做条件等待）
  for (let i = 0; i < 2; i++) {
    await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
    const askResp2 = page.waitForResponse(
      (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
      { timeout: 90_000 }
    );
    await page.getByRole("button", { name: "提问" }).click();
    await expect(page.locator(".chat-bubble-user").last()).toBeVisible({
      timeout: 90000,
    });
    await askResp2;
    const histReady = await page
      .getByText("历史提问")
      .first()
      .waitFor({ state: "visible", timeout: 20_000 })
      .then(() => true)
      .catch(() => false);
    if (histReady) break;
  }
  await expect(page.getByText("历史提问").first()).toBeVisible({ timeout: 30_000 });

  // 回到此卡 → Q1 六段卡恢复为当前结果；历史列表只剩 Q2
  await page.getByRole("button", { name: "回到此卡" }).first().click();
  // 还原路径含会话/卡面恢复：显式 15s（客户端还原渲染），替代 5s 短等
  await expect(
    page.locator(".six-h", { hasText: "结论摘要" }).first()
  ).toBeVisible({ timeout: 15000 });
  await expect(page.getByText("历史提问")).toHaveCount(1);
  // 还原的就是 Q1 那张卡：当前摘要与提问时一致
  // （Q1 问"为什么下降"，模型可能自主补查订单数/客单价，指标集合不定，不按指标断言）
  const main = await page.locator("main").innerText();
  expect(main.replace(/\s+/g, "")).toContain(q1Summary.slice(0, 40));
});
