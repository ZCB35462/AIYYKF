// 计划 T14：真实路由 + 路由保护。路由守卫只负责体验，
// 服务器负责实际授权；直达无权后台路由显示「无权访问」页。

import React, { useEffect } from "react";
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
import { defaultWorkspace, pageTitle } from "./app/navigation";
import { KnowledgePage } from "./features/knowledge/KnowledgePage";
import { LoginPage } from "./features/auth/LoginPage";
import { HistoryPage } from "./features/personal/HistoryPage";
import { MyFeedbackPage } from "./features/personal/MyFeedbackPage";
import { PreferencesPage } from "./features/personal/PreferencesPage";
import { AdminShell, BusinessShell } from "./app/shell";
import { canAccess } from "./app/access";
import { StatusPanel } from "./app/StatusPanel";
import { DataMaintenancePage } from "./features/admin/DataMaintenancePage";
import { DocumentMaintenancePage } from "./features/admin/DocumentMaintenancePage";
import { FeedbackMaintenancePage } from "./features/admin/FeedbackMaintenancePage";
import { SystemMaintenancePage } from "./features/admin/SystemMaintenancePage";
import { defaultAdminPath } from "./features/admin/adminWorkspaceModel";
import { AuthProvider, useAuth } from "./app/auth";
import "./app/tokens.css";

function AdminSection({ section }: { section: string }) {
  const { me } = useAuth();
  switch (section) {
    case "data": return <DataMaintenancePage />;
    case "documents": return <DocumentMaintenancePage />;
    case "settings": return <SystemMaintenancePage />;
    case "agents":
      return <Navigate to="/admin/settings" replace />;
    case "datasets":
      return <Navigate to="/admin/data" replace />;
    case "assets":
      return <Navigate to="/admin/documents" replace />;
    case "feedback":
      return <FeedbackMaintenancePage />;
    case "releases":
      return <Navigate to="/admin/data" replace />;
    case "runtime":
      return <Navigate to="/admin/settings" replace />;
    default:
      return <Navigate to={defaultAdminPath(me?.capabilities || [])} replace />;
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
  if (me) return <Navigate to={defaultWorkspace(me)} replace />;
  return <LoginPage />;
}

function AppRoutes() {
  return (
    <>
      <DocumentTitle />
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
          <Route path="/assistant" element={<DefaultWorkspace />} />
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
        <Route path="/" element={<DefaultWorkspace />} />
        <Route path="*" element={<DefaultWorkspace />} />
      </Routes>
    </>
  );
}

function DocumentTitle() {
  const { pathname } = useLocation();
  useEffect(() => {
    document.title = pageTitle(pathname);
  }, [pathname]);
  return null;
}

function DefaultWorkspace() {
  const { me } = useAuth();
  return <Navigate to={defaultWorkspace(me)} replace />;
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
