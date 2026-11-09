// M2 O01 对账探针：可比对账出差异；期间/口径不同只给不可比原因，不给净差。
// 需要运行中的前端+后端服务（playwright webServer 或手动起服）；
// 无服务环境本轮标 NOT RUN，spec 留待有服务时执行。
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

const REF_OK = JSON.stringify({
  source: "营销月报 2026-02（独立对照）",
  period: { start: "2026-02-01", end: "2026-03-01" },
  scope: "全渠道",
  version: "2.0.0",
  unit: "cent",
  batch: "2026-02-28T23:59:59",
  access_scopes: ["CN-ALL"],
  lines: [{ metric_id: "M03", version: "2.0.0", value: 0 }],
});

const REF_BAD_VERSION = JSON.stringify({
  ...JSON.parse(REF_OK),
  lines: [{ metric_id: "M03", version: "1.0.0", value: 0 }],
});

async function openReconcilePanel(page: import("@playwright/test").Page) {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月期间净收款是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.getByRole("heading", { name: "经营对账（独立权威对照）" })).toBeVisible({
    timeout: 120000,
  });
}

test("可比对账：差异来自已发布 DM 与独立对照，页面不泄物理表名", async ({ page }) => {
  await openReconcilePanel(page);
  await page.getByRole("textbox").last().fill(REF_OK);
  await page.getByRole("button", { name: "运行对账" }).click();
  // 可比 → 给净差（整数分）；差异行分开记负/零/缺失
  await expect(page.getByText(/净差 .* 分（主侧 − 参考对照/)).toBeVisible({ timeout: 30000 });
  await expect(page.getByText(/零差额|缺失（≠0，不补零）|未知差额/).first()).toBeVisible();
  // 事实/推断/建议标记
  await expect(page.getByText("[事实]").first()).toBeVisible();
  // 物理表名与技术 SQL 不得出现在业务页
  await expect(page.locator("body")).not.toContainText("ads_cash_metric");
  await expect(page.locator("body")).not.toContainText("dwd_cash_fact");
});

test("口径不同：拒绝给净差，只给不可比原因", async ({ page }) => {
  await openReconcilePanel(page);
  await page.getByRole("textbox").last().fill(REF_BAD_VERSION);
  await page.getByRole("button", { name: "运行对账" }).click();
  await expect(page.getByText("不可比").first()).toBeVisible({ timeout: 30000 });
  await expect(page.getByText(/口径版本不同/).first()).toBeVisible();
  // 不可比不给净差
  await expect(page.getByText(/不给净差/).first()).toBeVisible();
});
