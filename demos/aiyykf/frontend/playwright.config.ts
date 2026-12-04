import { defineConfig } from "@playwright/test";

// 前置：本地已启动 backend(127.0.0.1:8765) 与 vite(127.0.0.1:5173)。
// vite 代理 /api → 8765，与人工演示环境一致。
export default defineConfig({
  testDir: "./tests",
  timeout: 30_000,
  // 后端为单活动任务设计（JobStore one-active）且 sqlite 共享，串行执行避免互扰
  workers: 1,
  use: {
    baseURL: process.env.AIYYKF_E2E_BASE_URL || "http://127.0.0.1:5173",
    locale: "zh-CN",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: undefined,
});
