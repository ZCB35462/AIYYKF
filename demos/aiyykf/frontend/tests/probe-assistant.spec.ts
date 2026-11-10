// P6-C 企业助手 E2E：/assistant 统一提问（数据 + 制度同屏）。
// 需要运行中的前后端服务与真模型栈；断言口径与产品契约对齐：
//   - 混合问题 → 数据块 + 制度块同屏（partial 允许：块内可显示「不可用」状态）；
//   - answer_run_id（ans-<16hex>）可见，两块共用同一 id；
//   - 零泄漏：页面不得出现 SQL / 物理表名（视图层清洗后仍需兜底断言）；
//   - 纯制度问题 → 只有制度块，数据块不得出现。
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("混合问题：数据块+制度块同屏（partial 允许），answer_run_id 可见，无 SQL/物理表名", async ({
  page,
}) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/assistant");
  await page
    .getByRole("textbox", { name: "企业助手问题" })
    .fill("上月销售部报销金额多少，出差交通费需要哪些附件");
  // 条件等待：先挂 /api/assistant/ask 响应监听再点击（真模型 ask 需要时间），
  // 等「回答真的完成」而非固定时长。
  const askResp = page.waitForResponse(
    (r) => r.url().includes("/api/assistant/ask") && r.request().method() === "POST",
    { timeout: 120_000 }
  );
  await page.getByRole("button", { name: "提问" }).click();
  await askResp;
  // 数据块 + 制度块同屏（partial 允许：块内可标注「不可用」，但两块必须在场）
  await expect(page.getByRole("heading", { name: "数据侧（受控查询）" })).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByRole("heading", { name: "制度侧（授权语料）" })).toBeVisible({
    timeout: 30_000,
  });
  // answer_run_id 可见（ans-<16hex>，两块共用同一 id）
  await expect(
    page.locator("code", { hasText: /^ans-[0-9a-f]{16}/ }).first()
  ).toBeVisible({ timeout: 15_000 });
  // 零泄漏兜底断言：页面文本不得出现 SQL / 物理表名
  await expect(page.locator("body")).not.toContainText("SELECT");
  await expect(page.locator("body")).not.toContainText("ads_cash_metric");
  await expect(page.locator("body")).not.toContainText("dwd_cash_fact");
  await expect(page.locator("body")).not.toContainText("cash_events");
});

test("纯制度问题：只有制度块（数据块不得出现）", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/assistant");
  await page
    .getByRole("textbox", { name: "企业助手问题" })
    .fill("出差交通费需要哪些附件？");
  const askResp = page.waitForResponse(
    (r) => r.url().includes("/api/assistant/ask") && r.request().method() === "POST",
    { timeout: 120_000 }
  );
  await page.getByRole("button", { name: "提问" }).click();
  await askResp;
  await expect(page.getByRole("heading", { name: "制度侧（授权语料）" })).toBeVisible({
    timeout: 30_000,
  });
  // 只有制度块：数据块不得出现
  await expect(page.getByRole("heading", { name: "数据侧（受控查询）" })).toHaveCount(0);
  await expect(
    page.locator("code", { hasText: /^ans-[0-9a-f]{16}/ }).first()
  ).toBeVisible({ timeout: 15_000 });
});
