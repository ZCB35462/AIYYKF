import { expect, test, type Page } from "@playwright/test";

test.use({
  baseURL: process.env.AIYYKF_E2E_BASE_URL || "http://127.0.0.1:5187",
});
test.setTimeout(60_000);

async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel("用户名").fill("demo");
  await page.getByLabel("密码").fill("demo");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.waitForURL(/\/analysis$/);
}

test("administrator configures a data connection and publishes a semantic model", async ({
  page,
}) => {
  await login(page);

  await page.goto("/admin/data");
  await page.getByRole("tab", { name: "数据连接", exact: true }).click();
  await expect(page.getByRole("heading", { name: /业务数据连接/ })).toBeVisible();
  await page.getByRole("button", { name: "测试只读连接", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("连接测试通过");
  await page.getByRole("button", { name: "同步数据结构", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("已同步");
  await page.getByLabel("数据更新至来源", { exact: true }).selectOption("dm_cash_daily");
  await page.getByLabel("业务时间字段", { exact: true }).selectOption("business_date");
  await page.getByRole("button", { name: "保存数据新鲜度", exact: true }).click();
  await expect(page.getByText("数据新鲜度已保存", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("row").filter({ hasText: "本地演示数据" }),
  ).toContainText("2026-02-27");

  await page.getByRole("tab", { name: "分析数据集", exact: true }).click();
  await expect(page.getByRole("tab", { name: "分析数据集", exact: true })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByText("dm_cash", { exact: true })).toBeVisible();
  await page.getByLabel("显示技术对象（普通表 / 维表）", { exact: true }).check();
  await expect(page.getByText("需先建模", { exact: true }).first()).toBeVisible();

  await page.getByRole("tab", { name: "2. 指标与维度", exact: true }).click();
  await page.getByLabel("M01显示名称", { exact: true }).fill("支付成功金额（演示）");
  await page
    .locator(".semantic-field-row")
    .filter({ hasText: "M01" })
    .getByRole("button", { name: "保存", exact: true })
    .click();
  await expect(page.getByRole("status")).toContainText("草稿");

  await page.getByRole("tab", { name: "3. 校验发布", exact: true }).click();
  await expect(page.getByText("校验通过，可发布", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "发布语义版本", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("已发布");
  await expect(page.getByText("已装载", { exact: true })).toBeVisible();

  await page.goto("/analysis");
  const input = page.getByRole("textbox", { name: "业务问题" });
  await input.fill("2026年2月各渠道净收款");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await expect(page.getByText("80,000.00 元", { exact: true })).toBeVisible();
});

test("create a metric and dimension, publish and query the real calculation", async ({ page }) => {
  await login(page);
  await page.goto('/admin/data');
  const catalog = await (await page.request.get('/api/admin/workspace/semantic-catalog')).json();
  const existing = new Set<string>((catalog.semantic_model.fields as Array<{ field_key: string }>).map(f => f.field_key));
  const dimensionKey = `sales_channel_${Date.now().toString().slice(-6)}`;
  const metricKey = Array.from({ length: 10 }, (_, i) => `M${90 + i}`).find(key => !existing.has(key));
  if (!metricKey) throw new Error('No free demo metric key');
  await page.getByRole('tab', { name: '2. 指标与维度', exact: true }).click();
  await page.getByRole('button', { name: '新增维度', exact: true }).click();
  let dialog = page.getByRole('dialog');
  await dialog.getByLabel('业务名称', { exact: true }).fill('销售途径');
  await dialog.getByLabel('维度标识', { exact: true }).fill(dimensionKey);
  await dialog.getByRole('combobox', { name: '来源字段', exact: true }).selectOption('channel');
  await dialog.getByRole('button', { name: '保存草稿', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await page.getByRole('button', { name: '新增指标', exact: true }).click();
  dialog = page.getByRole('dialog');
  await dialog.getByLabel('业务名称', { exact: true }).fill('自定义支付笔数');
  await dialog.getByLabel('指标编号', { exact: true }).fill(metricKey);
  await dialog.getByRole('combobox', { name: '计算方式', exact: true }).selectOption('count');
  await dialog.getByRole('combobox', { name: '来源字段', exact: true }).selectOption('event_id');
  await dialog.getByRole('combobox', { name: '展示单位', exact: true }).selectOption('count');
  await dialog.getByLabel('销售途径', { exact: true }).check();
  await dialog.getByLabel('业务说明', { exact: true }).fill('按成功支付事件统计笔数，排除测试单');
  await dialog.getByRole('button', { name: '保存草稿', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await page.getByRole('tab', { name: '3. 校验发布', exact: true }).click();
  await page.getByRole('button', { name: '发布语义版本', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('已发布');
  const me = await (await page.request.get('/api/me')).json();
  const result = await page.request.post('/api/analysis/query', { headers: { 'X-CSRF-Token': me.csrf_token },
    data: { metric_ids: [metricKey], period: { start: '2026-02-01', end: '2026-03-01' }, group_by: [dimensionKey] } });
  expect(result.ok()).toBe(true);
  const body = await result.json();
  expect(body.totals[metricKey]).toBe(96);
  await page.goto(`/analysis?thread=${body.thread_id}`);
  await expect(page.getByTestId('single-result-area').getByText('自定义支付笔数', { exact: true }).first()).toBeVisible();
  await expect(page.getByTestId('single-result-area').getByText('96 单', { exact: true }).first()).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/admin/data');
  await page.getByRole('tab', { name: '2. 指标与维度', exact: true }).click();
  await page.getByRole('button', { name: '新增指标', exact: true }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
