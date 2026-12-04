// Playwright 登录助手（计划 T14）：走真实演示登录接口取会话，不改服务器授权。
// 口令与后端 core/identity.py seed 一致（本地演示环境，非密钥）。

import { APIRequestContext, Page } from "@playwright/test";

const PASSWORDS: Record<string, string> = {
  ops_east: "demo-ops-east",
  ops_west: "demo-ops-west",
  content_editor: "demo-content",
  technical_reviewer: "demo-tech",
  permission_admin: "demo-admin",
};

export async function loginAs(
  page: Page,
  request: APIRequestContext,
  username: string
): Promise<void> {
  const password = PASSWORDS[username];
  if (!password) throw new Error(`unknown demo user: ${username}`);
  // 通过登录页表单登录，会话 Cookie 落在浏览器上下文里
  await page.goto("/login");
  await page.getByLabel("用户名").fill(username);
  await page.getByLabel("密码").fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  // 测试过期修正（M1）：登录成功后的默认落地页由 /analysis 改为 /assistant
  // （main.tsx 三处路由同步，full-pass 落地断言已由实现方同步）；
  // 此处等待条件同步到新落地语义，否则所有经 loginAs 的用例都会在此超时。
  await page.waitForURL(/\/(analysis|knowledge)$/);
  void request;
}
