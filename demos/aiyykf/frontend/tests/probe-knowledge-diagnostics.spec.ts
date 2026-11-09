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
  // 正则内含全角括号与半角斜杠；斜杠必须转义，否则会被解析为正则结束符（原写法收集期 SyntaxError）。
  // 分段诊断段落渲染在答案面板「检索片段」<details> 折叠区内（KnowledgePage.tsx:601-612），
  // 未展开时 DOM 存在但 hidden —— 先展开再断言可见（否则 toBeVisible 恒失败）。
  await page
    .getByText(/检索片段（\d+ 条，含 profile 标注）/)
    .first()
    .click({ timeout: 120_000 });
  await expect(page.getByText(/分段诊断（检索\/打包\/生成）/).first()).toBeVisible({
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
  // 路由语义变更：资料与口径页现挂 /admin/assets（main.tsx switch 的 assets 分支）；
  // 旧路径 /admin/documents-metrics 命中 default → 重定向 /admin/agents（Agent配置），故必须改走 /admin/assets。
  await page.goto("/admin/assets");
  // 分段诊断视图只在「索引与切块」tab 下渲染（DocumentsMetricsPage.tsx:657/690-691，
  // 默认 tab 是 documents），需先切 tab。
  await page.getByRole("button", { name: "索引与切块" }).click();
  await expect(page.getByRole("heading", { name: /检索 \/ 打包 \/ 生成 分段诊断/ })).toBeVisible({
    timeout: 60000,
  });
  await expect(page.getByText(/不做单一总分/).first()).toBeVisible();
  // 诚实状态断言：原写法只接受「未核验（不推断）」或「d/d」计数；当前 UI 在 diag=null（尚未运行诊断）
  // 时显示「尚未运行诊断 —— 运行后按段显示命中/丢失与原因。」（buildStageRows(null) 返回 []）。
  // 保留“必须显示诚实状态（不推断/未运行/真实计数）而非单一总分”的原意，扩为三种诚实文案。
  await expect(page.getByText(/尚未运行诊断|未核验（不推断）|\d+\/\d+/).first()).toBeVisible();
});
