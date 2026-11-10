// App shells matching ui-concepts v2: slim top header (AIYYKF +
// 经营与知识助手 + 设计示例 + role avatar), business nav rail (两工作台 +
// 三个个人入口) and admin nav rail (六入口 + 返回业务工作台).
// 计划 T14：菜单由 capabilities 构造，导航用真实路由；服务器负责实际授权。

import React from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "./auth";
import { canAccess } from "./access";
import { roleLabel } from "./roles";

// Minimal 18px stroke icon set (mockup-style outline icons).
function Icon({ name }: { name: string }) {
  const common = {
    className: "nav-icon",
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
  };
  switch (name) {
    case "chart":
      return (
        <svg {...common}>
          <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
        </svg>
      );
    case "doc":
      return (
        <svg {...common}>
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
          <path d="M14 2v6h6M9 13h6M9 17h6" />
        </svg>
      );
    case "clock":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="9" />
          <path d="M12 7v5l3 3" />
        </svg>
      );
    case "chat":
      return (
        <svg {...common}>
          <path d="M21 15a2 2 0 0 1-2 2H8l-5 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
      );
    case "gear":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1-1.55 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.7 1.7 0 0 0 .34-1.87 1.7 1.7 0 0 0-1.55-1H3a2 2 0 1 1 0-4h.09a1.7 1.7 0 0 0 1.55-1 1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.7 1.7 0 0 0 1.87.34h.09a1.7 1.7 0 0 0 1-1.55V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.55 1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.7 1.7 0 0 0-.34 1.87v.09a1.7 1.7 0 0 0 1.55 1H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.55 1z" />
        </svg>
      );
    case "search":
      return (
        <svg {...common}>
          <circle cx="11" cy="11" r="7" />
          <path d="m21 21-4.3-4.3" />
        </svg>
      );
    case "back":
      return (
        <svg {...common}>
          <path d="M19 12H5M12 19l-7-7 7-7" />
        </svg>
      );
    default:
      return null;
  }
}

export function Topbar({ role }: { role: string }) {
  // 计划 §1.5：顶部全局搜索缩为明确入口内搜索，不造未实现的跨资料搜索。
  return (
    <header className="topbar">
      <span className="brand">AIYYKF</span>
      <span className="brand-sub">经营与知识助手</span>
      <span className="badge-demo">设计示例</span>
      <span className="spacer" />
      <span className="role-chip">
        <span className="avatar">{role ? role.slice(0, 1) : "?"}</span>
        <b>{role}</b>
      </span>
    </header>
  );
}

const BUSINESS_NAV: { to: string; label: string; icon: string }[] = [
  // P5-A：企业助手置首（统一提问入口）
  { to: "/assistant", label: "企业助手", icon: "chat" },
  { to: "/analysis", label: "经营分析", icon: "chart" },
  { to: "/knowledge", label: "制度办理", icon: "doc" },
];

const PERSONAL_NAV: { to: string; label: string; icon: string }[] = [
  { to: "/history", label: "我的历史", icon: "clock" },
  { to: "/my-feedback", label: "我的反馈", icon: "chat" },
  { to: "/preferences", label: "个人偏好", icon: "gear" },
];

export function BusinessShell({
  children,
}: {
  children: React.ReactNode;
}) {
  const { me, logout } = useAuth();
  const adminEntries = ADMIN_NAV.filter((n) => canAccess(me, n.to));
  return (
    <div>
      <Topbar role={roleLabel(me)} />
      <div className="app-frame">
        <aside className="sidenav">
          {BUSINESS_NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              className={({ isActive }) =>
                `nav-item${isActive ? " nav-active" : ""}`
              }
            >
              <Icon name={n.icon} />
              {n.label}
            </NavLink>
          ))}
          <hr className="nav-divider" />
          {PERSONAL_NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              className={({ isActive }) =>
                `nav-item${isActive ? " nav-active" : ""}`
              }
            >
              <Icon name={n.icon} />
              {n.label}
            </NavLink>
          ))}
          <div className="nav-bottom">
            {adminEntries.length ? (
              <NavLink to={adminEntries[0].to} className="nav-item">
                <Icon name="gear" />
                管理后台
              </NavLink>
            ) : null}
            <button
              type="button"
              className="nav-item"
              onClick={() => void logout()}
            >
              <Icon name="back" />
              退出登录
            </button>
          </div>
        </aside>
        <main className="main">{children}</main>
      </div>
      <p className="footer-note">本地演示环境 · 数据与制度均为示例</p>
    </div>
  );
}

const ADMIN_NAV: { to: string; label: string; icon: string }[] = [
  { to: "/admin/agents", label: "Agent配置", icon: "gear" },
  { to: "/admin/datasets", label: "数据与场景", icon: "chart" },
  { to: "/admin/assets", label: "资料与口径", icon: "doc" },
  { to: "/admin/feedback", label: "反馈与纠错", icon: "chat" },
  { to: "/admin/releases", label: "评测与发布", icon: "clock" },
  { to: "/admin/runtime", label: "运行与权限", icon: "search" },
];

export function AdminShell({
  children,
}: {
  children: React.ReactNode;
}) {
  const { me, logout } = useAuth();
  const navigate = useNavigate();
  return (
    <div>
      <Topbar role={roleLabel(me)} />
      <div className="app-frame">
        <aside className="sidenav">
          <div className="nav-title">管理后台</div>
          {ADMIN_NAV.filter((n) => canAccess(me, n.to)).map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              className={({ isActive }) =>
                `nav-item${isActive ? " nav-active" : ""}`
              }
            >
              <Icon name={n.icon} />
              {n.label}
            </NavLink>
          ))}
          <div className="nav-bottom">
            <button
              type="button"
              className="nav-item"
              onClick={() => navigate("/analysis")}
            >
              <Icon name="back" />
              返回业务工作台
            </button>
            <button
              type="button"
              className="nav-item"
              onClick={() => void logout()}
            >
              <Icon name="back" />
              退出登录
            </button>
          </div>
        </aside>
        <main className="main">{children}</main>
      </div>
      <p className="footer-note">本地演示环境 · 数据与制度均为示例</p>
    </div>
  );
}
