// 补拍图14状态：生成任务详情（运行中且已请求取消 → 终态）。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test.skip(!process.env.CAPTURE_PAGES, "截图工具：仅 CAPTURE_PAGES=1 时运行");

const OUT = "artifacts/ui-actual-20261024";

test("capture generator job states", async ({ page }) => {
  test.setTimeout(120_000);
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/datasets");
  await page.getByRole("heading", { name: "数据与场景" }).waitFor();

  const name = `job-state-demo-${Date.now().toString(36)}`;
  await page.getByLabel("数据集名称").fill(name);
  await page.getByRole("button", { name: "生成候选数据集" }).click();
  // 任务刚受理即请求取消，抓"已请求取消"意图态
  const cancel = page.getByRole("button", { name: "请求取消" });
  if (await cancel.count()) {
    try {
      await cancel.click({ timeout: 1500 });
    } catch {
      /* 任务已到终态，取消按钮消失 */
    }
  }
  await page.screenshot({ path: `${OUT}/14-generator-job.png`, fullPage: true });

  // 等终态再补一张
  await page
    .locator(".kv")
    .getByText(/已完成|已取消|执行失败/)
    .waitFor({ timeout: 30000 });
  await page.screenshot({ path: `${OUT}/14-generator-job-done.png`, fullPage: true });
  expect(true).toBe(true);
});
