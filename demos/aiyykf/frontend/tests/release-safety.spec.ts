import { expect, test, type Page } from "@playwright/test";

test.setTimeout(60_000);

async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel("用户名").fill("demo");
  await page.getByLabel("密码").fill("demo");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.waitForURL(/\/analysis$/);
}

test("shows release impact and rolls back the previous semantic release", async ({ page }) => {
  await login(page);
  await page.goto("/admin/data");

  const impact = await (await page.request.get(
    "/api/admin/workspace/semantic-catalog/release-impact",
  )).json();
  if (!impact.active_release_id) {
    await page.getByRole("tab", { name: "3. 校验发布", exact: true }).click();
    await page.getByRole("button", { name: "发布语义版本", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("已发布");
  }

  async function changeAndPublish(field: string, name: string) {
    await page.getByRole("tab", { name: "2. 指标与维度", exact: true }).click();
    await page.getByLabel(`${field}显示名称`, { exact: true }).fill(name);
    await page.locator(".semantic-field-row").filter({ hasText: field })
      .getByRole("button", { name: "保存", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("草稿");
    await page.getByRole("tab", { name: "3. 校验发布", exact: true }).click();
    await expect(page.getByRole("heading", { name: "本次发布影响", exact: true })).toBeVisible();
    await expect(page.getByText(new RegExp(`指标定义变化：.*${field}`)).first()).toBeVisible();
    await page.getByRole("button", { name: "发布语义版本", exact: true }).click();
    await expect(page.getByRole("status")).toContainText("已发布");
  }

  const stamp = Date.now().toString().slice(-6);
  await changeAndPublish("M01", `支付成功金额（${stamp}）`);
  await changeAndPublish("M02", `成功退款金额（${stamp}）`);

  await page.getByRole("button", { name: "回滚到上一发布", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("已回滚到上一发布");
  await expect(page.getByRole("button", { name: "回滚到上一发布", exact: true })).toBeDisabled();
});

test("previews, disables and safely deletes an unused connection", async ({ page }) => {
  await login(page);
  await page.goto("/admin/data");
  await page.getByRole("tab", { name: "数据连接", exact: true }).click();
  await page.getByRole("button", { name: "新增数据库连接", exact: true }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByLabel("连接名称", { exact: true }).fill("连接生命周期验收");
  await dialog.getByLabel("数据库名称", { exact: true }).fill("unused");
  await dialog.getByLabel("Schema / 数据库", { exact: true }).fill("analytics");
  await dialog.getByLabel("服务端密钥引用", { exact: true }).fill("AIYYKF_MISSING_TEST_DSN");
  await dialog.getByRole("button", { name: "保存连接", exact: true }).click();
  await expect(dialog).not.toBeVisible();

  const row = page.getByRole("row", { name: /连接生命周期验收/ });
  await row.getByRole("button", { name: "影响", exact: true }).click();
  dialog = page.getByRole("dialog");
  await expect(dialog.getByText("未被模型或发布引用，可以安全停用或删除")).toBeVisible();
  await dialog.getByRole("button", { name: "停用连接", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("数据连接已停用");

  await row.getByRole("button", { name: "影响", exact: true }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "启用连接", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("数据连接已启用");

  page.once("dialog", (browserDialog) => void browserDialog.accept());
  await row.getByRole("button", { name: "影响", exact: true }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "删除连接", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("数据连接已删除");
});
