// M2 O01 对账探针：可比对账出差异；期间/口径不同只给不可比原因，不给净差。
// 需要运行中的前端+后端服务（playwright webServer 或手动起服）；
// 无服务环境本轮标 NOT RUN，spec 留待有服务时执行。
import { expect, test } from "@playwright/test";
import { loginAs } from "./helpers/auth";

// 裁决（task-39 #2）：REFERENCE_UNAUTHORIZED 的授权判据是参考对照 access_scopes
// 与请求方 data_scopes 相交（reconciliation.py：scopes & allowed，ops_east=CN-EAST）。
// 正例 fixture 必须落在 ops_east 可读范围内（CN-EAST）；越权样本由独立负例断言 403。
const REF_META = {
  source: "营销月报 2026-02（独立对照）",
  scope: "全渠道",
  version: "2.0.0",
  unit: "cent",
  batch: "2026-02-28T23:59:59",
  access_scopes: ["CN-EAST"],
};

// 越权参考对照（ops_east 无 CN-ALL）→ 必须 403 诚实拒绝
const REF_OUT_OF_SCOPE = JSON.stringify({
  ...REF_META,
  source: "营销月报 2026-02（越权对照）",
  period: { start: "2026-02-01", end: "2026-03-01" },
  access_scopes: ["CN-ALL"],
  lines: [{ metric_id: "M03", version: "2.0.0", value: 0 }],
});

function buildRef(
  metricId: string,
  version: string,
  value: number | null,
  period: { start: string; end: string }
): string {
  return JSON.stringify({
    ...REF_META,
    period,
    lines: [{ metric_id: metricId, version, value }],
  });
}

async function openReconcilePanel(
  page: import("@playwright/test").Page
): Promise<any> {
  test.setTimeout(240_000);
  await loginAs(page, page.request, "ops_east");
  await page.goto("/analysis");
  // 条件等待 + 重试一次：模型偶发直答不走工具 → 无结果卡/对账面板（实测撞过），
  // 每轮以 ask 响应到达为完成条件，面板出现即成功并回传 ask 载荷（含 facts/run 事实）。
  let payload: any = {};
  for (let i = 0; i < 2; i++) {
    await page
      .getByRole("textbox", { name: "业务问题" })
      .fill("2月期间净收款是多少？");
    const askResp = page.waitForResponse(
      (r) => r.url().includes("/api/analysis/ask") && r.request().method() === "POST",
      { timeout: 90_000 }
    );
    await page.getByRole("button", { name: "提问" }).click();
    const resp = await askResp;
    try {
      payload = await resp.json();
    } catch {
      /* 非 JSON 响应忽略 */
    }
    const panelReady = await page
      .getByRole("heading", { name: "经营对账（独立权威对照）" })
      .waitFor({ state: "visible", timeout: 30_000 })
      .then(() => true)
      .catch(() => false);
    if (panelReady) return payload;
  }
  await expect(page.getByRole("heading", { name: "经营对账（独立权威对照）" })).toBeVisible({
    timeout: 30000,
  });
  return payload;
}

async function submitRef(
  page: import("@playwright/test").Page,
  refJson: string
): Promise<any> {
  // 条件等待：先挂对账响应监听再点击，取回完整对账报告
  const respPromise = page.waitForResponse(
    (r) =>
      r.url().includes("/api/analysis/reconciliation") && r.request().method() === "POST",
    { timeout: 60_000 }
  );
  await page.getByRole("textbox").last().fill(refJson);
  await page.getByRole("button", { name: "运行对账" }).click();
  const resp = await respPromise;
  return await resp.json();
}

/**
 * fixture 自校准：run 的口径版本随模型查询形态变化（实测 M03 有时"口径版本未知"、
 * work_package.facts 有时为空），硬编码版本/事实无法稳定命中可比路径 ——
 * 先提交探针对照取回 evidence.primary.versions（run 真实口径版本）与
 * evidence.primary.period（run 真实期间），后续按版本表逐行提交，
 * 以对账响应 lines[0].primary（服务端主侧值）判行是否可比。
 */
async function probeRun(
  page: import("@playwright/test").Page,
  askPayload: any
): Promise<{ period: { start: string; end: string }; versions: Record<string, string> }> {
  const facts: any[] = askPayload?.work_package?.facts ?? [];
  const probeMid = facts[0]?.metric_id ?? "M03";
  const probe = await submitRef(
    page,
    buildRef(probeMid, "0.0.0-calib", 0, { start: "2026-02-01", end: "2026-03-01" })
  );
  const versions: Record<string, string> = probe?.evidence?.primary?.versions ?? {};
  const period = {
    start: String(probe?.evidence?.primary?.period?.start ?? "2026-02-01"),
    end: String(probe?.evidence?.primary?.period?.end ?? "2026-03-01"),
  };
  return { period, versions };
}

test("可比对账：差异来自已发布 DM 与独立对照，页面不泄物理表名", async ({ page }) => {
  const askPayload = await openReconcilePanel(page);
  const { period, versions } = await probeRun(page, askPayload);
  const keys = Object.keys(versions);
  expect(keys.length, "run 应携带至少一个口径版本").toBeGreaterThan(0);
  // 按版本表逐行提交（同口径版本 → 必可比）：value=0 → 差额=主侧值，
  // 以响应 lines[0].primary 判定主侧有值（服务端 run 事实），命中即为最终渲染结果。
  let comparable: any = null;
  for (const mid of keys.slice(0, 3)) {
    const rep = await submitRef(page, buildRef(mid, String(versions[mid]), 0, period));
    const line = (rep?.lines ?? [])[0];
    if (line && line.primary !== null && line.primary !== undefined) {
      comparable = rep;
      break;
    }
  }
  expect(comparable, "应存在一条主侧有值的可比行").toBeTruthy();
  // 可比 → 给净差（整数分）；差异行分开记负/零/缺失
  await expect(page.getByText(/净差 .* 分（主侧 − 参考对照/)).toBeVisible({ timeout: 30000 });
  await expect(page.getByText(/零差额|缺失（≠0，不补零）|未知差额/).first()).toBeVisible({
    timeout: 15000,
  });
  // 事实/推断/建议标记
  await expect(page.getByText("[事实]").first()).toBeVisible({ timeout: 15000 });
  // 物理表名与技术 SQL 不得出现在业务页
  await expect(page.locator("body")).not.toContainText("ads_cash_metric");
  await expect(page.locator("body")).not.toContainText("dwd_cash_fact");
});

test("口径不同：拒绝给净差，只给不可比原因", async ({ page }) => {
  const askPayload = await openReconcilePanel(page);
  const { period, versions } = await probeRun(page, askPayload);
  const keys = Object.keys(versions);
  expect(keys.length, "run 应携带至少一个口径版本").toBeGreaterThan(0);
  // 同指标但口径版本人为错开（≠ run 版本）→ 必"口径版本不同" → 不可比，不给净差
  await submitRef(page, buildRef(String(keys[0]), "9.9.9-口径不同", 0, period));
  // 精确锚定对账结果行（"不可比 —— 不给净差"）：宽匹配「不可比」会命中折叠回答里
  // 的「不可直接比较」等隐藏文本（Playwright 视 hidden 为不可见 → 误报），此处收窄更严格。
  await expect(page.getByText(/不可比\s*——\s*不给净差/).first()).toBeVisible({ timeout: 30000 });
  // 不可比原因随结果渲染：显式 30s（替代默认 5s 短等）。
  // 精确锚定对账结果行的原因文本「口径版本不同（mid：X ≠ Y）」：宽匹配会命中折叠回答
  // 内的隐藏叙事文本（.first() 取到 hidden 元素 → toBeVisible 误报），
  // 收窄到结果行格式 —— 更严格非更松（同类处理见「不可比」断言）。
  await expect(
    page.getByText(/口径版本不同（[^）]*≠[^）]*）/).first()
  ).toBeVisible({ timeout: 30000 });
  // 不可比不给净差
  await expect(page.getByText(/不给净差/).first()).toBeVisible({ timeout: 15000 });
});

test("负例：参考对照超出可读范围 → 403 诚实拒绝（不披露内容）", async ({ page }) => {
  await openReconcilePanel(page);
  // 条件等待：先挂对账响应监听再点击，精确取 403 状态与错误码
  const respPromise = page.waitForResponse(
    (r) =>
      r.url().includes("/api/analysis/reconciliation") && r.request().method() === "POST",
    { timeout: 60_000 }
  );
  await page.getByRole("textbox").last().fill(REF_OUT_OF_SCOPE);
  await page.getByRole("button", { name: "运行对账" }).click();
  const resp = await respPromise;
  expect(resp.status()).toBe(403);
  const body = await resp.json();
  expect(body?.error?.code).toBe("REFERENCE_UNAUTHORIZED");
  // 诚实拒绝：页面只出拒绝文案，不给净差；403 响应体不披露参考内容（不披露内容的契约）
  await expect(page.getByText(/无权访问该参考对照/).first()).toBeVisible({ timeout: 15000 });
  await expect(page.getByText(/净差 .* 分（主侧 − 参考对照/)).toHaveCount(0);
  expect(JSON.stringify(body)).not.toContain("营销月报");
});
