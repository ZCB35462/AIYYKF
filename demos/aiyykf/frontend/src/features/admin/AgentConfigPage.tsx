import React, { useCallback, useEffect, useState } from "react";
import {
  apiGet,
  apiPost,
  apiPut,
  ApiError,
  type PurposeSaveResult,
  type SettingsWithPurposes,
} from "./api";

type FieldSources = Record<string, string>;

type ModelView = {
  mode: string;
  model: string;
  base_url: string;
  api_key_set: boolean;
  api_key_masked: string;
  sources: FieldSources;
};

type EmbeddingView = {
  provider: string;
  base_url: string;
  model: string;
  api_key_set: boolean;
  api_key_masked: string;
  effective_profile: string;
  production_quality: boolean;
  sources: FieldSources;
};

type SettingsView = { model: ModelView; embedding: EmbeddingView };

type TestResult = Record<string, unknown> & { ok?: boolean };

type AgentId = "analysis" | "knowledge";
// --- M2-O04：Prompt 运营视图（纯函数，便于单测） -------------------------

export function redactPromptText(text: string): string {
  // 脱敏预览：密钥类内容掩码（与服务端 redact_preview 同一口径）
  return (text || "").replace(
    /(sk-[A-Za-z0-9_-]{6,}|(api[_-]?key|password|token|secret)\s*[=:]\s*\S+)/gi,
    "***"
  );
}

export type PromptOpsData = {
  active: { revision: number; candidate_hash: string } | null;
  gate: { state: string; blocking_reasons: string[] } | null;
  compare: { case_id: string; changed: boolean; current_hash: string; candidate_hash: string }[];
  loading: boolean;
  error: string;
};

export function buildPromptOpsView(data: PromptOpsData): {
  kind: "loading" | "error" | "ready";
  activeLine: string;
  gateText: string;
  gateTone: "hit" | "warn" | "neutral";
  rows: { case_id: string; diffText: string }[];
} {
  if (data.loading) {
    return { kind: "loading", activeLine: "", gateText: "", gateTone: "neutral", rows: [] };
  }
  if (data.error) {
    return { kind: "error", activeLine: "", gateText: "", gateTone: "neutral", rows: [] };
  }
  const activeLine = data.active
    ? `rev ${data.active.revision} · ${data.active.candidate_hash.slice(0, 12)}…`
    : "未发布（无活动 Prompt 版本）";
  const gate = data.gate;
  const gateText =
    gate == null
      ? "未验证（unknown）"
      : gate.state === "validated"
        ? "验证通过（可发布）"
        : gate.state === "failed"
          ? `验证阻断：${gate.blocking_reasons.join("；") || "见服务端报告"}`
          : "待验证";
  const gateTone: "hit" | "warn" | "neutral" =
    gate == null ? "neutral" : gate.state === "validated" ? "hit" : "warn";
  return {
    kind: "ready",
    activeLine,
    gateText,
    gateTone,
    rows: data.compare.map((r) => ({
      case_id: r.case_id,
      diffText: r.changed
        ? `差异可查（${r.current_hash} → ${r.candidate_hash}）`
        : `一致（${r.current_hash}）`,
    })),
  };
}

// --- P6-B：模型用途（chat/embedding/rerank/judge）视图（纯函数） ---------

export const PURPOSE_ORDER = ["chat", "embedding", "rerank", "judge"] as const;

export const PURPOSE_LABELS: Record<string, string> = {
  chat: "对话",
  embedding: "向量",
  rerank: "重排",
  judge: "评测裁判",
};

export type PurposeRowView = {
  key: string;
  label: string;
  configured: boolean;
  statusText: string;
  model: string;
  baseUrl: string;
  /** 密钥只出「已配置 · 不回显 / 未配置」—— 明文/掩码永不进视图 */
  keyState: string;
  fingerprint: string;
};

/** purposes → 四组行视图：未知用途不出现；密钥永不显示。 */
export function buildPurposeRows(purposes: unknown): PurposeRowView[] {
  const map =
    purposes && typeof purposes === "object"
      ? (purposes as Record<string, Record<string, unknown>>)
      : {};
  return PURPOSE_ORDER.filter((k) => map[k] && typeof map[k] === "object").map(
    (k) => {
      const p = map[k];
      const configured = Boolean(p.configured);
      return {
        key: k,
        label: PURPOSE_LABELS[k] || k,
        configured,
        statusText: configured ? String(p.status || "已配置") : "NOT CONFIGURED",
        model: String(p.model || "—"),
        baseUrl: String(p.base_url || "(默认端点)"),
        keyState: p.api_key_set ? "已配置 · 不回显" : "未配置",
        fingerprint: String(p.fingerprint || "—"),
      };
    }
  );
}

/** 保存响应 → 警告行（embedding 保存携带「需重建索引」类警告）。 */
export function purposeSaveWarnings(result: unknown): string[] {
  const w =
    result && typeof result === "object"
      ? (result as { warnings?: unknown }).warnings
      : undefined;
  return Array.isArray(w) ? w.filter((x): x is string => typeof x === "string") : [];
}

/** 保存提示：有警告 → 明确「需重建索引」；无警告 → 空串。 */
export function purposeSaveNotice(warnings: string[]): string {
  return warnings.length ? "需重建索引：" + warnings.join("；") : "";
}

type TabId = "basic" | "prompt" | "data" | "context" | "budget";
type RetrievalMode = "E0" | "E1" | "E2" | "E3";

const AGENTS: { id: AgentId; name: string; meta: string }[] = [
  { id: "analysis", name: "经营分析Agent", meta: "当前v1.2 · 草案v1.3" },
  { id: "knowledge", name: "制度办理Agent", meta: "当前v1.1" },
];

const TABS: { id: TabId; label: string }[] = [
  { id: "basic", label: "基本与模型" },
  { id: "prompt", label: "提示词与工具" },
  { id: "data", label: "数据与知识" },
  { id: "context", label: "上下文与记忆" },
  { id: "budget", label: "预算与失败" },
];

// 制度办理Agent 的检索候选即「数据与知识」内容，因此默认落在该 tab。
const DEFAULT_TAB: Record<AgentId, TabId> = { analysis: "basic", knowledge: "data" };

// 仅服务器已注册工具的只读展示（示例布局，随资产目录维护）。
const TOOLS: Record<AgentId, string[]> = {
  analysis: ["指标目录", "受控查数", "期间比较", "来源摘要"],
  knowledge: ["制度检索", "段落引用", "父段补读"],
};

const PROMPT_REF: Record<AgentId, string> = {
  analysis: "metrics prompt v1",
  knowledge: "policy prompt v1",
};

const RETRIEVAL_MODES: { id: RetrievalMode; label: string }[] = [
  { id: "E0", label: "E0 BM25" },
  { id: "E1", label: "E1 向量" },
  { id: "E2", label: "E2 融合" },
  { id: "E3", label: "E3 重排" },
];

const monoStyle = { fontFamily: "Consolas, monospace", fontSize: 12.5 } as const;

function hashText(text: string): string {
  let h = 5381;
  for (let i = 0; i < text.length; i += 1) {
    h = ((h << 5) + h + text.charCodeAt(i)) | 0;
  }
  return (h >>> 0).toString(16).padStart(8, "0");
}

/** M2-O04：Prompt 运营面板 —— 活动/候选/门禁/对照（真实发布链 + 诚实未知）。 */
function PromptOpsPanel({ csrf }: { csrf: string }) {
  const [data, setData] = useState<PromptOpsData>({
    active: null,
    gate: null,
    compare: [],
    loading: true,
    error: "",
  });
  const [currentText, setCurrentText] = useState("");
  const [candidateText, setCandidateText] = useState("");

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const rel = await apiGet<{
          releases: { revision: number; candidate_hash: string; state: string }[];
        }>("/api/admin/config/releases", csrf);
        const active = rel.releases.find((r) => r.state === "active") || null;
        let gate: PromptOpsData["gate"] = null;
        if (active) {
          try {
            const v = await apiGet<{
              validations: { gate_result: string; job_state: string; safe_error?: string | null }[];
            }>(
              `/api/admin/evaluations/validations/${encodeURIComponent(active.candidate_hash)}`,
              csrf
            );
            const pass = v.validations.some(
              (x) => x.gate_result === "pass" && x.job_state === "succeeded"
            );
            const failed = v.validations.some((x) => x.gate_result === "fail");
            gate = {
              state: pass ? "validated" : failed ? "failed" : "pending",
              blocking_reasons: v.validations
                .filter((x) => x.gate_result === "fail")
                .map((x) => x.safe_error || "存在未通过用例"),
            };
          } catch {
            gate = null; // 查不到就如实 unknown
          }
        }
        if (alive) {
          setData({
            active: active
              ? { revision: active.revision, candidate_hash: active.candidate_hash }
              : null,
            gate,
            compare: [],
            loading: false,
            error: "",
          });
        }
      } catch (e) {
        if (alive) {
          setData((d) => ({
            ...d,
            loading: false,
            error: e instanceof ApiError ? e.message : String(e),
          }));
        }
      }
    })();
    return () => {
      alive = false;
    };
  }, [csrf]);

  const compareRows =
    currentText || candidateText
      ? [
          {
            case_id: "本地对照（同题）",
            changed: hashText(currentText) !== hashText(candidateText),
            current_hash: hashText(currentText),
            candidate_hash: hashText(candidateText),
          },
        ]
      : [];
  const view = buildPromptOpsView({ ...data, compare: compareRows });

  return (
    <div className="panel" style={{ marginBottom: 0 }}>
      <h3 style={{ marginTop: 0 }}>Prompt 运营</h3>
      {view.kind === "loading" ? (
        <div className="state-loading">
          <span className="dot" />
          正在加载发布链状态…
        </div>
      ) : null}
      {view.kind === "error" ? (
        <p className="note" role="alert">
          加载失败：{data.error}
        </p>
      ) : null}
      {view.kind === "ready" ? (
        <>
          <dl className="kv">
            <dt>活动模板</dt>
            <dd>{view.activeLine}</dd>
            <dt>确定性门禁</dt>
            <dd>
              <span className={`badge badge-${view.gateTone === "hit" ? "hit" : view.gateTone === "warn" ? "warn" : "neutral"}`}>
                {view.gateText}
              </span>
            </dd>
          </dl>
          <div className="form-row">
            <label>当前渲染（脱敏）</label>
            <textarea
              aria-label="当前渲染预览"
              value={redactPromptText(currentText)}
              onChange={(e) => setCurrentText(e.target.value)}
              rows={3}
              style={{ width: "100%" }}
            />
          </div>
          <div className="form-row">
            <label>候选渲染（脱敏）</label>
            <textarea
              aria-label="候选渲染预览"
              value={redactPromptText(candidateText)}
              onChange={(e) => setCandidateText(e.target.value)}
              rows={3}
              style={{ width: "100%" }}
            />
          </div>
          {view.rows.length ? (
            <table style={{ marginTop: 8 }}>
              <thead>
                <tr>
                  <th>用例</th>
                  <th>对照结果</th>
                </tr>
              </thead>
              <tbody>
                {view.rows.map((r) => (
                  <tr key={r.case_id}>
                    <td>{r.case_id}</td>
                    <td>{r.diffText}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
          <p className="hint" style={{ margin: "8px 0 0" }}>
            本地对照仅参考（哈希为前端指纹）；服务端同题对照/评测门禁以 API 报告为准。
            候选保存≠生效，失败发布不替换现行，回滚按发布链恢复。
          </p>
        </>
      ) : null}
    </div>
  );
}

// --- P6-B：模型用途区（读 settings.purposes；PUT purposes） ---------------

export function PurposePanel({ csrf }: { csrf: string }) {
  const [rows, setRows] = useState<PurposeRowView[]>([]);
  const [drafts, setDrafts] = useState<
    Record<string, { model: string; base_url: string }>
  >({});
  const [warnings, setWarnings] = useState<string[]>([]);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [info, setInfo] = useState("");

  const load = useCallback(async () => {
    if (!csrf) return;
    setErr("");
    try {
      const body = await apiGet<SettingsWithPurposes>("/api/admin/settings", csrf);
      const built = buildPurposeRows(body?.purposes);
      setRows(built);
      setDrafts(
        Object.fromEntries(
          built.map((r) => [
            r.key,
            {
              model: r.model === "—" ? "" : r.model,
              base_url: r.baseUrl === "(默认端点)" ? "" : r.baseUrl,
            },
          ])
        )
      );
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : String(e));
    }
  }, [csrf]);

  useEffect(() => {
    if (csrf) void load();
  }, [csrf, load]);

  const onSave = useCallback(
    async (key: string) => {
      setErr("");
      setInfo("");
      setWarnings([]);
      setBusy(key);
      try {
        const d = drafts[key] || { model: "", base_url: "" };
        const result = await apiPut<PurposeSaveResult>("/api/admin/settings", csrf, {
          purposes: {
            [key]: { model: d.model.trim(), base_url: d.base_url.trim() },
          },
        });
        setWarnings(purposeSaveWarnings(result));
        setInfo("已保存模型用途：" + (PURPOSE_LABELS[key] || key));
        await load();
      } catch (e) {
        setErr(e instanceof ApiError ? e.message : String(e));
      } finally {
        setBusy("");
      }
    },
    [csrf, drafts, load]
  );

  const notice = purposeSaveNotice(warnings);

  return (
    <div className="panel" style={{ marginTop: 16 }}>
      <h3 style={{ marginTop: 0 }}>模型用途</h3>
      <p className="hint" style={{ margin: "0 0 8px" }}>
        四类用途各自独立配置（chat / embedding / rerank / judge）；
        密钥只显示「已配置/未配置」，永不回显明文。
      </p>
      {err ? (
        <p className="note" role="alert">
          {err}
        </p>
      ) : null}
      {info ? (
        <p className="note note-info" role="status">
          {info}
        </p>
      ) : null}
      {notice ? (
        <p className="note" role="alert" style={{ color: "#8a5a00" }}>
          ⚠ {notice}
        </p>
      ) : null}
      {rows.map((r) => (
        <div className="form-row" key={r.key}>
          <label>{r.label}</label>
          <span className={r.configured ? "badge badge-hit" : "badge badge-warn"}>
            {r.statusText}
          </span>
          <input
            aria-label={r.label + "模型"}
            value={drafts[r.key]?.model ?? ""}
            onChange={(ev) =>
              setDrafts((m) => ({
                ...m,
                [r.key]: { ...(m[r.key] || { model: "", base_url: "" }), model: ev.target.value },
              }))
            }
            placeholder={r.model}
            style={{ width: 170 }}
          />
          <input
            aria-label={r.label + "端点"}
            value={drafts[r.key]?.base_url ?? ""}
            onChange={(ev) =>
              setDrafts((m) => ({
                ...m,
                [r.key]: {
                  ...(m[r.key] || { model: "", base_url: "" }),
                  base_url: ev.target.value,
                },
              }))
            }
            placeholder="base_url（空=默认端点）"
            style={{ width: 190 }}
          />
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void onSave(r.key)}
            disabled={!csrf || busy !== ""}
          >
            {busy === r.key ? "保存中…" : "保存"}
          </button>
          <span className="hint">
            密钥{r.keyState} · 指纹
            <code style={{ fontSize: 11 }}>{r.fingerprint}</code>
          </span>
        </div>
      ))}
      {!rows.length && !err ? (
        <p className="muted" style={{ margin: 0 }}>
          暂无模型用途配置（或当前账号无权读取）。
        </p>
      ) : null}
    </div>
  );
}

export function AgentConfigPage({ csrf, user }: { csrf: string; user: string }) {
  const [agent, setAgent] = useState<AgentId>("analysis");
  const [tab, setTab] = useState<TabId>("basic");

  const [view, setView] = useState<SettingsView | null>(null);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  // null = 未编辑，显示真实配置值。
  const [modelInput, setModelInput] = useState<string | null>(null);
  const [mTest, setMTest] = useState<TestResult | null>(null);
  const [eTest, setETest] = useState<TestResult | null>(null);
  const [testing, setTesting] = useState<"" | "model" | "embedding">("");

  const [retrieval, setRetrieval] = useState<RetrievalMode>("E2");
  // 检索效果沙盒（图13）：真实调用 /api/knowledge/ask
  const [sandboxQ, setSandboxQ] = useState("差旅报销缺材料怎么办？");
  const [sandboxBusy, setSandboxBusy] = useState(false);
  const [sandboxRes, setSandboxRes] = useState<{
    mode: string;
    answer: string;
    citations: { doc_id: string; title: string; version?: string }[];
    retrieved: { doc_id: string; score?: number; profile_id?: string }[];
  } | null>(null);
  const [sandboxErr, setSandboxErr] = useState("");

  const onRunSandbox = useCallback(async () => {
    setSandboxErr("");
    setSandboxBusy(true);
    try {
      const body = await apiPost<{
        mode: string;
        answer: string;
        citations: { doc_id: string; title: string; version?: string }[];
        retrieved: { doc_id: string; score?: number; profile_id?: string }[];
      }>("/api/knowledge/ask", csrf, {
        question: sandboxQ.trim(),
        use_real_model: true,
      });
      setSandboxRes(body);
    } catch (e) {
      setSandboxErr(e instanceof ApiError ? e.message : String(e));
    } finally {
      setSandboxBusy(false);
    }
  }, [csrf, sandboxQ]);
  const [evidenceBudget, setEvidenceBudget] = useState("8192");
  const [parentRead, setParentRead] = useState(false);
  const [memoryOn, setMemoryOn] = useState(true);
  const [budget, setBudget] = useState("8192");
  const [failPolicy, setFailPolicy] = useState<"report" | "clarify">("report");

  const agentName = AGENTS.find((a) => a.id === agent)?.name || "";

  const load = useCallback(async () => {
    if (!csrf) {
      setInfo("当前会话未登录：显示示例布局，配置操作需登录。");
      return;
    }
    setLoading(true);
    setError("");
    try {
      setView(await apiGet<SettingsView>("/api/admin/settings", csrf));
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) {
        // 无发布配置能力：页面保持只读展示，不挂"无权访问"横幅
        setInfo("当前账号无「发布配置」能力：以下为继承的共享基础（只读）。");
      } else {
        setError(String(e));
      }
    } finally {
      setLoading(false);
    }
  }, [csrf]);

  useEffect(() => {
    if (csrf) void load();
    else setInfo("当前会话未登录：显示示例布局，配置操作需登录。");
  }, [csrf, load]);

  const catchErr = (e: unknown) => {
    if (e instanceof ApiError && e.status === 403) setError("无权访问");
    else setError(String(e));
  };

  const modelValue = modelInput ?? view?.model?.model ?? "";

  const onTestModel = useCallback(async () => {
    setError("");
    setTesting("model");
    setMTest(null);
    try {
      // 未填的字段不发送 —— 探测按当前生效配置 + 输入框中的模型名合并。
      const payload: Record<string, string> = {};
      if (modelValue.trim()) payload.model = modelValue.trim();
      setMTest(await apiPost<TestResult>("/api/admin/settings/model/test", csrf, payload));
    } catch (e) {
      catchErr(e);
    } finally {
      setTesting("");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [csrf, modelValue]);

  const onTestEmbedding = useCallback(async () => {
    setError("");
    setTesting("embedding");
    setETest(null);
    try {
      // 按当前生效的 embedding 配置探测，不携带覆盖值。
      setETest(await apiPost<TestResult>("/api/admin/settings/embedding/test", csrf, {}));
    } catch (e) {
      catchErr(e);
    } finally {
      setTesting("");
    }
  }, [csrf]);

  const onSaveDraft = useCallback(async () => {
    setError("");
    setInfo("");
    const m = modelValue.trim();
    if (!view?.model || !m || m === view.model.model) {
      setInfo("没有可保存的修改：请求模型与当前生效配置一致。");
      return;
    }
    setSaving(true);
    try {
      await apiPut("/api/admin/settings", csrf, { model: { model: m } });
      setInfo("已保存为草案配置");
      setModelInput(null);
      setMTest(null);
      await load();
    } catch (e) {
      catchErr(e);
    } finally {
      setSaving(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [csrf, modelValue, view, load]);

  const onSaveCandidate = () => {
    // 检索候选无独立的保存 API：如实说明，不虚构保存成功。
    setInfo("未产生可保存的变更：检索候选在资产构建与同题评测通过后由发布流程写入。");
  };

  const selectAgent = (id: AgentId) => {
    setAgent(id);
    setTab(DEFAULT_TAB[id]);
  };

  const embeddingProfile = view?.embedding?.effective_profile || "embed-zh-demo";

  return (
    <div>
      <div className="page-head">
        <h2>Agent配置</h2>
        <p className="page-sub">共享基础＋两个独立场景档；候选验证后生效</p>
      </div>

      <div className="cols-list-detail">
        <div>
          <ul className="pick-list">
            {AGENTS.map((a) => (
              <li key={a.id}>
                <button
                  type="button"
                  className={`pick-item${a.id === agent ? " pick-active" : ""}`}
                  onClick={() => selectAgent(a.id)}
                >
                  <span className="pick-title">{a.name}</span>
                  <span className="pick-meta">{a.meta}</span>
                </button>
              </li>
            ))}
          </ul>
          <p className="hint" style={{ marginTop: 6 }}>
            左侧为两个独立场景档；共享基础（连接/模型）来自连接与密钥配置。
          </p>
        </div>

        <div style={{ minWidth: 0 }}>
          {loading ? (
            <div className="state-loading">
              <span className="dot" />
              加载设置中…
            </div>
          ) : null}
          {error ? (
            <p className="note" role="alert">
              {error}
            </p>
          ) : null}
          {info ? (
            <p className="note note-info" role="status">
              {info}
            </p>
          ) : null}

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

          {tab === "basic" ? (
            <div className="cols-2">
              <div>
                <div className="panel">
                  <h3 style={{ marginTop: 0 }}>基本与模型 · {agentName}</h3>
                  <div className="form-row">
                    <label>场景名称</label>
                    <span>{agentName}</span>
                    <span className="hint">只读</span>
                  </div>
                  <div className="form-row">
                    <label>连接引用</label>
                    <code style={monoStyle}>
                      {view?.model ? view.model.base_url || "(默认端点)" : "—"}
                    </code>
                    <span className="hint">
                      密钥{view?.model?.api_key_set ? "已配置 · 不回显" : "未配置"}（模式：
                      {view?.model?.mode || "—"}）
                    </span>
                  </div>
                  <div className="form-row">
                    <label>请求模型</label>
                    <input
                      aria-label="请求模型"
                      value={modelValue}
                      onChange={(ev) => setModelInput(ev.target.value)}
                      placeholder={view?.model?.model || "model"}
                      style={{ width: 220 }}
                    />
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => void onTestModel()}
                      disabled={!csrf || testing !== ""}
                    >
                      {testing === "model" ? "探测中…" : "探测能力"}
                    </button>
                    {mTest ? (
                      mTest.ok ? (
                        <span className="badge badge-hit">可用</span>
                      ) : (
                        <span className="badge badge-danger">不可用</span>
                      )
                    ) : null}
                  </div>
                  {mTest ? (
                    <p className="hint" style={{ margin: "2px 0 10px" }}>
                      模式 {String(mTest.mode)} · {String(mTest.model)}
                      {mTest.error ? ` · 错误：${String(mTest.error).slice(0, 140)}` : ""}
                    </p>
                  ) : null}
                  <div className="form-row">
                    <label>工具调用能力</label>
                    <span className="badge badge-warn">待验证</span>
                    <span className="hint">是否支持工具调用，以实际能力探测结果为准。</span>
                  </div>
                  <div className="form-row">
                    <label>共享字段来源</label>
                    <span className="badge badge-neutral">基础配置</span>
                    <span className="badge badge-neutral">场景覆盖</span>
                  </div>
                </div>

                <div className="panel">
                  <h5>允许工具</h5>
                  <div className="form-row" style={{ marginBottom: 6 }}>
                    {TOOLS[agent].map((t) => (
                      <span key={t} className="badge badge-hit">
                        {t}
                      </span>
                    ))}
                  </div>
                  <p className="hint" style={{ margin: 0 }}>
                    仅服务器已注册工具。
                  </p>
                </div>

                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => void onSaveDraft()}
                    disabled={!csrf || !user || saving}
                  >
                    {saving ? "保存中…" : "保存草案"}
                  </button>
                  <button type="button" className="btn-ghost" disabled title="差异视图示例">
                    查看差异
                  </button>
                  <button type="button" disabled title="候选验证由评测与发布维护">
                    验证候选
                  </button>
                  <button type="button" disabled title="候选验证通过后才能激活">
                    激活
                  </button>
                  <span className="hint">评测门槛由评测与发布维护。</span>
                </div>
              </div>

              <div className="panel" style={{ marginBottom: 0 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <h3 style={{ margin: 0 }}>沙盒测试</h3>
                  <span className="badge badge-warn">候选尚未验证</span>
                </div>
                <div className="excerpt" style={{ marginTop: 10 }}>
                  问题：上月净收变化主要在哪个渠道？
                </div>
                <p className="hint" style={{ marginTop: 6, marginBottom: 0 }}>
                  范围：华东 · 示例数据
                </p>
                <div className="state-empty" style={{ marginTop: 10 }}>
                  尚未运行
                </div>
                <button
                  type="button"
                  disabled
                  title="候选验证通过前不发起真实模型调用，此处仅示例布局"
                  style={{ marginTop: 10, width: "100%" }}
                >
                  运行沙盒
                </button>
                <p className="hint" style={{ marginTop: 8, marginBottom: 0 }}>
                  沙盒结果不作为验证结论。
                </p>
              </div>
            </div>
          ) : null}

          {tab === "prompt" ? (
            <div style={{ display: "grid", gap: 16 }}>
              <div className="panel">
                <h3 style={{ marginTop: 0 }}>提示词与工具</h3>
                <div className="form-row">
                  <label>提示词引用</label>
                  <code style={monoStyle}>{PROMPT_REF[agent]}</code>
                  <span className="hint">只读 · 随资产版本发布</span>
                </div>
                <div className="form-row">
                  <label>允许工具</label>
                  {TOOLS[agent].map((t) => (
                    <label
                      key={t}
                      style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 13 }}
                    >
                      <input type="checkbox" checked disabled />
                      {t}
                    </label>
                  ))}
                </div>
              </div>
              <PromptOpsPanel csrf={csrf} />
            </div>
          ) : null}

          {tab === "data" ? (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "minmax(0, 1fr) 340px",
                gap: 16,
                alignItems: "start",
              }}
            >
              <div style={{ minWidth: 0 }}>
              <div className="panel">
                <div
                  style={{
                    display: "flex",
                    gap: 8,
                    alignItems: "center",
                    flexWrap: "wrap",
                    marginBottom: 10,
                  }}
                >
                  <h3 style={{ margin: 0 }}>{agentName} · 检索与上下文候选</h3>
                  <span className="badge badge-neutral">当前E2</span>
                  <span className="badge badge-warn">候选E3 · 尚未验证</span>
                </div>

                <div className="form-row">
                  <label>制度语料</label>
                  <span>制度语料-v2 · 九类制度</span>
                  <span className="hint">只读</span>
                </div>
                <div className="form-row">
                  <label>embedding profile</label>
                  <code style={monoStyle}>{embeddingProfile}</code>
                  <span className="badge badge-warn">待能力验证</span>
                  <button
                    type="button"
                    className="btn-ghost"
                    onClick={() => void onTestEmbedding()}
                    disabled={!csrf || testing !== ""}
                  >
                    {testing === "embedding" ? "探测中…" : "探测"}
                  </button>
                </div>
                {eTest ? (
                  <p style={{ margin: "2px 0 10px" }}>
                    {eTest.ok ? (
                      <span className="badge badge-hit">可用</span>
                    ) : (
                      <span className="badge badge-danger">不可用</span>
                    )}
                    <span className="hint" style={{ marginLeft: 8 }}>
                      ping {String(eTest.ping)} · {String(eTest.profile_id)}
                      {eTest.dim ? ` · dim=${String(eTest.dim)}` : ""}
                      {eTest.note ? ` · ${String(eTest.note).slice(0, 80)}` : ""}
                      {eTest.error ? ` · 错误：${String(eTest.error).slice(0, 140)}` : ""}
                    </span>
                  </p>
                ) : null}
                <div className="form-row">
                  <label>向量服务</label>
                  <span>Qdrant 本机 Server</span>
                  <span className="hint">只读</span>
                </div>
                <div className="form-row">
                  <label>索引代</label>
                  <span>候选新代</span>
                  <span className="badge badge-neutral">待构建</span>
                </div>

                <h5 style={{ marginTop: 14 }}>切块参数</h5>
                <table>
                  <thead>
                    <tr>
                      <th>方式</th>
                      <th>参数</th>
                      <th>标注</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>固定窗口</td>
                      <td>400 tokens / overlap 60</td>
                      <td>
                        <span className="badge badge-neutral">实验参数</span>
                      </td>
                    </tr>
                    <tr>
                      <td>结构切块</td>
                      <td>段落优先 · 长段上限 500 tokens</td>
                      <td>
                        <span className="badge badge-neutral">实验参数</span>
                      </td>
                    </tr>
                  </tbody>
                </table>

                <h5 style={{ marginTop: 14 }}>检索方式</h5>
                <div className="form-row">
                  <div className="mode-switch">
                    {RETRIEVAL_MODES.map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        className={`mode-btn${m.id === retrieval ? " mode-active" : ""}`}
                        onClick={() => setRetrieval(m.id)}
                      >
                        {m.label}
                        {m.id === "E3" ? (
                          <span className="badge badge-warn" style={{ marginLeft: 6 }}>
                            候选
                          </span>
                        ) : null}
                      </button>
                    ))}
                  </div>
                </div>
                <p className="hint" style={{ marginTop: 0 }}>
                  默认方式以同题实验决定。
                </p>

                <h5 style={{ marginTop: 14 }}>上下文</h5>
                <div className="form-row">
                  <label>证据预算上限</label>
                  <input
                    value={evidenceBudget}
                    onChange={(ev) => setEvidenceBudget(ev.target.value)}
                    style={{ width: 100 }}
                  />
                  <span className="hint">tokens · 受服务器限制</span>
                </div>
                <div className="form-row">
                  <label>父段补读</label>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 13 }}>
                    <input
                      type="checkbox"
                      checked={parentRead}
                      onChange={(ev) => setParentRead(ev.target.checked)}
                    />
                    授权父段补读
                  </label>
                </div>
                <div className="form-row">
                  <label>权限过滤</label>
                  <span className="badge badge-neutral">服务器绑定</span>
                  <span className="hint">按账号数据/文档范围强制过滤，不可在此编辑。</span>
                </div>

                <p className="note note-info">
                  过滤或top-k变化不一律重嵌入；embedding模型或切块变化需兼容索引。
                </p>
              </div>

              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <button type="button" className="btn-secondary" onClick={onSaveCandidate}>
                  保存候选
                </button>
                <button type="button" className="btn-ghost" disabled title="资产构建由服务器任务执行，此处仅展示候选状态">
                  准备资产
                </button>
                <button type="button" className="btn-ghost" disabled title="回归评测由评测与发布维护">
                  运行相关回归
                </button>
                <button type="button" disabled title="候选验证通过后才能激活">
                  激活
                </button>
              </div>
              </div>

              <div className="panel" style={{ marginBottom: 0 }}>
                <h3 style={{ marginTop: 0 }}>检索效果沙盒</h3>
                <p className="hint" style={{ marginTop: 0 }}>
                  按当前检索配置真实试跑；结果仅供观察，不作为验证结论。
                </p>
                <div className="form-row">
                  <input
                    style={{ flex: 1 }}
                    aria-label="沙盒问题"
                    value={sandboxQ}
                    onChange={(ev) => setSandboxQ(ev.target.value)}
                  />
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => void onRunSandbox()}
                    disabled={sandboxBusy || !csrf || !sandboxQ.trim()}
                  >
                    {sandboxBusy ? "检索中…" : "运行沙盒"}
                  </button>
                </div>
                {sandboxErr ? (
                  <p className="note" role="alert" style={{ marginTop: 8 }}>
                    {sandboxErr}
                  </p>
                ) : null}
                {sandboxRes ? (
                  <dl className="kv" style={{ marginTop: 10 }}>
                    <dt>召回候选</dt>
                    <dd>
                      {sandboxRes.retrieved.length} 条 ·{" "}
                      {sandboxRes.retrieved[0]?.profile_id || "—"}
                    </dd>
                    <dt>实际上下文</dt>
                    <dd>{sandboxRes.citations.length} 条引用进入回答</dd>
                    <dt>引用依据</dt>
                    <dd>
                      {sandboxRes.citations.length ? (
                        sandboxRes.citations.slice(0, 3).map((c) => (
                          <div key={c.doc_id} style={{ fontSize: 12.5 }}>
                            {c.title}（{c.doc_id}
                            {c.version ? ` v${c.version}` : ""}）
                          </div>
                        ))
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </dd>
                  </dl>
                ) : (
                  <div className="state-empty" style={{ marginTop: 10 }}>
                    尚未运行
                  </div>
                )}
              </div>
            </div>
          ) : null}

          {tab === "context" ? (
            <div className="panel">
              <h3 style={{ marginTop: 0 }}>上下文与记忆</h3>
              <div className="form-row">
                <label>跨会话共享记忆</label>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 13 }}>
                  <input
                    type="checkbox"
                    checked={memoryOn}
                    onChange={(ev) => setMemoryOn(ev.target.checked)}
                  />
                  {memoryOn ? "引用" : "停用"}
                </label>
                <span className="hint">不把会话纠正自动写入共享记忆。</span>
              </div>
              <p className="hint" style={{ margin: 0 }}>
                配置项由服务器注册，此处为示例布局。
              </p>
            </div>
          ) : null}

          {tab === "budget" ? (
            <div className="panel">
              <h3 style={{ marginTop: 0 }}>预算与失败</h3>
              <div className="form-row">
                <label>预算上限</label>
                <input
                  value={budget}
                  onChange={(ev) => setBudget(ev.target.value)}
                  style={{ width: 100 }}
                />
                <span className="hint">tokens / 次</span>
              </div>
              <div className="form-row">
                <label>失败策略</label>
                <select
                  value={failPolicy}
                  onChange={(ev) => setFailPolicy(ev.target.value === "clarify" ? "clarify" : "report")}
                >
                  <option value="report">如实返回失败</option>
                  <option value="clarify">请求澄清</option>
                </select>
              </div>
              <p className="hint" style={{ margin: 0 }}>
                配置项由服务器注册，此处为示例布局。
              </p>
            </div>
          ) : null}

          {/* P6-B：模型用途区（与场景档无关的共享配置，常驻展示） */}
          <PurposePanel csrf={csrf} />
        </div>
      </div>
    </div>
  );
}
