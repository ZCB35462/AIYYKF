// 推演开关 OFF：④业务推演区块整块不渲染（交付包规则7 前端侧）
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("关闭业务推演后④区块消失", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  const toggle = page.locator(".deduce-toggle input");
  await expect(toggle).toBeVisible();
  if (!(await toggle.isChecked())) {
    // 确保起点为开（前次残留 off 则先恢复）
    await toggle.click();
    await page.waitForTimeout(800);
  }
  // 归因问题（有异常）：④推演块按交付包应输出；纯值查询模型可依规则隐藏④
  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月期间净收款是多少？为什么下降，主要差在哪个渠道？");
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.locator(".six-h", { hasText: "结论摘要" }).first()).toBeVisible({
    timeout: 120000,
  });
  // 开：④在场
  await expect(page.locator(".six-h", { hasText: "业务推演" }).first()).toBeVisible();
  // 关：④整块消失
  await toggle.click();
  await page.waitForTimeout(800);
  await expect(page.locator(".six-h", { hasText: "业务推演" })).toHaveCount(0);
  await expect(page.locator(".six-deduce")).toHaveCount(0);
  // 其余五段不受影响
  await expect(page.locator(".six-h", { hasText: "结论摘要" }).first()).toBeVisible();
  // 恢复开启，不留偏好残留
  await toggle.click();
  await page.waitForTimeout(800);
  await expect(toggle).toBeChecked();
});
