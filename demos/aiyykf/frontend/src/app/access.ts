// 计划 T14 路由访问控制：菜单与路由保护由 capabilities 构造；
// 前端负责体验，服务器负责实际授权（直达无权接口仍返回 403）。

export interface AccessUser {
  user_id: string;
  capabilities: string[];
}

// 每个后台入口的能力要求（导航与路由保护同源；服务器逐接口实拦）。
export const ADMIN_ENTRY_CAPABILITIES: Record<string, string[]> = {
  "/admin/data": ["publish_config"],
  "/admin/documents": ["edit_documents", "view_documents"],
  "/admin/settings": ["publish_config", "manage_identities"],
  "/admin/agents": ["publish_config", "review_feedback"],
  "/admin/datasets": ["publish_config"],
  "/admin/assets": ["publish_config", "edit_documents", "view_technical_meta"],
  "/admin/feedback": ["review_feedback", "review_document_feedback"],
  "/admin/releases": ["publish_config"],
  "/admin/runtime": ["manage_runtime", "view_technical_meta"],
};

const ADMIN_CAPABILITIES = ["publish_config", "review_feedback", "manage_runtime", "manage_identities", "edit_documents", "view_documents", "review_document_feedback"];

export const BUSINESS_PATHS = [
  "/assistant",
  "/analysis",
  "/knowledge",
  "/history",
  "/my-feedback",
  "/preferences",
] as const;

export const ADMIN_PATHS = [
  "/admin/data",
  "/admin/documents",
  "/admin/feedback",
  "/admin/settings",
] as const;

export function isAdminIdentity(me: AccessUser | null): boolean {
  return !!me?.capabilities?.some((c) => ADMIN_CAPABILITIES.includes(c));
}

export function canAccess(me: AccessUser | null, path: string): boolean {
  if (!me) return false;
  if (path.startsWith("/admin/")) {
    const caps = ADMIN_ENTRY_CAPABILITIES[path];
    if (!caps) return isAdminIdentity(me);
    return me.capabilities?.some((c) => caps.includes(c)) ?? false;
  }
  return true;
}
