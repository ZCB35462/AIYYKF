// 数据与场景 E2E（T03/T16）：真实生成 → 校验 → 激活 → 恢复演示集。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("生成候选并激活，随后恢复 retail-demo-v1", async ({ page }) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/datasets");

  const name = `web-gen-e2e-${Date.now().toString(36)}`;
  await page.getByLabel("数据集名称").fill(name);
  await page.getByRole("button", { name: "生成候选数据集" }).click();

  // 轮询 UI 至终态：成功徽章或失败原因（15s 上限，正常 <3s）
  await expect(
    page.locator(".kv").getByText(/已完成|执行失败/)
  ).toBeVisible({ timeout: 15000 });

  await expect(page.getByText("独立校验通过")).toBeVisible();

  // 激活门禁：未成功前禁用，成功后可用
  const activate = page.getByRole("button", { name: "激活候选" });
  await activate.click();
  await expect(page.getByText(/已激活/)).toBeVisible();

  // 收尾：恢复 retail-demo-v1 为当前数据集（该库结构合法可直接激活）
  const me = await (await page.request.get("/api/me")).json();
  const restore = await page.request.post("/api/admin/datasets/activate", {
    headers: { "X-CSRF-Token": me.csrf_token },
    data: { dataset_id: "retail-demo-v1" },
  });
  expect(restore.ok()).toBeTruthy();
});
