// 运行验证 E2E：stub 档真实跑题集（全跳过）→ 门禁诚实判未通过，不放行激活。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("运行验证（stub）显示真实逐例结果与未通过门禁", async ({ page }) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/releases");
  await expect(
    page.getByRole("heading", { name: "评测与发布" })
  ).toBeVisible();

  await page.getByLabel("题集").selectOption("dev");
  await page.getByLabel("档位").selectOption("stub");
  await page.getByRole("button", { name: "运行验证" }).click();

  // 运行完成：真实结果面板出现，逐例可见
  await expect(page.getByRole("heading", { name: /回归验证结果/ })).toBeVisible({
    timeout: 30000,
  });
  await expect(page.getByText(/跳过 4?0/).first()).toBeVisible();
  // 门禁诚实：stub 全跳过 → 未通过，不能激活
  await expect(page.getByText(/验证未通过/).first()).toBeVisible();
  await expect(page.getByText(/no_case_executed/).first()).toBeVisible();
  // 结果绑定 candidate_hash：填入激活按钮存在，但激活按钮仍禁用（门禁未过）
  await expect(page.getByRole("button", { name: "填入激活" })).toBeVisible();
  await expect(page.getByRole("button", { name: "激活候选" })).toBeDisabled();
});
