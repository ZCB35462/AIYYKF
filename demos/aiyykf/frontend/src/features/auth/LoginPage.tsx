// Login page per ui-concepts-v2 04-login: calm two-column intro + sign-in
// card, demo account cards below. No sidebar / role dropdown.

import React, { useState } from "react";
import { useAuth } from "../../app/auth";

const DEMO_ACCOUNTS = [
  {
    label: "运营人员",
    username: "ops_east",
    password: "demo-ops-east",
    desc: "查看经营分析数据",
  },
  {
    label: "内容维护者",
    username: "content_editor",
    password: "demo-content",
    desc: "管理制度内容",
  },
  {
    label: "技术维护者",
    username: "technical_reviewer",
    password: "demo-tech",
    desc: "系统配置与维护",
  },
];

export function LoginPage() {
  const { loginAs } = useAuth();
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
            <h3>演示账号说明</h3>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
                gap: 12,
              }}
            >
              {DEMO_ACCOUNTS.map((a) => (
                <div
                  key={a.username}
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
                    {a.label.slice(0, 1)}
                  </span>
                  <span style={{ minWidth: 0, flex: 1 }}>
                    <b style={{ display: "block", fontSize: 14 }}>{a.label}</b>
                    <small className="muted">{a.desc}</small>
                  </span>
                  <button
                    type="button"
                    className="btn-ghost"
                    disabled={loading}
                    onClick={() => void submit(a.username, a.password)}
                  >
                    使用此账号
                  </button>
                </div>
              ))}
            </div>
            <p className="hint" style={{ marginBottom: 0, marginTop: 12 }}>
              <span aria-hidden>ⓘ </span>
              使用各自账号登录，权限由服务器校验。
            </p>
          </div>
        </div>
      </div>
      <p className="footer-note">本地演示环境 · 数据与制度均为示例</p>
    </div>
  );
}
