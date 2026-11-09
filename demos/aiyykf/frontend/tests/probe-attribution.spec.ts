// 归因管道 E2E：问归因问题 → 确定性归因卡（期间对比+渠道贡献+地区贡献）
// C05 追加：结果金额/期间展示核对 + 旧请求晚到不得覆盖新结果（run 竞争）。
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("归因问题出确定性分析卡", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月期间净收款是多少？为什么下降，主要是哪个渠道？");
  await page.getByRole("button", { name: "提问" }).click();
  // ask 完成 → 归因管道跑 6 个受控查询 → 归因卡
  await expect(page.getByText(/归因分析为确定性受控查询/)).toBeVisible({
    timeout: 120000,
  });
  // 三张叙事图齐全（期间对比可能出现在当前卡与历史卡两处 → first）
  await expect(page.getByRole("heading", { name: "期间对比" }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: /渠道贡献/ }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: /地区贡献/ }).first()).toBeVisible();
  // 渠道明细含变动列（②六段表直出，无需展开折叠区）
  await expect(page.getByRole("columnheader", { name: "渠道" }).first()).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "变动（元）" }).first()).toBeVisible();
  // 模型文字归因也在气泡中
  await expect(page.locator(".chat-bubble-assistant").first()).toBeVisible();
});

test("结果卡金额/期间来自结构化事实（C05 事实区）", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月的支付成功金额是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.locator(".chat-bubble-assistant").first()).toBeVisible({
    timeout: 120000,
  });
  // 期间展示真实查询区间（Asia/Shanghai 左闭右开）
  await expect(page.getByText(/期间\s*2026-02-01\s*~\s*2026-03-01/).first()).toBeVisible({
    timeout: 120000,
  });
  // 金额展示为元且格式完整：不出现 NaN/undefined，缺失值显示 — 而不是 0
  const body = await page.locator("body").innerText();
  expect(body).not.toMatch(/NaN|undefined/);
  expect(body).toMatch(/\d[\d,]*\.\d{2}\s*元/);
});

test("晚到的旧请求不得覆盖新结果（run 竞争）", async ({ page }) => {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");

  // 第一个 ask 响应被挂起（模拟旧响应晚到），第二个 ask 正常返回后再放行
  let first = true;
  let releaseFirst: (() => void) | null = null;
  await page.route("**/api/analysis/ask", async (route) => {
    if (first) {
      first = false;
      await new Promise<void>((resolve) => {
        releaseFirst = resolve;
      });
    }
    await route.continue();
  });

  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("2月的支付成功金额是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  // 等第一个请求真的挂起
  await expect.poll(() => releaseFirst !== null).toBe(true);

  // 第二个问题（新 run）先完成
  await page
    .getByRole("textbox", { name: "业务问题" })
    .fill("1月的支付成功金额是多少？");
  await page.getByRole("button", { name: "提问" }).click();
  await expect(page.getByText(/期间\s*2026-01-01\s*~\s*2026-02-01/).first()).toBeVisible({
    timeout: 120000,
  });

  // 放行旧响应：晚到的 2 月结果不得覆盖 1 月的新结果。
  // 条件等待：先挂被放行响应的监听再释放 —— 等「晚到响应真的送达并处理」，
  // 再以连续采样（6×250ms）验证 1 月结果持续在场，替代盲等 3s 后单点断言。
  const lateResp = page.waitForResponse(
    (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
    { timeout: 60_000 }
  );
  releaseFirst?.();
  await lateResp;
  await expect(page.getByText(/期间\s*2026-01-01\s*~\s*2026-02-01/).first()).toBeVisible();
  await expect
    .poll(
      async () => {
        for (let i = 0; i < 6; i++) {
          if (
            !(await page.getByText(/期间\s*2026-01-01\s*~\s*2026-02-01/).first().isVisible())
          ) {
            return false;
          }
          await page.waitForTimeout(250); // 采样间隔，非时序门
        }
        return true;
      },
      { timeout: 20_000, intervals: [500] }
    )
    .toBe(true);
});
