// 逐页截图：与 ui-concepts-v2 效果图做并排对比用。
// 有数据的页面先产生真实数据（查询/提问），让对比对着"满数据"状态而不是空态。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test.skip(!process.env.CAPTURE_PAGES, "截图工具：仅 CAPTURE_PAGES=1 时运行");

const OUT = "artifacts/ui-actual-20261024";

test("capture all pages", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");

  // 经营分析：先真实查询+提问，让结果区有数据
  await page.goto("/analysis");
  await page.getByRole("button", { name: "查询", exact: true }).click();
  await page.waitForTimeout(2500);
  const askBox = page.getByRole("textbox", { name: "业务问题" });
  await askBox.fill("2月期间净收款是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await page.waitForTimeout(25000);
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/01-analysis.png`, fullPage: true });

  // 制度办理：真实提问让原文依据有内容
  await page.goto("/knowledge");
  await page.getByRole("textbox", { name: "制度问题" }).fill("退回商品已到仓，为什么还不能上架？应该怎么办理？");
  await page.getByRole("button", { name: "提问" }).click();
  await page.waitForTimeout(9000);
  await page.screenshot({ path: `${OUT}/02-knowledge.png`, fullPage: true });

  await page.goto("/history");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/05-history.png`, fullPage: true });

  await page.goto("/my-feedback");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/06-my-feedback.png`, fullPage: true });

  await page.goto("/preferences");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/07-preferences.png`, fullPage: true });

  // 技术维护者看后台
  await page.getByRole("complementary").getByRole("button", { name: "退出登录" }).click();
  await page.waitForTimeout(1000);
  await page.locator("#login-user").fill("technical_reviewer");
  await page.locator("#login-pass").fill("demo-tech");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.waitForTimeout(1500);

  await page.goto("/admin/agents");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/08-agent-config.png`, fullPage: true });

  // 图13 状态：制度办理Agent · 数据与知识
  await page.goto("/admin/agents");
  await page.waitForTimeout(800);
  const kbAgent = page.locator(".pick-item", { hasText: "制度办理Agent" });
  if (await kbAgent.count()) await kbAgent.first().click();
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/13-agent-retrieval.png`, fullPage: true });

  await page.goto("/admin/datasets");
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/09-data-generator.png`, fullPage: true });

  await page.goto("/admin/assets");
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/10-documents-metrics.png`, fullPage: true });

  await page.goto("/admin/feedback");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/03-admin-feedback.png`, fullPage: true });

  await page.goto("/admin/releases");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/11-evaluation-release.png`, fullPage: true });

  await page.goto("/admin/runtime");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/12-runtime-permissions.png`, fullPage: true });

  // 登录页（登出后）
  await page.goto("/analysis");
  await page.waitForTimeout(600);
  await page.getByRole("complementary").getByRole("button", { name: "退出登录" }).click();
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/04-login.png`, fullPage: true });

  expect(true).toBe(true);
});
