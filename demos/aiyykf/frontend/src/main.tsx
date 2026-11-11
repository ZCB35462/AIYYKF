// 计划 T14：真实路由 + 路由保护。路由守卫只负责体验，
// 服务器负责实际授权；直达无权后台路由显示「无权访问」页。

import React from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Navigate,
  Outlet,
  Route,
  Routes,
  useParams,
  useLocation,
} from "react-router-dom";
import { AnalysisPage } from "./features/analysis/AnalysisPage";
import { AssistantPage } from "./features/assistant/AssistantPage";
import { KnowledgePage } from "./features/knowledge/KnowledgePage";
import { LoginPage } from "./features/auth/LoginPage";
import { HistoryPage } from "./features/personal/HistoryPage";
import { MyFeedbackPage } from "./features/personal/MyFeedbackPage";
import { PreferencesPage } from "./features/personal/PreferencesPage";
import { AdminShell, BusinessShell } from "./app/shell";
import { canAccess } from "./app/access";
import { StatusPanel } from "./app/StatusPanel";
import { AgentConfigPage } from "./features/admin/AgentConfigPage";
import { DataScenariosPage } from "./features/admin/DataScenariosPage";
import { DocumentsMetricsPage } from "./features/admin/DocumentsMetricsPage";
import { FeedbackPage } from "./features/admin/FeedbackPage";
import { ReleasesPage } from "./features/admin/ReleasesPage";
import { RuntimePermissionsPage } from "./features/admin/RuntimePermissionsPage";
import { AuthProvider, useAuth } from "./app/auth";
import "./app/tokens.css";

function AdminSection({ section }: { section: string }) {
  const { me } = useAuth();
  const csrf = me?.csrf_token || "";
  const user = me?.user_id || "";
  switch (section) {
    case "agents":
      return <AgentConfigPage csrf={csrf} user={user} />;
    case "datasets":
      return <DataScenariosPage />;
    case "assets":
      return <DocumentsMetricsPage />;
    case "feedback":
      return <FeedbackPage csrf={csrf} user={user} />;
    case "releases":
      return <ReleasesPage csrf={csrf} user={user} />;
    case "runtime":
      return <RuntimePermissionsPage />;
    default:
      return <Navigate to="/admin/agents" replace />;
  }
}

function DeniedAdmin() {
  return (
    <main className="main">
      <div className="page-head">
        <h2>无权访问</h2>
        <p className="page-sub">该后台入口需要管理员能力；链接直达同样受服务器校验。</p>
      </div>
      <StatusPanel state="denied" />
    </main>
  );
}

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { me, ready } = useAuth();
  const location = useLocation();
  if (!ready) {
    return (
      <div className="state-loading" style={{ padding: 40 }}>
        <span className="dot" />
        正在加载会话…
      </div>
    );
  }
  if (!me) {
    // 保留来源路径，登录后可回到原视图（可恢复 thread_id 随查询状态留在页面）。
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return <>{children}</>;
}

function RequireAdmin({ children }: { children: React.ReactNode }) {
  const { me } = useAuth();
  const location = useLocation();
  // 按入口能力校验：无权即整页拒绝（不再渲染半页内容+横幅的自相矛盾态）
  if (!canAccess(me, location.pathname)) {
    return <DeniedAdmin />;
  }
  return <>{children}</>;
}

function LoginRoute() {
  const { me, ready } = useAuth();
  if (!ready) {
    return (
      <div className="state-loading" style={{ padding: 40 }}>
        <span className="dot" />
        正在加载会话…
      </div>
    );
  }
  if (me) return <Navigate to="/assistant" replace />;
  return <LoginPage />;
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginRoute />} />
      <Route
        element={
          <RequireAuth>
            <BusinessShell>
              <Outlet />
            </BusinessShell>
          </RequireAuth>
        }
      >
        <Route path="/assistant" element={<AssistantPage />} />
        <Route path="/analysis" element={<AnalysisPage />} />
        <Route path="/knowledge" element={<KnowledgePage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/my-feedback" element={<MyFeedbackPage />} />
        <Route path="/preferences" element={<PreferencesPage />} />
      </Route>
      <Route
        path="/admin/:section"
        element={
          <RequireAuth>
            <RequireAdmin>
              <AdminShell>
                <AdminSectionBridge />
              </AdminShell>
            </RequireAdmin>
          </RequireAuth>
        }
      />
      {/* M1：默认落地页 = 企业助手 */}
      <Route path="/" element={<Navigate to="/assistant" replace />} />
      <Route path="*" element={<Navigate to="/assistant" replace />} />
    </Routes>
  );
}

function AdminSectionBridge() {
  const { section = "" } = useParams();
  return <AdminSection section={section} />;
}

const el = document.getElementById("root");
if (el) {
  createRoot(el).render(
    <React.StrictMode>
      <BrowserRouter>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </BrowserRouter>
    </React.StrictMode>
  );
}
