// Login page per ui-concepts-v2 04-login: calm two-column intro + sign-in
// card, single unified demo entry below (H1-B). No sidebar / role dropdown.

import React, { useState } from "react";
import { DEMO_CREDENTIALS, useAuth } from "../../app/auth";

// H1-B：演示区改**单个统一入口**（demo/demo 一键登录）；多账号网格已移除。
// 演示账号具备完整演示权限（经营分析、制度问答、后台配置）；
// 权限校验仍在服务端 —— 不是「没有权限控制」，服务端逐接口实拦。
export const DEMO_ENTRY = {
  heading: "演示账号说明",
  button: "进入演示",
  desc: "统一演示账号：具备完整演示权限（经营分析、制度问答、后台配置）；权限校验仍在服务端。",
};

/** 单卡片入口（测试挂钩：入口唯一，账号即统一演示账号）。 */
export function demoEntryCards(): Array<{ username: string; button: string }> {
  return [{ username: DEMO_CREDENTIALS.username, button: DEMO_ENTRY.button }];
}

export function LoginPage() {
  const { loginAs, loginDemo } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const submit = async (u: string, p: string) => {
    if (!u.trim() || !p.trim()) {
      setError("请输入用户名与密码");
      return;
    }
    setError("");
    setLoading(true);
    try {
      await loginAs(u.trim(), p);
    } catch {
      setError("用户名或密码不正确");
    } finally {
      setLoading(false);
    }
  };

  // H1-B：一键进入演示（统一演示账号，走 auth.loginDemo 单一真源）
  const enterDemo = async () => {
    setError("");
    setLoading(true);
    try {
      await loginDemo();
    } catch {
      setError("演示登录失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <header className="topbar">
        <span className="brand">AIYYKF</span>
        <span className="brand-sub">经营与知识助手</span>
        <span className="badge-demo">设计示例</span>
      </header>
      <div className="login-wrap">
        <div className="login-cols">
          <div className="login-intro">
            <h2>经营分析与制度助手</h2>
            <p className="login-lede">
              用自然语言获取经营数据，快速问答企业制度，
              <br />
              让信息更易找、决策更高效。
            </p>
            <div className="intro-row">
              <span className="intro-icon" aria-hidden>
                <svg
                  viewBox="0 0 24 24"
                  width="20"
                  height="20"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                >
                  <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
                </svg>
              </span>
              <span>
                <b>自然语言查数</b>
                <small>通过自然语言快速获取经营数据与趋势分析，支持多维对比。</small>
              </span>
            </div>
            <div className="intro-row">
              <span className="intro-icon" aria-hidden>
                <svg
                  viewBox="0 0 24 24"
                  width="20"
                  height="20"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                >
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                  <path d="M14 2v6h6M9 13h6M9 17h6" />
                </svg>
              </span>
              <span>
                <b>制度问答与原文引用</b>
                <small>基于企业制度库进行问答，并提供原文引用，确保答案可靠。</small>
              </span>
            </div>
          </div>
          <form
            className="login-card"
            onSubmit={(e) => {
              e.preventDefault();
              void submit(username, password);
            }}
          >
            <h3>欢迎登录</h3>
            <p className="hint" style={{ marginTop: -8, marginBottom: 16 }}>
              登录 AIYYKF，开始使用经营分析与制度助手。
            </p>
            <div className="field">
              <label htmlFor="login-user">用户名</label>
              <input
                id="login-user"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="演示账号"
                autoComplete="username"
              />
            </div>
            <div className="field">
              <label htmlFor="login-pass">密码</label>
              <input
                id="login-pass"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="请输入密码"
                autoComplete="current-password"
              />
            </div>
            <button
              type="submit"
              disabled={loading}
              style={{ width: "100%", height: 44, marginTop: 6 }}
            >
              {loading ? "登录中…" : "登录"}
            </button>
            <p className="hint" style={{ margin: "12px 0 0" }}>
              <span aria-hidden>ⓘ </span>
              登录后按账号授权显示功能。
            </p>
            {error ? (
              <p className="note" role="alert" style={{ marginTop: 10 }}>
                {error}
              </p>
            ) : null}
          </form>
        </div>
        <div className="login-accounts">
          <div className="panel" style={{ marginBottom: 0 }}>
            <h3>{DEMO_ENTRY.heading}</h3>
            {/* H1-B：单个统一演示入口（demo/demo）；多账号网格与
                「使用各自账号登录」文案已移除 */}
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 12,
                padding: "12px 14px",
                border: "1px solid var(--border)",
                borderRadius: 10,
                background: "#fbfcfa",
              }}
            >
              <span className="avatar" style={{ width: 38, height: 38, fontSize: 15 }}>
                演
              </span>
              <span style={{ minWidth: 0, flex: 1 }}>
                <b style={{ display: "block", fontSize: 14 }}>统一演示账号</b>
                <small className="muted">{DEMO_ENTRY.desc}</small>
              </span>
              <button
                type="button"
                className="btn-ghost"
                disabled={loading}
                onClick={() => void enterDemo()}
              >
                {DEMO_ENTRY.button}
              </button>
            </div>
            <p className="hint" style={{ marginBottom: 0, marginTop: 12 }}>
              <span aria-hidden>ⓘ </span>
              一键进入演示；权限校验仍在服务端，按账号授权显示功能。
            </p>
          </div>
        </div>
      </div>
      <p className="footer-note">本地演示环境 · 数据与制度均为示例</p>
    </div>
  );
}
