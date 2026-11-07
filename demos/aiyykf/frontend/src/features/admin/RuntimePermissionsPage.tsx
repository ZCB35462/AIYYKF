import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "../../app/auth";
import { apiGet, fetchHealthLive, fetchHealthReady } from "./api";
import type { RunView } from "../../app/contracts";

type TabId = "runs" | "resources" | "account";

const TABS: { id: TabId; label: string }[] = [
  { id: "runs", label: "运行记录" },
  { id: "resources", label: "资源与错误" },
  { id: "account", label: "账号与范围" },
];

function workspaceZh(w: string): string {
  if (w === "analysis") return "经营分析";
  if (w === "knowledge") return "制度办理";
  if (w === "data") return "数据生成";
  return w;
}

const STATE_BADGE: Record<string, { cls: string; label: string }> = {
  completed: { cls: "badge-hit", label: "已完成" },
  running: { cls: "badge-info", label: "运行中" },
  needs_clarification: { cls: "badge-warn", label: "待澄清" },
  failed: { cls: "badge-danger", label: "失败" },
  denied: { cls: "badge-danger", label: "已拒绝" },
  budget_exceeded: { cls: "badge-warn", label: "预算超限" },
  cancelled: { cls: "badge-neutral", label: "已取消" },
  interrupted: { cls: "badge-neutral", label: "已中断" },
  stale: { cls: "badge-neutral", label: "已过期" },
};

function StateBadge({ state }: { state: string }) {
  const s = STATE_BADGE[state] || { cls: "badge-neutral", label: state };
  return <span className={`badge ${s.cls}`}>{s.label}</span>;
}

const monoStyle = { fontFamily: "Consolas, monospace", fontSize: 12.5 } as const;

export function RuntimePermissionsPage() {
  const { me, ready } = useAuth();
  const [tab, setTab] = useState<TabId>("runs");

  // 运行记录：无列表 API，仅保存本页会话内查询过的运行。
  const [runInput, setRunInput] = useState("");
  const [runs, setRuns] = useState<RunView[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [querying, setQuerying] = useState(false);
  const [queryError, setQueryError] = useState("");
  const [showRaw, setShowRaw] = useState(false);

  const [live, setLive] = useState("");
  const [readyState, setReadyState] = useState<{
    status: string;
    missing: string[];
    dependencies: Record<string, boolean>;
  } | null>(null);
  const [healthError, setHealthError] = useState("");
  const [healthLoading, setHealthLoading] = useState(false);

  // 运行列表（图12）：与问答记录同源，登录后自动加载
  const [runList, setRunList] = useState<
    { run_id: string; workspace: string; state: string; current_action: string | null; created_at?: string }[]
  >([]);
  const [listErr, setListErr] = useState("");

  const loadRunList = useCallback(async () => {
    setListErr("");
    try {
      const r = await fetch("/api/runs", { credentials: "include" });
      if (!r.ok) throw new Error(`加载失败 (${r.status})`);
      const body = (await r.json()) as { runs?: typeof runList };
      setRunList(body.runs || []);
    } catch (e) {
      setListErr(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    if (tab === "runs") void loadRunList();
  }, [tab, loadRunList]);

  const queryRun = useCallback(async () => {
    const id = runInput.trim();
    if (!id) return;
    setQuerying(true);
    setQueryError("");
    try {
      // GET /api/runs/{run_id} 仅凭会话 Cookie 鉴权（见 backend runs.py）；
      // apiGet 附带的 X-CSRF-Token 头对 GET 无影响。跨用户与不存在统一 404。
      const run = await apiGet<RunView>(
        `/api/runs/${encodeURIComponent(id)}`,
        me?.csrf_token || ""
      );
      setRuns((prev) => [run, ...prev.filter((r) => r.run_id !== run.run_id)].slice(0, 20));
      setSelectedId(run.run_id);
      setShowRaw(false);
    } catch (e) {
      setQueryError(e instanceof Error ? e.message : String(e));
    } finally {
      setQuerying(false);
    }
  }, [runInput, me]);

  const loadHealth = useCallback(async () => {
    setHealthLoading(true);
    setHealthError("");
    try {
      const l = await fetchHealthLive();
      setLive(l.status);
      const r = await fetchHealthReady();
      setReadyState(r);
    } catch (e) {
      setHealthError(String(e));
    } finally {
      setHealthLoading(false);
    }
  }, []);

  const selected = runs.find((r) => r.run_id === selectedId) || null;

  return (
    <div>
      <div className="page-head">
        <h2>运行与权限</h2>
        <p className="page-sub">排障阅读与权限管理分别授权</p>
      </div>

      <div className="tabs">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            className={`tab${t.id === tab ? " tab-active" : ""}`}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "minmax(0, 1fr) 300px",
          gap: 16,
          alignItems: "start",
        }}
      >
        <div style={{ minWidth: 0 }}>
      {tab === "runs" ? (
        <div className="cols-list-detail">
          <div className="panel" style={{ marginBottom: 0 }}>
            <h3 style={{ marginTop: 0 }}>运行查询</h3>
            <p className="hint">
              {"按运行ID查看任务执行过程；仅本人发起的任务可见，记录不跨会话保留。"}
            </p>
            <div className="form-row">
              <input
                aria-label="运行ID"
                value={runInput}
                placeholder="输入运行ID查询"
                style={{ width: 190 }}
                onChange={(ev) => setRunInput(ev.target.value)}
                onKeyDown={(ev) => {
                  if (ev.key === "Enter") void queryRun();
                }}
              />
              <button
                type="button"
                onClick={() => void queryRun()}
                disabled={querying || !runInput.trim() || !me}
                title={!me ? "请先登录" : undefined}
              >
                {querying ? "查询中…" : "查询"}
              </button>
            </div>
            {queryError ? (
              <p className="note" role="alert">
                {queryError}
              </p>
            ) : null}
            {runs.length === 0 && runList.length === 0 ? (
              <div className="state-empty" style={{ marginTop: 10 }}>
                暂无运行记录；任务发起后可按运行ID查看
              </div>
            ) : runList.length ? (
              <ul className="pick-list" style={{ marginTop: 10 }}>
                {runList.map((r) => (
                  <li key={r.run_id}>
                    <button
                      type="button"
                      className={`pick-item${r.run_id === selectedId ? " pick-active" : ""}`}
                      onClick={() => {
                        // 点击列表项即回填并查询详情
                        setRunInput(r.run_id);
                        void (async () => {
                          try {
                            const detail = await apiGet<RunView>(
                              `/api/runs/${encodeURIComponent(r.run_id)}`,
                              me?.csrf_token || ""
                            );
                            setRuns((prev) => [
                              detail,
                              ...prev.filter((x) => x.run_id !== detail.run_id),
                            ]);
                            setSelectedId(detail.run_id);
                            setShowRaw(false);
                          } catch (e) {
                            setQueryError(e instanceof Error ? e.message : String(e));
                          }
                        })();
                      }}
                    >
                      <span className="pick-title" style={{ fontSize: 13 }}>
                        {r.current_action || r.run_id.slice(0, 8)}
                      </span>
                      <span className="pick-meta">
                        <StateBadge state={r.state} /> {workspaceZh(r.workspace)}
                        {r.created_at ? ` · ${r.created_at}` : ""}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <ul className="pick-list" style={{ marginTop: 10 }}>
                {runs.map((r) => (
                  <li key={r.run_id}>
                    <button
                      type="button"
                      className={`pick-item${r.run_id === selectedId ? " pick-active" : ""}`}
                      onClick={() => {
                        setSelectedId(r.run_id);
                        setShowRaw(false);
                      }}
                    >
                      <span className="pick-title" style={monoStyle}>
                        {r.run_id}
                      </span>
                      <span className="pick-meta">
                        <StateBadge state={r.state} /> {workspaceZh(r.workspace)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="panel" style={{ marginBottom: 0 }}>
            {selected ? (
              <div>
                <div
                  style={{
                    display: "flex",
                    gap: 8,
                    alignItems: "center",
                    justifyContent: "space-between",
                    flexWrap: "wrap",
                    marginBottom: 8,
                  }}
                >
                  <h3 style={{ margin: 0 }}>运行详情</h3>
                  <StateBadge state={selected.state} />
                </div>
                <dl className="kv">
                  <dt>运行ID</dt>
                  <dd style={{ ...monoStyle, wordBreak: "break-all" }}>{selected.run_id}</dd>
                  <dt>工作区</dt>
                  <dd>{workspaceZh(selected.workspace)}</dd>
                  <dt>执行轨迹</dt>
                  <dd>
                    {selected.current_action || "无进行中步骤"}
                    <span className="hint" style={{ marginLeft: 8 }}>
                      工具观察摘要，非模型思考过程。
                    </span>
                  </dd>
                  <dt>trace_id</dt>
                  <dd style={monoStyle}>{selected.trace_id}</dd>
                  {selected.thread_id ? (
                    <>
                      <dt>thread_id</dt>
                      <dd style={monoStyle}>{selected.thread_id}</dd>
                    </>
                  ) : null}
                  <dt>revision</dt>
                  <dd>{selected.revision}</dd>
                  {selected.result_id ? (
                    <>
                      <dt>result_id</dt>
                      <dd style={monoStyle}>{selected.result_id}</dd>
                    </>
                  ) : null}
                  {selected.release_id ? (
                    <>
                      <dt>release_id</dt>
                      <dd style={monoStyle}>{selected.release_id}</dd>
                    </>
                  ) : null}
                </dl>

                <h5 style={{ marginTop: 14 }}>预算与计数</h5>
                <table>
                  <thead>
                    <tr>
                      <th>项目</th>
                      <th>数值</th>
                    </tr>
                  </thead>
                  <tbody>
                    {["模型请求", "工具调用", "实际SQL", "缓存命中"].map((k) => (
                      <tr key={k}>
                        <td>{k}</td>
                        <td className="muted">—</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="hint" style={{ marginTop: 6 }}>
                  示例计数仅为布局演示，非实测。
                </p>

                <details style={{ marginTop: 10 }}>
                  <summary style={{ cursor: "pointer", fontSize: 13 }}>脱敏SQL（只读）</summary>
                  <div className="muted" style={{ padding: "8px 0" }}>
                    按授权范围隐藏。
                  </div>
                </details>
                <details style={{ marginTop: 6 }}>
                  <summary style={{ cursor: "pointer", fontSize: 13 }}>
                    上下文清单（按授权查看）
                  </summary>
                  <div className="muted" style={{ padding: "8px 0" }}>
                    按授权范围隐藏。
                  </div>
                </details>

                <div style={{ display: "flex", gap: 8, marginTop: 12, alignItems: "center" }}>
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => setShowRaw((v) => !v)}
                  >
                    {showRaw ? "收起原始记录" : "查看运行详情"}
                  </button>
                  <span className="hint">仅展示查询到的运行记录；不提供重新运行。</span>
                </div>
                {showRaw ? (
                  <pre
                    style={{
                      marginTop: 10,
                      background: "#fbfcfa",
                      border: "1px solid var(--border)",
                      borderRadius: 6,
                      padding: 10,
                      fontSize: 12,
                      overflowX: "auto",
                    }}
                  >
                    {JSON.stringify(selected, null, 2)}
                  </pre>
                ) : null}
              </div>
            ) : (
              <div className="state-empty">左侧选择运行后查看详情。</div>
            )}
          </div>
        </div>
      ) : null}

      {tab === "resources" ? (
        <div className="panel">
          <h3 style={{ marginTop: 0 }}>资源与错误</h3>
          <p className="muted">读取 /health/live 与 /health/ready；依赖缺失时 ready 返回 503 并列出明细。</p>
          <button type="button" onClick={() => void loadHealth()} disabled={healthLoading}>
            {healthLoading ? "检测中…" : "检测健康"}
          </button>
          {healthError ? (
            <p className="note" role="alert">
              {healthError}
            </p>
          ) : null}
          {live ? (
            <div style={{ marginTop: 12 }}>
              <p>
                <strong>live</strong>：<span className="muted">{live}</span>
              </p>
              {readyState ? (
                <>
                  <p>
                    <strong>ready</strong>：
                    <span className="muted">{readyState.status}</span>
                    {readyState.missing.length > 0
                      ? ` · 缺失：${readyState.missing.join(", ")}`
                      : ""}
                  </p>
                  <table>
                    <thead>
                      <tr>
                        <th>依赖</th>
                        <th>状态</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries(readyState.dependencies).map(([k, v]) => (
                        <tr key={k}>
                          <td>{k}</td>
                          <td>{v ? "ok" : "missing"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              ) : null}
            </div>
          ) : null}
          <p className="note note-info" style={{ marginTop: 12 }}>
            可用结果与错误ID分开：结果以 result_id 指向已发布数据，错误以 trace_id
            检索日志，二者不混用。
          </p>
        </div>
      ) : null}

      {tab === "account" ? (
        !ready ? (
          <div className="state-loading">
            <span className="dot" />
            加载账号信息中…
          </div>
        ) : !me ? (
          <p className="note">未登录：请先登录后查看账号与范围。</p>
        ) : (
          <div className="cols-2">
            <div className="panel" style={{ marginBottom: 0 }}>
              <h3 style={{ marginTop: 0 }}>当前账号</h3>
              <dl className="kv">
                <dt>user_id</dt>
                <dd>
                  <code style={{ fontSize: 12.5 }}>{me.user_id}</code>
                </dd>
                <dt>能力 capabilities</dt>
                <dd>
                  {me.capabilities?.length ? (
                    me.capabilities.map((c) => (
                      <span key={c} className="badge badge-hit" style={{ marginRight: 6 }}>
                        {c}
                      </span>
                    ))
                  ) : (
                    <span className="muted">—</span>
                  )}
                </dd>
                <dt>数据范围 data_scopes</dt>
                <dd>
                  {me.data_scopes?.length ? (
                    me.data_scopes.map((s) => (
                      <code key={s} style={{ fontSize: 12, marginRight: 8 }}>
                        {s}
                      </code>
                    ))
                  ) : (
                    <span className="muted">—</span>
                  )}
                </dd>
                <dt>文档范围 doc_scopes</dt>
                <dd>
                  {me.doc_scopes?.length ? (
                    me.doc_scopes.map((s) => (
                      <code key={s} style={{ fontSize: 12, marginRight: 8 }}>
                        {s}
                      </code>
                    ))
                  ) : (
                    <span className="muted">—</span>
                  )}
                </dd>
              </dl>
            </div>
            <div className="panel" style={{ marginBottom: 0 }}>
              <h3 style={{ marginTop: 0 }}>权限管理</h3>
              <div className="form-row">
                <label>编辑权限</label>
                <span className="badge badge-warn">未授予</span>
                <button type="button" disabled title="需要权限管理能力（示例布局）">
                  编辑权限
                </button>
              </div>
              <p className="note note-info">密钥仅显示配置状态，不回显密钥值。</p>
              <p style={{ marginBottom: 0 }}>
                <span className="badge badge-danger">越权请求已拒绝（状态示例）</span>
              </p>
            </div>
          </div>
        )
      ) : null}
        </div>

        {/* 右列：排障范围/当前能力/权限管理/安全与合规（图12 常驻） */}
        <div>
          <div className="panel">
            <h3 style={{ marginTop: 0 }}>当前排障范围</h3>
            <dl className="kv">
              <dt>数据范围</dt>
              <dd>
                {me?.data_scopes?.length ? (
                  me.data_scopes.map((sc) => (
                    <code key={sc} style={{ fontSize: 12, marginRight: 8 }}>
                      {sc}
                    </code>
                  ))
                ) : (
                  <span className="muted">—</span>
                )}
              </dd>
            </dl>
          </div>
          <div className="panel">
            <h3 style={{ marginTop: 0 }}>当前能力</h3>
            {me?.capabilities?.length ? (
              me.capabilities.map((c) => (
                <span key={c} className="badge badge-hit" style={{ marginRight: 6 }}>
                  {c}
                </span>
              ))
            ) : (
              <span className="muted">—</span>
            )}
            <p className="hint" style={{ margin: "8px 0 0" }}>
              排障阅读与权限管理分别授权；以上能力由服务器签发。
            </p>
          </div>
          <div className="panel">
            <h3 style={{ marginTop: 0 }}>权限管理</h3>
            <div className="form-row">
              <label>编辑权限</label>
              <span className="badge badge-warn">未授予</span>
              <button type="button" disabled title="权限管理接口接入后启用">
                编辑权限
              </button>
            </div>
          </div>
          <div className="panel" style={{ marginBottom: 0 }}>
            <h3 style={{ marginTop: 0 }}>安全与合规</h3>
            <p className="note note-info" style={{ marginTop: 0 }}>
              密钥仅显示配置状态，不回显密钥值。
            </p>
            <span className="badge badge-danger">越权请求已拒绝（状态示例）</span>
          </div>
        </div>
      </div>
    </div>
  );
}
