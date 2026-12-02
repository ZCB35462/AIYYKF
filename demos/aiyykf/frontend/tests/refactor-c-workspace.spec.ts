import { test, expect } from "@playwright/test";
import path from "node:path";

test.use({ baseURL: process.env.AIYYKF_E2E_BASE_URL || "http://127.0.0.1:5187" });
test.setTimeout(60_000);

async function login(page, user = "demo", password = "demo") {
  await page.goto("/login");
  await page.getByLabel("用户名").fill(user);
  await page.getByLabel("密码").fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.waitForURL(/\/(analysis|knowledge)$/);
}
async function query(page) {
  await page.getByLabel("业务问题").fill("2026年2月各渠道净收款是多少？");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await expect(page.getByTestId("single-result-area")).toContainText("80,000.00 元");
}
const shots = (name: string) => path.resolve(process.env.AIYYKF_E2E_ARTIFACT_DIR || 'tests/artifacts', 'refactor-c', name);

test("desktop single result, server restore, evidence and feedback", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  await login(page);
  await expect(page).toHaveURL(/\/analysis/);
  await expect(page.locator(".sidenav").getByRole("link", { name: "企业助手" })).toHaveCount(0);
  await page.screenshot({ path: shots("desktop-empty.png"), fullPage: true });
  await query(page);
  await expect(page.locator('[data-testid="single-result-area"]')).toHaveCount(1);
  await expect(page.locator(".analysis-model-status")).toHaveText("测试模型");
  const url = page.url();
  await page.reload();
  await expect(page.getByTestId("single-result-area")).toContainText("80,000.00 元");
  expect(page.url()).toBe(url);
  await page.getByRole("button", { name: "口径与依据" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("dialog")).toContainText("v2.0.0");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await expect(page.getByRole("button", { name: "口径与依据" })).toBeFocused();
  await page.getByRole("button", { name: "指出问题" }).click();
  await page.getByLabel("问题描述").fill("验收：核对渠道口径");
  await page.getByRole("button", { name: "提交反馈" }).click();
  await expect(page.getByRole("status")).toContainText("问题已提交");
  await expect(page.locator("main")).not.toContainText("SELECT ");
  await page.screenshot({ path: shots("desktop-result.png"), fullPage: true });
  expect(errors).toEqual([]);
});

test("date filter, grouping, clear filters and changed result persist", async ({ page }) => {
  await login(page);
  await query(page);
  const queryBodies: Array<Record<string, any>> = [];
  page.on("request", request => {
    if (request.url().endsWith("/api/analysis/query") && request.method() === "POST") {
      queryBodies.push(request.postDataJSON());
    }
  });
  await page.getByLabel("开始日期").fill("2026-01-01");
  await page.getByLabel("结束日期").fill("2026-01-31");
  await page.getByRole("button", { name: "应用条件" }).click();
  await expect(page.getByTestId("single-result-area")).toContainText("100,000.00 元");
  expect(queryBodies.at(-1)?.period.end).toBe("2026-02-01");
  await page.reload();
  await expect(page.getByTestId("single-result-area")).toContainText("100,000.00 元");
  await expect(page.getByLabel("结束日期")).toHaveValue("2026-01-31");
});

test("canvas is painted and chart click executes real drilldown", async ({ page }) => {
  await login(page);
  await query(page);
  const canvas = page.locator(".analysis-chart canvas").first();
  await expect(canvas).toBeVisible();
  await canvas.evaluate(element => element.setAttribute("data-stability-probe", "retained"));
  await page.getByRole("button", { name: "指出问题" }).click();
  await expect(canvas).toHaveAttribute("data-stability-probe", "retained");
  const findBar = () => canvas.evaluate((element: HTMLCanvasElement) => {
    const ctx = element.getContext("2d")!;
    const pixels = ctx.getImageData(0, 0, element.width, element.height).data;
    const rect = element.getBoundingClientRect();
    let count = 0; let target: { x: number; y: number } | null = null;
    for (let y = 35; y < element.height - 25; y += 2) for (let x = 10; x < element.width - 10; x += 2) {
      const i = (y * element.width + x) * 4;
      if (pixels[i] < 30 && pixels[i+1] > 80 && pixels[i+1] < 160 && pixels[i+2] > 80 && pixels[i+2] < 160 && pixels[i+3] > 200) {
        count++; if (!target) target = { x: x * rect.width / element.width, y: y * rect.height / element.height + 3 };
      }
    }
    return { count, target };
  });
  await expect.poll(async () => (await findBar()).count).toBeGreaterThan(100);
  const point = await findBar();
  expect(point.target).not.toBeNull();
  const response = page.waitForResponse(r => r.url().endsWith("/api/analysis/query"));
  await canvas.click({ position: point.target! });
  expect((await response).request().postDataJSON().filters[0].field).toBe("channel");
  await expect(page.getByRole("button", { name: "清除筛选" })).toBeVisible();
  await page.getByRole("button", { name: "清除筛选" }).click();
  await expect(page.getByTestId("single-result-area")).toContainText("80,000.00 元");
});

test("mobile has no document overflow and restores server conversation", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  await query(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect((await page.locator(".analysis-main").boundingBox())!.width).toBeGreaterThan(320);
  await page.getByRole("button", { name: "切换会话列表" }).click();
  await expect(page.getByRole("button", { name: "新建分析" })).toBeVisible();
  await page.getByRole("button", { name: "新建分析" }).click();
  await expect(page.getByTestId("single-result-area")).toHaveCount(0);
  await page.getByRole("button", { name: "切换会话列表" }).click();
  await page.locator(".analysis-thread-list button").first().click();
  await expect(page.getByTestId("single-result-area")).toContainText("80,000.00 元");
  await page.screenshot({ path: shots("mobile-result.png"), fullPage: true });
});

test("new conversation ignores delayed old responses", async ({ page }) => {
  await login(page);
  let unblock: (() => void) | undefined;
  let intercepted: (() => void) | undefined;
  const arrived = new Promise<void>(resolve => { intercepted = resolve; });
  const gate = new Promise<void>(resolve => { unblock = resolve; });
  await page.route("**/api/analysis/ask", async route => { intercepted?.(); await gate; await route.fulfill({ json: { state: "completed", answer: "STALE ANSWER", history_saved: false } }); });
  await page.getByLabel("业务问题").fill("旧请求");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await arrived;
  await page.getByRole("button", { name: "新建分析" }).click();
  unblock?.();
  await expect(page.locator("main")).not.toContainText("STALE ANSWER");
  await expect(page.getByTestId("single-result-area")).toHaveCount(0);
});

test("failed request preserves prior result and gives explicit notice", async ({ page }) => {
  await login(page);
  await query(page);
  await page.route("**/api/analysis/ask", route => route.fulfill({ status: 503, json: { error: { code: "TEMPORARY", message: "服务暂不可用" } } }));
  await page.getByLabel("业务问题").fill("再查一次");
  await page.getByRole("button", { name: "提问", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("本轮未更新");
  await expect(page.getByTestId("single-result-area")).toContainText("80,000.00 元");
});

test("favorite reruns a definition and authorized export downloads a real CSV", async ({ page }) => {
  await login(page);
  await query(page);
  await page.getByRole("button", { name: "收藏查询", exact: true }).click();
  await expect(page.getByRole("heading", { name: "收藏问题" })).toBeVisible();
  const rerun = page.waitForResponse(r => r.url().endsWith("/api/analysis/query"));
  await page.locator(".analysis-favorites > div > button:first-child").first().click();
  expect((await rerun).request().postDataJSON().metric_ids).toEqual(["M03"]);
  await expect(page.getByTestId("single-result-area")).toContainText("80,000.00 元");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 CSV" }).click();
  expect((await download).suggestedFilename()).toBe("analysis.csv");
});

test("revoked history cannot bring previous result back", async ({ page }) => {
  await login(page);
  await query(page);
  await page.getByRole("button", { name: "新建分析" }).click();
  await page.route("**/api/threads/*/messages", route => route.fulfill({ status: 409, json: { error: { code: "HISTORY_REAUTH_REQUIRED", message: "历史数据权限已变化" } } }));
  await page.locator(".analysis-thread-list button").first().click();
  await expect(page.getByRole("alert")).toContainText("历史数据权限已变化");
  await expect(page.getByTestId("single-result-area")).toHaveCount(0);
});

test("old assistant route redirects and non-analysis roles land in knowledge", async ({ page }) => {
  await login(page);
  await page.goto("/assistant");
  await expect(page).toHaveURL(/\/analysis$/);
  await page.getByRole("button", { name: "退出登录", exact: true }).click();
  await login(page, "content_editor", "demo-content");
  await expect(page).toHaveURL(/\/knowledge$/);
});
