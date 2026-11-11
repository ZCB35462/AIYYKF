import { expect, test } from "@playwright/test";

/**
 * M1（task-93）验收：
 * 1) 默认落地页 = /assistant（/、*、登录成功三处一致）；
 * 2) 企业助手进度指示：state-loading 脉冲点 + 分段文案 + 已用时，响应后消失，按钮 disabled；
 * 3) 限制去重：块内已有条目顶层不再重复渲染。
 */

const SHARED = "期间按 Asia/Shanghai 左闭右开 [2026-02-01, 2026-03-01)";
const ANSWER = {
  status: "completed",
  answer_run_id: "ans-m1-e2e",
  blocks: {
    data: {
      status: "completed",
      run_id: "entq-m1",
      answer_run_id: "ans-m1-e2e",
      facts: {
        totals: { received_amount: 350000 },
        unit: { received_amount: "cent" },
        period: { start: "2026-02-01", end: "2026-03-01", tz: "Asia/Shanghai" },
        rows: [{ label: "合计", value: 350000 }],
        labels: { received_amount: "回款金额" },
      },
      limitations: [SHARED],
    },
    knowledge: {
      status: "denied",
      run_id: "kn-m1",
      answer_run_id: "ans-m1-e2e",
      answer: "",
      citations: [],
      limitations: ["知识侧无权限（独立判定，不影响数据侧）"],
    },
  },
  // 顶层聚合重复并入块内条目 —— 前端必须去重（M1-4）
  limitations: [SHARED, "顶层独有：来源表非权威对账"],
};

test("M1 默认落地企业助手 + 进度指示 + 限制去重", async ({ page }) => {
  test.setTimeout(120_000);

  // 1) 未登录从 / 落到 /login，快捷登录后必须落到默认落地页 /assistant
  await page.goto("/");
  await page
    .locator(".panel", { hasText: "演示账号说明" })
    .getByRole("button", { name: "进入演示" })
    .click();
  await page.waitForURL("**/assistant", { timeout: 20000 });
  await expect(page.getByRole("heading", { name: "企业助手" })).toBeVisible();
  await page.screenshot({ path: "tests/artifacts/m1-landing-assistant.png", fullPage: true });

  // 2) 延迟应答以截获进度面板（DOM 证据）
  await page.route("**/api/assistant/ask", async (route) => {
    await new Promise((res) => setTimeout(res, 6500));
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(ANSWER),
    });
  });
  await page
    .getByLabel("企业助手问题")
    .fill("2026-02-01 到 2026-03-01 的回款金额是多少？");
  await page.getByRole("button", { name: "提问" }).click();

  const progress = page.getByTestId("assistant-progress");
  await expect(progress).toBeVisible();
  await expect(page.getByTestId("assistant-progress-text")).toHaveText("正在解析问题…");
  await expect(page.getByTestId("assistant-progress-elapsed")).toContainText("已用时");
  await page.screenshot({ path: "tests/artifacts/m1-assistant-progress.png", fullPage: true });

  // 3-10s 段：文案升级 + 按钮保持 disabled
  await expect(page.getByTestId("assistant-progress-text")).toHaveText(
    "正在查询受控数据 / 检索制度…",
    { timeout: 6000 },
  );
  await expect(page.getByRole("button", { name: "分析中…" })).toBeDisabled();

  // 3) 响应到达：进度消失；限制去重（共享条目仅块内一次 + 顶层独有条目可见）
  await expect(progress).toBeHidden({ timeout: 20000 });
  await expect(page.getByText("顶层独有：来源表非权威对账")).toBeVisible();
  await expect(page.getByText(SHARED)).toHaveCount(1);
});
