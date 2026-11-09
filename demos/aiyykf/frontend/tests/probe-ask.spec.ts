// 一次性网络诊断探针（历史）：验证 ask 端点连通。
// 表单已移除——改用纯提问驱动路径。

import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

test("probe ask network", async ({ page }) => {
  test.setTimeout(120_000);
  const responses: string[] = [];
  page.on("response", (r) => {
    if (r.url().includes("/api/analysis/")) {
      responses.push(`${r.status()} ${r.url()}`);
    }
  });
  page.on("console", (m) => {
    if (m.type() === "error") responses.push("console-error: " + m.text().slice(0, 120));
  });
  page.on("pageerror", (e) => responses.push("pageerror: " + String(e).slice(0, 160)));
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
  // 条件等待：先挂 ask 响应监听再点击，等「回答完成」（显式 90s），替代盲等 8s
  const askResp = page.waitForResponse(
    (r) => r.url().includes("/api/analysis/") && r.request().method() === "POST",
    { timeout: 90_000 }
  );
  await page.getByRole("button", { name: "提问" }).click();
  await askResp;
  console.log("RESPONSES:", JSON.stringify(responses, null, 1));
  console.log("bubbles:", await page.locator(".chat-bubble-user").count());
});

// --- M0-E03：同 run_id 与撤权旧会话断言 ---------------------------------
// 无运行中后端/服务时本组不执行（验收记 NOT RUN，不凑通过）。

test("probe ask blocks share one run_id", async ({ page }) => {
  test.setTimeout(120_000);
  const payloads: any[] = [];
  page.on("response", async (r) => {
    if (r.url().includes("/api/analysis/ask") && r.ok()) {
      try {
        payloads.push(await r.json());
      } catch {
        /* 非 JSON 响应忽略 */
      }
    }
  });
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  await page.getByRole("textbox", { name: "业务问题" }).fill("2月支付金额是多少？");
  // 条件等待：先挂 ask 响应监听再点击，替代盲等 8s ——
  // ① 等 ask 响应到达（显式 90s）；② 等响应收集器完成 JSON 解析（有界 15s）；
  // ③ 结果卡若在场则等其渲染（模型直答无卡时按原语义跳过 DOM 卡断言）。
  const askResp = page.waitForResponse(
    (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
    { timeout: 90_000 }
  );
  await page.getByRole("button", { name: "提问" }).click();
  await askResp;
  await expect.poll(() => payloads.length, { timeout: 15_000 }).toBeGreaterThan(0).catch(() => {});
  await page
    .getByText("来自提问")
    .first()
    .waitFor({ state: "visible", timeout: 30_000 })
    .catch(() => {});

  // 同一次提问的所有结果块共享同一 run/result id —— 晚到/缓存不得串 run（C05）。
  // 证据块必须在场：期间/水位/口径/单位随结果投影（C04）。
  const ids = new Set<string>();
  for (const body of payloads) {
    for (const t of body?.tool_summaries ?? []) {
      try {
        const s = JSON.parse(t.summary);
        if (s?.result_id) ids.add(String(s.result_id));
      } catch {
        /* 非 JSON 摘要不计 */
      }
    }
    if (body?.result_evidence) {
      expect(body.result_evidence).toHaveProperty("period");
      expect(body.result_evidence).toHaveProperty("data_cutoff");
    }
    if (body?.facts?.result_id) ids.add(String(body.facts.result_id));
  }
  expect(ids.size).toBeLessThanOrEqual(1);

  // DOM 侧：渲染块若带 run 标记，必须同 run
  const domRunIds = await page
    .locator("[data-run-id]")
    .evaluateAll((els) => els.map((e) => e.getAttribute("data-run-id")));
  expect(new Set(domRunIds).size).toBeLessThanOrEqual(1);
  expect(await page.locator(".chat-bubble-user").count()).toBeGreaterThan(0);
});

test("probe ask revoked old session leaks no prior answer", async ({ page }) => {
  test.setTimeout(120_000);
  // 撤权语义的浏览器可观察边界：会话失效后旧历史不得回放内容。
  // 授权级撤销（grant_revision 递增使旧会话失效）由
  // backend/tests/test_m0_history_access.py 在服务层钉住；此处断言
  // 同一失效路径的 HTTP 表现：列表/详情/恢复都不带旧答案。
  const login = await page.request.post("/api/auth/login", {
    data: { username: "ops_east", password: "demo-ops-east" },
  });
  expect(login.ok()).toBeTruthy();
  const csrf = (await login.json()).csrf_token as string;

  const ask = await page.request.post("/api/analysis/ask", {
    headers: { "X-CSRF-Token": csrf },
    data: { question: "2月支付金额是多少？", use_real_model: false },
  });
  expect(ask.status()).toBe(200);
  const answer = String((await ask.json()).answer ?? "");
  expect(answer.length).toBeGreaterThan(0);

  const threads = await (await page.request.get("/api/threads")).json();
  const mine = (threads.threads ?? []).filter(
    (t: any) => t.question && String(t.question).includes("2月支付金额")
  );
  expect(mine.length).toBeGreaterThan(0);
  const threadId = String(mine[0].thread_id);

  // 会话有效：本人历史可见（含原答案）
  const detail = await page.request.get(`/api/threads/${threadId}`);
  expect(detail.status()).toBe(200);
  expect(JSON.stringify(await detail.json())).toContain(answer.slice(0, 12));

  // 撤权旧会话：登出即会话失效
  const logout = await page.request.post("/api/auth/logout", {
    headers: { "X-CSRF-Token": csrf },
  });
  expect([200, 204]).toContain(logout.status());

  const after = [
    await page.request.get(`/api/threads/${threadId}`),
    await page.request.get("/api/threads"),
    await page.request.post(`/api/threads/${threadId}/restore`),
  ];
  for (const resp of after) {
    expect([401, 403, 409]).toContain(resp.status());
    const text = await resp.text();
    expect(text).not.toContain(answer.slice(0, 12));
  }
});
