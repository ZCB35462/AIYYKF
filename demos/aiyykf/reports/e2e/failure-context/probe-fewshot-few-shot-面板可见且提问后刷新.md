# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: probe-fewshot.spec.ts >> few-shot 面板可见且提问后刷新
- Location: tests\probe-fewshot.spec.ts:5:1

# Error details

```
Error: expect(locator).toBeVisible() failed

Locator: getByText(/示例库 · 自学习飞轮/)
Expected: visible
Timeout: 5000ms
Error: element(s) not found

Call log:
  - Expect "toBeVisible" getByText(/示例库 · 自学习飞轮/) with timeout 5000ms
  - waiting for getByText(/示例库 · 自学习飞轮/)

```

# Test source

```ts
  1  | // 验证：few-shot 面板渲染 + 提问后收割刷新
  2  | import { expect, test } from "@playwright/test";
  3  | import { loginAs } from "./helpers/auth";
  4  | 
  5  | test("few-shot 面板可见且提问后刷新", async ({ page }) => {
  6  |   test.setTimeout(240_000);
  7  |   await loginAs(page, page.request, "ops_east");
  8  |   await page.goto("/analysis");
  9  |   // 面板存在（例库可能为空或已有条目）
> 10 |   await expect(page.getByText(/示例库 · 自学习飞轮/)).toBeVisible();
     |                                               ^ Error: expect(locator).toBeVisible() failed
  11 |   // 展开面板
  12 |   await page.getByText(/示例库 · 自学习飞轮/).click();
  13 |   // 提问（真实模型，重试一次）
  14 |   for (let i = 0; i < 2; i++) {
  15 |     await page
  16 |       .getByRole("textbox", { name: "业务问题" })
  17 |       .fill("2月期间净收款是多少？");
  18 |     await page.getByRole("button", { name: "提问" }).click();
  19 |     await page.waitForTimeout(3000);
  20 |     if (await page.getByText("来自提问").first().isVisible()) break;
  21 |   }
  22 |   await expect(page.getByText("来自提问").first()).toBeVisible({ timeout: 60000 });
  23 |   await page.waitForTimeout(1500);
  24 |   // 例库应含该问句（收割）
  25 |   await expect(page.getByText(/示例库 · 自学习飞轮（[1-9]/)).toBeVisible({ timeout: 5000 });
  26 |   await expect(page.getByText("2月期间净收款是多少？").first()).toBeVisible();
  27 |   await page.screenshot({ path: "test-results/fewshot-panel.png", fullPage: false });
  28 |   console.log("FEWSHOT_PANEL_OK");
  29 | });
  30 | 
```