import { describe, expect, it } from "vitest";

import { canAccess, isAdminIdentity, type AccessUser } from "./access";

const ops: AccessUser = {
  user_id: "ops_east",
  capabilities: ["run_analysis", "view_own_feedback"],
};
const tech: AccessUser = {
  user_id: "technical_reviewer",
  capabilities: ["review_feedback"],
};
const admin: AccessUser = {
  user_id: "permission_admin",
  capabilities: ["publish_config", "manage_runtime"],
};

describe("路由访问控制（计划 T14）", () => {
  it("业务路由对任何已登录用户开放", () => {
    for (const p of [
      "/analysis",
      "/knowledge",
      "/history",
      "/my-feedback",
      "/preferences",
    ]) {
      expect(canAccess(ops, p), p).toBe(true);
    }
  });

  it("业务账号不获得后台路由", () => {
    for (const p of [
      "/admin/agents",
      "/admin/datasets",
      "/admin/assets",
      "/admin/feedback",
      "/admin/releases",
      "/admin/runtime",
    ]) {
      expect(canAccess(ops, p), p).toBe(false);
    }
  });

  it("后台路由对具备后台能力的账号开放", () => {
    expect(canAccess(tech, "/admin/feedback")).toBe(true);
    expect(canAccess(admin, "/admin/agents")).toBe(true);
    expect(canAccess(admin, "/admin/runtime")).toBe(true);
  });

  it("未登录一律拒绝", () => {
    expect(canAccess(null, "/analysis")).toBe(false);
    expect(canAccess(null, "/admin/agents")).toBe(false);
  });

  it("isAdminIdentity 与能力列表一致", () => {
    expect(isAdminIdentity(ops)).toBe(false);
    expect(isAdminIdentity(admin)).toBe(true);
  });
});
