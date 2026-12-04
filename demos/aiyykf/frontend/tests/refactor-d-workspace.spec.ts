import { test, expect, type Page } from "@playwright/test";
import path from "node:path";

test.use({ baseURL: process.env.AIYYKF_E2E_BASE_URL || "http://127.0.0.1:5187" });
test.setTimeout(60_000);
const shot = (name: string) => path.resolve(process.env.AIYYKF_E2E_ARTIFACT_DIR || 'tests/artifacts', 'refactor-d', name);
async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel("用户名").fill("demo");
  await page.getByLabel("密码").fill("demo");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.waitForURL(/\/analysis$/);
  await page.goto("/knowledge");
  await expect(page.getByRole("heading", { name: "制度问答", exact: true })).toBeVisible();
}
async function ask(page: Page) {
  await page.getByLabel("制度问题").fill("请病假连续两天需要什么材料？");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await expect(page.getByTestId("knowledge-answer")).toContainText("医疗机构");
}

test("one question gives cited answer, checklist and server-backed restore", async ({ page, context }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await login(page);
  await expect(page.getByRole("button", { name: "生成办理方案" })).toHaveCount(0);
  await page.screenshot({ path: shot("desktop-empty.png"), fullPage: true });
  await ask(page);
  await expect(page.getByRole("heading", { name: "所需材料", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "复制清单" })).toBeVisible();
  await page.getByRole("button", { name: "复制清单" }).click();
  await expect(page.locator(".analysis-notice")).toContainText("清单已复制");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("医疗机构");
  const url = page.url();
  await page.reload();
  await expect(page.getByTestId("knowledge-answer")).toContainText("医疗机构");
  expect(page.url()).toBe(url);
  await page.screenshot({ path: shot("desktop-answer.png"), fullPage: true });
  expect(errors).toEqual([]);
});

test("citation opens real complete document and locates the original section", async ({ page }) => {
  await login(page);
  await ask(page);
  const button = page.locator(".knowledge-citations > button").first();
  await button.click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  await expect(drawer.locator(".knowledge-source-section.is-cited")).toHaveCount(1);
  await expect(drawer).toContainText("第六章");
  await expect(drawer.locator(".knowledge-source-section.is-cited")).toBeFocused();
  await page.screenshot({ path: shot("desktop-source.png"), fullPage: true });
  await page.keyboard.press("Escape");
  await expect(drawer).not.toBeVisible();
  await expect(button).toBeFocused();
});

test("authorized library search/category and date are available without management", async ({ page }) => {
  await login(page);
  await page.getByRole("tab", { name: "制度目录" }).click();
  await page.getByLabel("搜索制度").fill("请休假");
  await expect(page.locator(".knowledge-library nav button")).toHaveCount(1);
  await page.getByLabel("制度分类").selectOption("leave");
  await page.locator(".knowledge-library nav button").first().click();
  await expect(page.getByRole("dialog")).toContainText("第六章");
  await page.getByRole("button", { name: "关闭原文" }).click();
  await page.getByLabel("事项日期").fill("2026-02-10");
  const response = page.waitForResponse(r => r.url().endsWith("/api/knowledge/ask"));
  await ask(page);
  expect((await response).request().postDataJSON().as_of).toBe("2026-02-10");
  await expect(page.getByTestId("knowledge-answer")).toContainText("2026-02-10");
});

test("mobile consult, source drawer, history and no layout overflow", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  await ask(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect((await page.locator(".analysis-main").boundingBox())!.width).toBeGreaterThan(320);
  await page.screenshot({ path: shot("mobile-answer.png"), fullPage: true });
  await page.locator(".knowledge-citations > button").first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect((await page.getByRole("dialog").boundingBox())!.width).toBeLessThanOrEqual(390);
  await page.screenshot({ path: shot("mobile-source.png"), fullPage: true });
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "切换咨询列表" }).click();
  await page.getByRole("button", { name: "新建咨询" }).click();
  await expect(page.getByTestId("knowledge-answer")).toHaveCount(0);
  await page.getByRole("button", { name: "切换咨询列表" }).click();
  await page.locator(".analysis-thread-list button").first().click();
  await expect(page.getByTestId("knowledge-answer")).toContainText("医疗机构");
});

test("failed latest request keeps earlier answer, but changed source never shows stale text", async ({ page }) => {
  await login(page);
  await ask(page);
  await page.route("**/api/knowledge/ask", route => route.fulfill({ status: 503, json: { error: { code: "UNAVAILABLE", message: "服务暂不可用" } } }));
  await page.getByLabel("制度问题").fill("还有呢？");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("本轮未更新");
  await expect(page.getByTestId("knowledge-answer")).toContainText("医疗机构");
  await page.route("**/api/knowledge/library/*", route => route.fulfill({ status: 409, json: { error: { code: "DOCUMENT_CHANGED", message: "引用原文已变化" } } }));
  await page.locator(".knowledge-citations > button").first().click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText("原文已变化");
  await expect(page.getByRole("dialog").locator(".knowledge-source-section")).toHaveCount(0);
});

test("new consultation ignores delayed old answer and persistent feedback works", async ({ page }) => {
  await login(page);
  await ask(page);
  await page.getByRole("button", { name: "指出问题" }).click();
  await page.getByLabel("问题描述").fill("验收：核对制度适用版本");
  await page.getByRole("button", { name: "提交反馈" }).click();
  await expect(page.locator(".analysis-notice")).toContainText("问题已提交");
  let unblock: (() => void) | undefined;
  const gate = new Promise<void>(resolve => { unblock = resolve; });
  let entered: (() => void) | undefined;
  const arrived = new Promise<void>(resolve => { entered = resolve; });
  await page.route("**/api/knowledge/ask", async route => { entered?.(); await gate; await route.fulfill({ json: { answer: "STALE KNOWLEDGE", mode: "answered", citations: [] } }); });
  await page.getByLabel("制度问题").fill("旧请求");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await arrived;
  await page.getByRole("button", { name: "新建咨询" }).click();
  unblock?.();
  await expect(page.getByTestId("knowledge-answer")).toHaveCount(0);
  await expect(page.locator("main")).not.toContainText("STALE KNOWLEDGE");
});
