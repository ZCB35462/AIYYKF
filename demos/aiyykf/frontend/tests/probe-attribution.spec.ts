// 归因管道 E2E：问归因问题 → 确定性归因卡（期间对比+渠道贡献+地区贡献）
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("归因问题出确定性分析卡", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月期间净收款是多少？为什么下降，主要是哪个渠道？");
  await page.getByRole("button", { name: "提问" }).click();
  // ask 完成 → 归因管道跑 6 个受控查询 → 归因卡
  await expect(page.getByText(/归因分析为确定性受控查询/)).toBeVisible({
    timeout: 120000,
  });
  // 三张叙事图齐全（期间对比可能出现在当前卡与历史卡两处 → first）
  await expect(page.getByRole("heading", { name: "期间对比" }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: /渠道贡献/ }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: /地区贡献/ }).first()).toBeVisible();
  // 渠道明细含变动列（②六段表直出，无需展开折叠区）
  await expect(page.getByRole("columnheader", { name: "渠道" }).first()).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "变动（元）" }).first()).toBeVisible();
  // 模型文字归因也在气泡中
  await expect(page.locator(".chat-bubble-assistant").first()).toBeVisible();
});
