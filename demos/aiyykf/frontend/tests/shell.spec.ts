// 计划 T14 shell.spec.ts：路由保护断言（业务账号不获得后台内容）。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("业务账号不获得后台内容", async ({ page }) => {
  await loginAs(page, page.request, "ops_east");
  await page.goto("/admin/agents");
  await expect(page.getByRole("heading", { name: "无权访问" })).toBeVisible();
  // 防泄漏断言（可证伪）：页面正文不含内部提示词标识，也不提供自由代码/提示词编辑框
  const body = await page.locator("main").innerText();
  expect(body).not.toContain("系统提示词");
  await expect(page.locator("main textarea")).toHaveCount(0);
});

test("未登录访问业务路由跳登录页", async ({ page }) => {
  await page.goto("/history");
  await expect(page).toHaveURL(/\/login/);
});

test("登录后可直达业务路由", async ({ page }) => {
  await loginAs(page, page.request, "ops_east");
  await page.goto("/preferences");
  await expect(page.getByRole("heading", { name: "个人偏好" })).toBeVisible();
});

test("后台导航按能力过滤，返回业务工作台", async ({ page }) => {
  await loginAs(page, page.request, "technical_reviewer");
  await page.goto("/admin/agents");
  await expect(
    page.getByRole("heading", { name: "Agent配置" })
  ).toBeVisible();
  const side = page.locator(".sidenav");
  // technical_reviewer：review_feedback + view_technical_meta → 四个入口可见
  for (const entry of ["Agent配置", "资料与口径", "反馈与纠错", "运行与权限"]) {
    await expect(side.getByRole("link", { name: entry })).toBeVisible();
  }
  // 无发布能力：数据与场景/评测与发布不出现（服务器侧仍逐接口实拦）
  for (const hidden of ["数据与场景", "评测与发布"]) {
    await expect(side.getByRole("link", { name: hidden })).toHaveCount(0);
  }
  await side.getByRole("button", { name: "返回业务工作台" }).click();
  await expect(page).toHaveURL(/\/analysis/);
});

test("发布能力账号可见全部六入口", async ({ page }) => {
  await loginAs(page, page.request, "permission_admin");
  await page.goto("/admin/agents");
  const side = page.locator(".sidenav");
  for (const entry of ["Agent配置", "数据与场景", "资料与口径", "反馈与纠错", "评测与发布", "运行与权限"]) {
    await expect(side.getByRole("link", { name: entry })).toBeVisible();
  }
});
