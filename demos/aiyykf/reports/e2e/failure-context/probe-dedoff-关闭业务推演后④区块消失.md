# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: probe-dedoff.spec.ts >> 关闭业务推演后④区块消失
- Location: tests\probe-dedoff.spec.ts:5:1

# Error details

```
Error: expect(locator).toBeVisible() failed

Locator: locator('.deduce-toggle input')
Expected: visible
Timeout: 5000ms
Error: element(s) not found

Call log:
  - Expect "toBeVisible" locator('.deduce-toggle input') with timeout 5000ms
  - waiting for locator('.deduce-toggle input')

```

# Test source

```ts
  1  | // 推演开关 OFF：④业务推演区块整块不渲染（交付包规则7 前端侧）
  2  | import { expect, test } from "@playwright/test";
  3  | import { loginAs } from "./helpers/auth";
  4  | 
  5  | test("关闭业务推演后④区块消失", async ({ page }) => {
  6  |   test.setTimeout(240_000);
  7  |   await loginAs(page, page.request, "ops_east");
  8  |   await page.goto("/analysis");
  9  |   const toggle = page.locator(".deduce-toggle input");
> 10 |   await expect(toggle).toBeVisible();
     |                        ^ Error: expect(locator).toBeVisible() failed
  11 |   if (!(await toggle.isChecked())) {
  12 |     // 确保起点为开（前次残留 off 则先恢复）
  13 |     await toggle.click();
  14 |     await page.waitForTimeout(800);
  15 |   }
  16 |   // 归因问题（有异常）：④推演块按交付包应输出；纯值查询模型可依规则隐藏④
  17 |   await page
  18 |     .getByRole("textbox", { name: "业务问题" })
  19 |     .fill("2月期间净收款是多少？为什么下降，主要差在哪个渠道？");
  20 |   await page.getByRole("button", { name: "提问" }).click();
  21 |   await expect(page.locator(".six-h", { hasText: "结论摘要" }).first()).toBeVisible({
  22 |     timeout: 120000,
  23 |   });
  24 |   // 开：④在场
  25 |   await expect(page.locator(".six-h", { hasText: "业务推演" }).first()).toBeVisible();
  26 |   // 关：④整块消失
  27 |   await toggle.click();
  28 |   await page.waitForTimeout(800);
  29 |   await expect(page.locator(".six-h", { hasText: "业务推演" })).toHaveCount(0);
  30 |   await expect(page.locator(".six-deduce")).toHaveCount(0);
  31 |   // 其余五段不受影响
  32 |   await expect(page.locator(".six-h", { hasText: "结论摘要" }).first()).toBeVisible();
  33 |   // 恢复开启，不留偏好残留
  34 |   await toggle.click();
  35 |   await page.waitForTimeout(800);
  36 |   await expect(toggle).toBeChecked();
  37 | });
  38 | 
```