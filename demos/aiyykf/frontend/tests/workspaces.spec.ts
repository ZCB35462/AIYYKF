// 计划 T15 workspaces.spec.ts：两工作台与个人记录的关键显式状态。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("我的历史显示服务端记录或诚实空态", async ({ page }) => {
  await loginAs(page, page.request, "ops_east");
  await page.goto("/history");
  await expect(page.getByRole("heading", { name: "我的历史" })).toBeVisible();
  // 有服务端 threads → 列表；否则显式空态文案，不允许空白成功
  await expect(
    page.locator(".pick-list, .state-empty").first()
  ).toBeVisible();
});

test("个人偏好保存单位并出现成功提示", async ({ page }) => {
  await loginAs(page, page.request, "ops_east");
  await page.goto("/preferences");
  await page.getByRole("heading", { name: "个人偏好" }).waitFor();
  // 切到"分"再保存保证真实变更（避免与其他用例留下的万元状态撞零变更提示）
  await page.getByRole("radio", { name: "分", exact: true }).check();
  await page.getByRole("button", { name: "保存偏好" }).click();
  await expect(page.getByText("偏好已保存")).toBeVisible();
  // 收尾回万元，保持演示默认
  await page.getByRole("radio", { name: "万元", exact: true }).check();
  await page.getByRole("button", { name: "保存偏好" }).click();
  await expect(page.getByText(/偏好已保存|没有可保存的修改/)).toBeVisible();
});

test("经营分析纯提问驱动（无查询表单），不含 SQL", async ({ page }) => {
  test.setTimeout(120_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  // 表单已移除：引导卡可见，无查询按钮
  await expect(page.getByRole("heading", { name: "用一句话开始分析" })).toBeVisible();
  await expect(page.getByRole("button", { name: "查询", exact: true })).toHaveCount(0);
  // 提问驱动出结果（模型偶发直答不走工具，重试一次）。
  // 条件等待：先挂 ask 响应监听再点击，等「回答完成」而非固定时长
  // （真模型观测延迟 6.6–13.2s，气泡出现≠回答完成）。
  for (let i = 0; i < 2; i++) {
    await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
    const askResp = page.waitForResponse(
      (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
      { timeout: 90_000 }
    );
    await page.getByRole("button", { name: "提问" }).click();
    await expect(page.locator(".chat-bubble-user").first()).toBeVisible({ timeout: 90000 });
    await askResp;
    const cardReady = await page
      .getByText("来自提问")
      .first()
      .waitFor({ state: "visible", timeout: 20_000 })
      .then(() => true)
      .catch(() => false);
    if (cardReady) break;
  }
  // 显式上限 30s：等待 ask 响应到达后的结果卡渲染
  await expect(page.getByText("来自提问")).toBeVisible({ timeout: 30_000 });
  // 业务页不出现 SQL 关键字
  const body = await page.locator("main").innerText();
  expect(body.toLowerCase()).not.toContain("select ");
});
