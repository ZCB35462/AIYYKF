import type { MeView } from "./contracts";

export function defaultWorkspace(me: Pick<MeView, "capabilities" | "data_scopes"> | null): string {
  return me?.capabilities.includes("run_analysis") && me.data_scopes.length ? "/analysis" : "/knowledge";
}

const PAGE_TITLES: Record<string, string> = {
  "/login": "登录",
  "/analysis": "经营分析",
  "/knowledge": "制度问答",
  "/history": "我的历史",
  "/my-feedback": "我的反馈",
  "/preferences": "个人偏好",
  "/admin/data": "数据与指标 · 管理后台",
  "/admin/documents": "制度资料 · 管理后台",
  "/admin/feedback": "问题反馈 · 管理后台",
  "/admin/settings": "系统设置 · 管理后台",
};

export function pageTitle(pathname: string): string {
  return `${PAGE_TITLES[pathname] ?? "经营分析"} · AIYYKF`;
}
