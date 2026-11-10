import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";
import { setUnauthorizedHandler } from "./api";
import { clearStoredConversations } from "./conversations";

import type { MeView } from "./contracts";

// H1-B：统一演示账号（后端提供，具备完整演示权限）。
// 权限校验仍在服务端 —— 前端一键登录不放宽任何鉴权，服务端逐接口实拦。
export const DEMO_CREDENTIALS = { username: "demo", password: "demo" } as const;

/**
 * Global session state. Identity survives tab switches and page reloads via
 * GET /api/me (HttpOnly session cookie + per-session csrf_token) — pages no
 * longer keep their own login state that dies on unmount.
 */
type AuthContextValue = {
  me: MeView | null;
  ready: boolean;
  loginAs: (username: string, password: string) => Promise<void>;
  loginDemo: () => Promise<void>;
  loginAdmin: () => Promise<void>;
  logout: () => Promise<void>;
};

const AuthCtx = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<MeView | null>(null);
  const [ready, setReady] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const r = await fetch("/api/me", { credentials: "include" });
      setMe(r.ok ? ((await r.json()) as MeView) : null);
    } catch {
      setMe(null);
    } finally {
      setReady(true);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // 401 清理会话（计划 T14）：api<T> 检测到会话失效时由这里统一清空，
  // 并清理本地会话缓存（只清应用专属 key，绝不 localStorage.clear()）。
  useEffect(() => {
    setUnauthorizedHandler(() => {
      try {
        clearStoredConversations(window.localStorage);
      } catch {
        /* 存储不可用不影响状态清理 */
      }
      setMe(null);
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  const loginAs = useCallback(async (username: string, password: string) => {
    const r = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify({ username, password }),
    });
    if (!r.ok) throw new Error("登录失败");
    setMe((await r.json()) as MeView);
  }, []);

  // H1-B：演示/管理入口都指向同一统一演示账号（demo/demo）
  const loginDemo = useCallback(
    () => loginAs(DEMO_CREDENTIALS.username, DEMO_CREDENTIALS.password),
    [loginAs]
  );
  const loginAdmin = useCallback(
    () => loginAs(DEMO_CREDENTIALS.username, DEMO_CREDENTIALS.password),
    [loginAs]
  );

  const logout = useCallback(async () => {
    if (!me) return;
    try {
      await fetch("/api/auth/logout", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": me.csrf_token,
        },
        credentials: "include",
      });
    } catch {
      /* 本地状态已清，网络失败不阻塞登出 */
    }
    try {
      clearStoredConversations(window.localStorage, me.user_id);
    } catch {
      /* 存储不可用不影响登出 */
    }
    setMe(null);
  }, [me]);

  return (
    <AuthCtx.Provider
      value={{ me, ready, loginAs, loginDemo, loginAdmin, logout }}
    >
      {children}
    </AuthCtx.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthCtx);
  if (!value) {
    throw new Error("useAuth must be used within AuthProvider");
  }
  return value;
}
