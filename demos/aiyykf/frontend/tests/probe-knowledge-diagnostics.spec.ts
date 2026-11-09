// M2 O03 知识诊断探针：问答页显示 检索/打包/生成 分段诊断（不做单一总分）。
// 需要运行中的前端+后端服务；无服务环境本轮标 NOT RUN，spec 留待有服务时执行。
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("知识问答显示分段诊断（检索/打包/生成，不用单一总分）", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/knowledge");
  await page.getByRole("textbox", { name: "问题" }).first().fill("年假怎么休？");
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.getByText(/分段诊断（检索/打包/生成）/).first()).toBeVisible({
    timeout: 120000,
  });
  // 三段独立计数：检索/引用/未引用材料
  await expect(page.getByText(/检索 \d+ 条 \/ 引用 \d+ 条 \/ 未引用材料 \d+ 条/).first()).toBeVisible();
  // 不做单一总分
  await expect(page.getByText(/不做单一总分/).first()).toBeVisible();
});

test("后台资料页提供分段诊断视图且不显示单一总分", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/documents-metrics");
  await expect(page.getByRole("heading", { name: /检索 \/ 打包 \/ 生成 分段诊断/ })).toBeVisible({
    timeout: 60000,
  });
  await expect(page.getByText(/不做单一总分/).first()).toBeVisible();
  await expect(page.getByText(/未核验（不推断）|\d+\/\d+/).first()).toBeVisible();
});
