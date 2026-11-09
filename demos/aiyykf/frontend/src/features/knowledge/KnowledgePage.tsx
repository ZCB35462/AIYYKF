import React, { useCallback, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Badge, type BadgeTone } from "../../app/Badge";
import { useAuth } from "../../app/auth";
import { MarkdownText } from "../../app/MarkdownText";
import { EvidenceDrawer, type EvidenceSource } from "../../app/EvidenceDrawer";
import { VersionContextCard } from "./VersionContextCard";
import { KnowledgeFeedbackPanel } from "./KnowledgeFeedbackPanel";
import { readPrefill } from "../analysis/policyLink";
import type { VersionContext } from "./versionContextView";

const API = "";

type Citation = {
  doc_id: string;
  title: string;
  version?: string;
  snippet: string;
  chunk_id?: string;
  // T35: 过渡安排（之前后端解析了但从不返回）
  effective_range?: string;
  transition_rule?: string;
  // T55: 标题路径 —— 让读者一眼看出「引的是哪一章哪一条」
  heading_path?: string[];
};

type Retrieved = {
  doc_id: string;
  chunk_id?: string;
  score?: number;
  score_kind?: string;
  profile_id?: string;
  snippet: string;
};

type AskBody = {
  answer: string;
  citations: Citation[];
  retrieved: Retrieved[];
  mode: string;
  contains_sql?: boolean;
  version_context?: VersionContext;
  // T55: 拒答要分「压根没检索到」和「检索到了但相关性不足」
  refusal_reason?: string;
  refusal_detail?: Record<string, unknown>;
};

type ProcedureItem = {
  text: string;
  citation: number;
  doc_id: string;
  chunk_id: string;
};

type ProcedureBody = {
  mode: string;
  steps: ProcedureItem[];
  materials: ProcedureItem[];
  citations: Citation[];
  retrieved: Retrieved[];
  answer: string;
  used_stub_model: boolean;
  note?: string;
  contains_sql?: boolean;
};

function procedureModeTone(mode: string): BadgeTone {
  if (mode === "structured") return "hit";
  if (mode === "stub" || mode === "no_answer") return "warn";
  return "neutral";
}

function procedureModeLabel(mode: string): string {
  switch (mode) {
    case "structured":
      return "办理方案就绪";
    case "stub":
      return "stub 模式（未接真实密钥）";
    case "fallback_text":
      return "模型输出不可解析 · 已回退摘录回答";
    case "no_procedure":
      return "未在制度片段中找到步骤/材料";
    case "no_retrieval":
      return "未检索到相关制度";
    case "no_answer":
      return "未检索到相关制度（相关性不足，已拒答）";
    default:
      return mode;
  }
}

function buildDraft(
  question: string,
  steps: ProcedureItem[],
  materials: ProcedureItem[]
): string {
  const lines = [`# 办理草稿（模板拼装，非正式文书）`, ``, `事项：${question}`, ``];
  if (steps.length) {
    lines.push("## 办理步骤");
    steps.forEach((s, i) => lines.push(`${i + 1}. ${s.text}（依据：${s.doc_id}）`));
    lines.push("");
  }
  if (materials.length) {
    lines.push("## 所需材料");
    materials.forEach((m) => lines.push(`- [ ] ${m.text}（依据：${m.doc_id}）`));
    lines.push("");
  }
  lines.push("> 以上内容摘自制度原文并经引用校验，正式办理请以现行制度文本与人事口径为准。");
  return lines.join("\n");
}

// M2 O03：检索/打包/生成 分段诊断 —— 三段独立计数，不做单一总分
export type KnowledgeStages = {
  retrieved: number;
  cited: number;
  unreferenced: number;
  note: string;
};

export function buildKnowledgeStages(
  retrieved: readonly { doc_id?: string; chunk_id?: string }[],
  citations: readonly { doc_id?: string; chunk_id?: string }[]
): KnowledgeStages {
  const cited = new Set(
    (citations || []).map((c) => String(c.doc_id || "") + "|" + String(c.chunk_id || ""))
  );
  const unreferenced = (retrieved || []).filter(
    (r) => !cited.has(String(r.doc_id || "") + "|" + String(r.chunk_id || ""))
  ).length;
  return {
    retrieved: (retrieved || []).length,
    cited: (citations || []).length,
    unreferenced,
    note: "分段计数（检索/引用/未引用材料），不做单一总分",
  };
}

export function KnowledgePage() {
  const { me, loginDemo } = useAuth();
  const csrf = me?.csrf_token || "";
  const user = me?.user_id || "";
  const [question, setQuestion] = useState("请病假连续两天需要什么材料？");
  // T37 跨模块联动：从经营分析页带过来的预填问题
  const [searchParams] = useSearchParams();
  const prefill = readPrefill(searchParams.toString());
  const [prefilledFrom, setPrefilledFrom] = useState(false);
  React.useEffect(() => {
    if (!prefill.prefilled) return;
    setQuestion(prefill.question);
    setPrefilledFrom(true);
  }, [prefill.question, prefill.prefilled]);
  const [answer, setAnswer] = useState<AskBody | null>(null);
  const [procedure, setProcedure] = useState<ProcedureBody | null>(null);
  const [askMode, setAskMode] = useState<"qa" | "procedure">("qa");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [checkedMats, setCheckedMats] = useState<Record<number, boolean>>({});
  const [draft, setDraft] = useState("");
  const [copied, setCopied] = useState(false);
  const citeRefs = useRef<Record<number, HTMLLIElement | null>>({});
  const [drawerOpen, setDrawerOpen] = useState(false);

  const onLogin = useCallback(async () => {
    setError("");
    try {
      await loginDemo();
    } catch (e) {
      setError(String(e));
    }
  }, [loginDemo]);

  const jumpToCitation = useCallback((citation: number) => {
    const el = citeRefs.current[citation - 1];
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      el.classList.remove("cite-flash");
      // restart the flash animation
      void el.offsetWidth;
      el.classList.add("cite-flash");
    }
  }, []);

  const onAsk = useCallback(async () => {
    if (!csrf) {
      setError("请先登录");
      return;
    }
    setLoading(true);
    setError("");
    setAnswer(null);
    setProcedure(null);
    setCheckedMats({});
    setDraft("");
    setCopied(false);
    try {
      const path = askMode === "qa" ? "/api/knowledge/ask" : "/api/knowledge/procedure";
      const r = await fetch(`${API}${path}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrf,
        },
        credentials: "include",
        body: JSON.stringify({ question }),
      });
      const body = await r.json();
      if (!r.ok) {
        throw new Error(body?.error?.message || "提问失败");
      }
      if (askMode === "qa") {
        setAnswer(body as AskBody);
      } else {
        setProcedure(body as ProcedureBody);
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }, [csrf, question, askMode]);

  const copyDraft = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(draft);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }, [draft]);

  const citations =
    (askMode === "qa" ? answer?.citations : procedure?.citations) || [];
  const retrievedList =
    (askMode === "qa" ? answer?.retrieved : procedure?.retrieved) || [];
  const matTotal = procedure?.materials.length || 0;
  const matDone = Object.values(checkedMats).filter(Boolean).length;

  return (
    <div>
      <div className="page-head">
        <h2 style={{ margin: 0, fontSize: 20 }}>制度办理</h2>
        <p className="muted" style={{ margin: "4px 0 16px" }}>
          基于已审校制度语料的检索问答；回答仅摘录制度原文并给出引用，不构成法律意见。
        </p>
      </div>

      <div className="workbench">
        {/* 左栏：咨询上下文 */}
        <div className="wb-col">
          <div className="panel">
            <h3 style={{ marginTop: 0 }}>咨询上下文</h3>
            {!user ? (
              <button type="button" onClick={onLogin}>
                登录演示账号
              </button>
            ) : (
              <p style={{ margin: "0 0 8px" }}>
                <Badge tone="hit">已登录</Badge>
                <span className="muted" style={{ marginLeft: 6 }}>{user}</span>
              </p>
            )}
            <dl className="ctx-dl">
              <dt>模式</dt>
              <dd>{askMode === "qa" ? "制度问答" : "办理方案"}</dd>
              <dt>当前问题</dt>
              <dd>{question || "—"}</dd>
              {/* T55: 反馈面板 —— 反馈按类型路由到召回/切片/版本三个环节 */}
          {askMode === "qa" && answer ? (
            <KnowledgeFeedbackPanel
              question={question}
              csrf={csrf}
              citedChunkIds={citations
                .map((c) => c.chunk_id)
                .filter((x): x is string => Boolean(x))}
            />
          ) : null}

          {askMode === "procedure" && procedure ? (
                <>
                  <dt>抽取状态</dt>
                  <dd>{procedureModeLabel(procedure.mode)}</dd>
                  {matTotal ? (
                    <>
                      <dt>材料核对</dt>
                      <dd>
                        {matDone}/{matTotal}
                        {matDone === matTotal && matTotal > 0 ? "（齐备）" : ""}
                      </dd>
                    </>
                  ) : null}
                </>
              ) : null}
              {answer ? (
                <>
                  <dt>回答状态</dt>
                  <dd>{answer.mode === "answered" ? "已作答" : "需澄清"}</dd>
                </>
              ) : null}
            </dl>
          </div>
          <div className="panel">
            <h3 style={{ marginTop: 0 }}>口径说明</h3>
            <p className="muted" style={{ margin: 0, fontSize: 12.5, lineHeight: 1.7 }}>
              问答=摘录式回答；办理方案=模型从检索片段抽取步骤/材料，程序侧校验引用编号，越界即弃、失败回退摘录。
            </p>
          </div>
        </div>

        {/* 中栏：提问与方案 */}
        <div className="wb-col">
          <div className="panel">
            <h3 style={{ marginTop: 0 }}>提问</h3>
            <div className="mode-switch" role="tablist" style={{ marginBottom: 10 }}>
              <button
                type="button"
                className={askMode === "qa" ? "mode-btn mode-active" : "mode-btn"}
                onClick={() => setAskMode("qa")}
              >
                制度问答
              </button>
              <button
                type="button"
                className={askMode === "procedure" ? "mode-btn mode-active" : "mode-btn"}
                onClick={() => setAskMode("procedure")}
              >
                办理方案
              </button>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <input
                style={{ flex: 1, minWidth: 220 }}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                aria-label="制度问题"
                placeholder="例如：请病假连续两天需要什么材料？"
              />
              <button type="button" onClick={onAsk} disabled={loading}>
                {loading ? "检索中…" : askMode === "qa" ? "提问" : "生成办理方案"}
              </button>
            </div>
            {prefilledFrom ? (
              <div
                style={{
                  marginTop: 8,
                  padding: "6px 10px",
                  borderRadius: 4,
                  background: "#eff6ff",
                  border: "1px solid #bfdbfe",
                  color: "#1e40af",
                  fontSize: 12.5,
                }}
              >
                📌 已从经营分析预填问题 —— 下面由制度问答**独立作答**
                （两个模块不互调 Agent）
                <button
                  type="button"
                  className="btn-ghost"
                  style={{ marginLeft: 8, fontSize: 12 }}
                  onClick={() => {
                    setPrefilledFrom(false);
                    setQuestion("");
                  }}
                >
                  清空
                </button>
              </div>
            ) : null}
            {error ? (
              <p className="note" role="alert" style={{ marginTop: 10 }}>
                {error}
              </p>
            ) : null}
            {loading ? (
              <div className="state-loading" style={{ marginTop: 10 }}>
                <span className="dot" />
                {askMode === "qa"
                  ? "检索制度语料并组织有据回答…"
                  : "检索制度片段并抽取步骤与材料（模型抽取+引用校验）…"}
              </div>
            ) : null}
          </div>

          {askMode === "qa" && answer ? (
            <div className="panel">
              <h3 style={{ marginTop: 0, display: "flex", gap: 8, alignItems: "center" }}>
                回答
                <Badge
                  tone={
                    answer.mode === "answered"
                      ? "info"
                      : answer.mode === "needs_clarification" || answer.mode === "no_answer"
                        ? "warn"
                        : "neutral"
                  }
                >
                  {answer.mode === "answered"
                    ? "已作答"
                    : answer.mode === "needs_clarification"
                      ? "需澄清"
                      : answer.mode === "no_answer"
                        ? "未检索到（相关性不足，已拒答）"
                        : answer.mode}
                </Badge>
              </h3>
              <div className="answer-block md">
                <MarkdownText text={answer.answer} />
              </div>
              {/* T35: 制度版本上下文 —— 这份回答按哪一版制度作 */}
              <VersionContextCard context={answer.version_context} />
              {/* T55: 拒答分两种 —— 用户/运维要知道下一步该做什么 */}
              {answer.refusal_reason ? (
                <div
                  className="muted"
                  style={{ fontSize: 12, marginTop: 6 }}
                  data-testid="refusal-reason"
                >
                  {answer.refusal_reason === "insufficient_relevance"
                    ? "召回到了候选但相关性不足 —— 这是召回/排序的问题，不是措辞问题"
                    : "没有检索到相关条款 —— 换一个更具体的制度关键词再试"}
                </div>
              ) : null}
            </div>
          ) : null}

          {askMode === "procedure" && procedure ? (
            <div className="panel">
              <h3 style={{ marginTop: 0, display: "flex", gap: 8, alignItems: "center" }}>
                办理方案
                <Badge tone={procedureModeTone(procedure.mode)}>
                  {procedureModeLabel(procedure.mode)}
                </Badge>
                {!procedure.used_stub_model && procedure.mode === "structured" ? (
                  <Badge tone="hit">真实模型抽取</Badge>
                ) : null}
              </h3>

              {procedure.mode === "structured" ? (
                <>
                  <div className="steps-block">
                    <h4 style={{ margin: "6px 0 8px" }}>办理步骤</h4>
                    <ol className="step-list">
                      {procedure.steps.map((s, i) => (
                        <li key={i}>
                          <span>{s.text}</span>
                          <button
                            type="button"
                            className="cite-chip"
                            onClick={() => jumpToCitation(s.citation)}
                            title="查看原文依据"
                          >
                            [{s.citation}] {s.doc_id}
                          </button>
                        </li>
                      ))}
                    </ol>
                  </div>
                  {procedure.materials.length ? (
                    <div className="steps-block">
                      <h4 style={{ margin: "6px 0 8px" }}>所需材料（勾选核对）</h4>
                      <ul className="mat-list">
                        {procedure.materials.map((m, i) => (
                          <li key={i}>
                            <label>
                              <input
                                type="checkbox"
                                checked={!!checkedMats[i]}
                                onChange={(e) =>
                                  setCheckedMats((c) => ({ ...c, [i]: e.target.checked }))
                                }
                              />
                              <span
                                style={
                                  checkedMats[i]
                                    ? { textDecoration: "line-through", opacity: 0.6 }
                                    : undefined
                                }
                              >
                                {m.text}
                              </span>
                              <button
                                type="button"
                                className="cite-chip"
                                onClick={() => jumpToCitation(m.citation)}
                              >
                                [{m.citation}] {m.doc_id}
                              </button>
                            </label>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
                    <button
                      type="button"
                      onClick={() =>
                        setDraft(buildDraft(question, procedure.steps, procedure.materials))
                      }
                    >
                      生成草稿
                    </button>
                    {draft ? (
                      <button type="button" className="btn-ghost" onClick={copyDraft}>
                        {copied ? "已复制" : "复制草稿"}
                      </button>
                    ) : null}
                  </div>
                  {draft ? (
                    <textarea
                      className="draft-box"
                      value={draft}
                      readOnly
                      aria-label="办理草稿"
                    />
                  ) : null}
                </>
              ) : (
                <>
                  <div className="note" style={{ whiteSpace: "pre-wrap" }}>
                    {procedure.answer}
                  </div>
                  {procedure.note ? (
                    <p className="muted" style={{ marginTop: 8 }}>
                      {procedure.note}
                    </p>
                  ) : null}
                </>
              )}
            </div>
          ) : null}
        </div>

        {/* 右栏：原文依据 */}
        <div className="wb-col">
          <div className="panel">
            <h3
              style={{
                marginTop: 0,
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 8,
              }}
            >
              原文依据
              {citations.length > 0 ? (
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => setDrawerOpen(true)}
                >
                  抽屉查看
                </button>
              ) : null}
            </h3>
            {citations.length === 0 ? (
              <div className="state-empty">
                {answer || procedure ? "无直接引用。" : "提问后引用将在此展示"}
              </div>
            ) : (
              <ul style={{ paddingLeft: 0, listStyle: "none", margin: 0 }}>
                {citations.map((c, i) => (
                  <li
                    key={c.chunk_id || c.doc_id}
                    ref={(el) => {
                      citeRefs.current[i] = el;
                    }}
                    style={{
                      border: "1px solid var(--border)",
                      borderRadius: 6,
                      padding: "10px 12px",
                      marginBottom: 8,
                    }}
                  >
                    <div style={{ fontWeight: 600, marginBottom: 4 }}>
                      {askMode === "procedure" ? <span className="cite-no">[{i + 1}]</span> : null}{" "}
                      {c.title}
                      <span className="muted" style={{ marginLeft: 8, fontWeight: 400 }}>
                        {c.doc_id}
                        {c.version ? ` · v${c.version}` : ""}
                      </span>
                    </div>
                    {c.heading_path && c.heading_path.length > 0 ? (
                      <div
                        className="muted"
                        style={{ fontSize: 12, marginBottom: 4 }}
                        data-testid="cite-heading-path"
                      >
                        {c.heading_path.join(" › ")}
                      </div>
                    ) : null}
                    <MarkdownText text={c.snippet} />
                  </li>
                ))}
              </ul>
            )}
          </div>

          {retrievedList.length ? (
            <div className="panel">
              <details>
                <summary className="muted">检索片段（{retrievedList.length} 条，含 profile 标注）</summary>
                {/* M2 O03：分段诊断（检索/打包/生成），不做单一总分 */}
                <p className="muted" style={{ margin: "4px 0", fontSize: 12.5 }}>
                  {"分段诊断（检索/打包/生成）：检索 " +
                    String(buildKnowledgeStages(retrievedList, citations).retrieved) +
                    " 条 / 引用 " +
                    String(buildKnowledgeStages(retrievedList, citations).cited) +
                    " 条 / 未引用材料 " +
                    String(buildKnowledgeStages(retrievedList, citations).unreferenced) +
                    " 条 —— 三段独立计数，不做单一总分。"}
                </p>
                <table style={{ marginTop: 8 }}>
                  <thead>
                    <tr>
                      <th>文档</th>
                      <th>片段</th>
                    </tr>
                  </thead>
                  <tbody>
                    {retrievedList.map((r, i) => (
                      <tr key={r.chunk_id || i}>
                        <td style={{ whiteSpace: "nowrap" }}>
                          {r.doc_id}
                          {r.profile_id ? (
                            <div className="muted" style={{ fontSize: 11 }}>
                              {r.profile_id}
                            </div>
                          ) : null}
                        </td>
                        <td>
                          <MarkdownText text={r.snippet} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </details>
            </div>
          ) : null}
        </div>
      </div>
      <EvidenceDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        sources={citations.map(
          (c, i): EvidenceSource => ({
            source_id: c.chunk_id || c.doc_id,
            title: `[${i + 1}] ${c.title}`,
            version: c.version ? `v${c.version}` : undefined,
            snippet: c.snippet,
          })
        )}
      />
    </div>
  );
}
