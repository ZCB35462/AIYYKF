import { expect, it } from "vitest";
import { defaultWorkspace, pageTitle } from "./navigation";

it("uses the analysis workspace only with both capability and data scope", () => {
  expect(defaultWorkspace({ capabilities: ["run_analysis"], data_scopes: ["CN-EAST"] })).toBe("/analysis");
  expect(defaultWorkspace({ capabilities: ["run_analysis"], data_scopes: [] })).toBe("/knowledge");
  expect(defaultWorkspace({ capabilities: ["manage_grants"], data_scopes: ["*"] })).toBe("/knowledge");
});

it("uses a page-specific browser title", () => {
  expect(pageTitle("/knowledge")).toBe("制度问答 · AIYYKF");
  expect(pageTitle("/admin/settings")).toBe("系统设置 · 管理后台 · AIYYKF");
  expect(pageTitle("/unknown")).toBe("经营分析 · AIYYKF");
});
