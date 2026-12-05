import { expect, test, type Page } from "@playwright/test";

// Requires a backend started with AIYYKF_TEST_POSTGRES_DSN and the
// analytics fixture from backend/tests/fixtures/postgres_e2e.sql.
test.skip(
  !process.env.AIYYKF_TEST_POSTGRES_DSN,
  "AIYYKF_TEST_POSTGRES_DSN is not configured",
);

test.use({
  baseURL: process.env.AIYYKF_E2E_BASE_URL || "http://127.0.0.1:5173",
});
test.setTimeout(120_000);

async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel("用户名").fill("demo");
  await page.getByLabel("密码").fill("demo");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.waitForURL(/\/analysis$/);
}

test("connect PostgreSQL, publish, query, then switch back to the local dataset", async ({
  page,
}) => {
  await login(page);

  await page.goto("/admin/data");
  await page.getByRole("tab", { name: "数据连接", exact: true }).click();
  await expect(page.getByRole("heading", { name: /业务数据连接/ })).toBeVisible();
  let row = page.getByRole("row", { name: /PG 验收/ });
  if ((await row.count()) === 0) {
    await page.getByRole("button", { name: "新增数据库连接", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("连接名称", { exact: true }).fill("PG 验收");
    await dialog.getByLabel("数据库名称", { exact: true }).fill("retail");
    await dialog.getByLabel("Schema / 数据库", { exact: true }).fill("analytics");
    await dialog
      .getByLabel("服务端密钥引用", { exact: true })
      .fill("AIYYKF_TEST_POSTGRES_DSN");
    await dialog.getByRole("button", { name: "保存连接", exact: true }).click();
    await expect(dialog).not.toBeVisible();
    row = page.getByRole("row", { name: /PG 验收/ });
  }

  await row.getByRole("button", { name: "测试", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("连接测试通过");
  await row.getByRole("button", { name: "发现结构", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("数据结构已同步");

  await page.goto("/admin/data");
  await page.getByRole("tab", { name: "分析数据集", exact: true }).click();
  await page.getByRole("tab", { name: "1. 数据范围", exact: true }).click();
  await page
    .getByRole("combobox", { name: "模型数据连接", exact: true })
    .selectOption({ label: "PG 验收 · postgres" });
  await expect(page.getByRole("status")).toContainText("数据连接已切换");
  await page.getByRole("button", { name: "检查来源结构", exact: true }).click();
  await expect(page.getByText(/来源结构一致/).first()).toBeVisible();

  await page.goto("/admin/data");
  await page.getByRole("tab", { name: "数据连接", exact: true }).click();
  await page
    .getByRole("combobox", { name: "数据更新至来源", exact: true })
    .selectOption("dm_cash");
  await page
    .getByRole("combobox", { name: "业务时间字段", exact: true })
    .selectOption("occurred_at");
  await page.getByRole("button", { name: "保存数据新鲜度", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("数据新鲜度已保存");

  await page.goto("/admin/data");
  await page.getByRole("tab", { name: "分析数据集", exact: true }).click();
  await page.getByRole("tab", { name: "3. 校验发布", exact: true }).click();
  await expect(page.getByText("校验通过，可发布", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "发布语义版本", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("已发布");

  await page.goto("/analysis");
  await expect(page.getByText(/覆盖 2026-02-01 至 2026-02-04/)).toBeVisible();
  await expect(page.getByText(/更新至 2026-02-04T12:00:00/)).toBeVisible();
  const me = await (await page.request.get("/api/me")).json();
  const query = await page.request.post("/api/analysis/query", {
    headers: { "X-CSRF-Token": me.csrf_token },
    data: {
      metric_ids: ["M01", "M02", "M03"],
      period: { start: "2026-02-01", end: "2026-03-01" },
    },
  });
  expect(query.ok()).toBeTruthy();
  const body = await query.json();
  expect(
    Object.fromEntries(
      body.kpis.map((item: { metric_id: string; value_cents: number }) => [
        item.metric_id,
        item.value_cents,
      ]),
    ),
  ).toEqual({ M01: 15000, M02: 2000, M03: 13000 });

  // Leave the shared fixture usable for the other browser specs.
  await page.goto("/admin/data");
  await page.getByRole("tab", { name: "1. 数据范围", exact: true }).click();
  await page
    .getByRole("combobox", { name: "模型数据连接", exact: true })
    .selectOption({ label: "本地演示数据 · sqlite" });
  await page.getByRole("tab", { name: "3. 校验发布", exact: true }).click();
  await page.getByRole("button", { name: "发布语义版本", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("已发布");
});
