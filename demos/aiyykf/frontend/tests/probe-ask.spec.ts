// 一次性网络诊断探针（历史）：验证 ask 端点连通。
// 表单已移除——改用纯提问驱动路径。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("probe ask network", async ({ page }) => {
  test.setTimeout(120_000);
  const responses: string[] = [];
  page.on("response", (r) => {
    if (r.url().includes("/api/analysis/")) {
      responses.push(`${r.status()} ${r.url()}`);
    }
  });
  page.on("console", (m) => {
    if (m.type() === "error") responses.push("console-error: " + m.text().slice(0, 120));
  });
  page.on("pageerror", (e) => responses.push("pageerror: " + String(e).slice(0, 160)));
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await page.waitForTimeout(8000);
  console.log("RESPONSES:", JSON.stringify(responses, null, 1));
  console.log("bubbles:", await page.locator(".chat-bubble-user").count());
});
