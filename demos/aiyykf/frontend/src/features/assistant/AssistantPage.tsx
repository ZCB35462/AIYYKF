// P5-A：企业助手（统一提问，数据 + 制度同屏）。
//
// 页面只渲染 assistantView 的视图模型：
//   - partial 明确标注哪一侧不可用，缺失显示 — 而不是 0；
//   - data 块 rows(label/value) 出图，否则退回表格；
//   - 渲染层零泄漏：SQL/物理表名/路径/凭据不出现（视图层已清洗）；
//   - 请求失败只显示 code + 安全文案（不带堆栈）。

import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../../app/api";
import { Badge, type BadgeTone } from "../../app/Badge";
import { useAuth } from "../../app/auth";
import { ChartCard, ChartKindSwitch, type ChartViewKind } from "../../app/ChartCard";
import { pieAvailability } from "../../app/chartSpec";
import {
  buildAssistantView,
  buildErrorView,
  progressStage,
  type AssistantView,
} from "./assistantView";

function statusTone(status: string): BadgeTone {
  if (status === "completed") return "hit";
  if (status === "partial" || status === "clarification") return "warn";
  return "neutral";
}

function statusLabel(status: string): string {
  switch (status) {
    case "completed":
      return "已完成";
    case "partial":
      return "部分可用（有一侧不可用，见下方说明）";
    case "clarification":
      return "需要补充信息";
    case "error":
      return "请求失败";
    default:
      return status || "未知状态";
  }
}

export function AssistantPage() {
  const { me } = useAuth();
  const csrf = me?.csrf_token || "";
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  // M1 进度指示：提问后显示 state-loading（脉冲点+分段文案+已用时），响应/出错即消失
  const [elapsedMs, setElapsedMs] = useState(0);
  const startedRef = useRef<number | null>(null);
  const [view, setView] = useState<AssistantView | null>(null);

  useEffect(() => {
    if (!asking) return;
    const tick = () =>
      setElapsedMs(startedRef.current ? Date.now() - startedRef.current : 0);
    tick();
    const id = window.setInterval(tick, 250);
    return () => window.clearInterval(id);
  }, [asking]);
  // G1-C：图表类型（null = 跟随 chart_hint 三态映射的默认）
  const [chartKind, setChartKind] = useState<ChartViewKind | null>(null);

  const onAsk = useCallback(
    async () => {
      const q = question.trim();
      if (!q || asking) return;
      startedRef.current = Date.now();
      setElapsedMs(0);
      setAsking(true);
      try {
        const resp = await api<unknown>("/api/assistant/ask", {
          method: "POST",
          body: { question: q },
          csrf,
        });
        setView(buildAssistantView(resp));
      setChartKind(null); // 新结果回到 chart_hint 默认选图
      } catch (e) {
        const err = e as ApiError;
        setView(buildErrorView(err?.code || "ERROR", err?.message || "请求失败"));
      } finally {
        // 最短可见时长：响应很快时（缓存命中 ~100ms）进度面板会一闪而过，
        // 用户看不到任何反馈。保证至少展示 500ms，慢请求仍按真实耗时与分段文案。
        const shown = Date.now() - (startedRef.current ?? Date.now());
        const MIN_VISIBLE_MS = 500;
        if (shown < MIN_VISIBLE_MS) {
          await new Promise((resolve) => setTimeout(resolve, MIN_VISIBLE_MS - shown));
        }
        setAsking(false);
      }
    },
    [question, asking, csrf],
  );

  // 固定块引用（const）：JSX 回调里保持非空收窄
  const data = view?.data ?? null;
  const knowledge = view?.knowledge ?? null;

  return (
    <div>
      <div className="page-head">
        <h2>企业助手</h2>
        <p className="page-sub">
          统一提问：受控数据 + 企业制度同屏作答。数值来自受控查询原样透传，
          引用来自授权语料；缺失显示 —，不补 0。
        </p>
      </div>

      <div className="panel" style={{ marginBottom: 12 }}>
        <div className="ask-composer">
          <input
            style={{ flex: 1 }}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            aria-label="企业助手问题"
            placeholder="例如：2026-02-01 到 2026-03-01 的回款金额是多少？差旅报销制度怎么规定的？"
            onKeyDown={(e) => {
              if (e.key === "Enter" && !asking) void onAsk();
            }}
          />
          <button
            type="button"
            onClick={() => void onAsk()}
            disabled={asking || !question.trim()}
          >
            {asking ? "分析中…" : "提问"}
          </button>
        </div>
      </div>

      {asking ? (
        <div
          className="state-loading"
          role="status"
          aria-live="polite"
          data-testid="assistant-progress"
        >
          <span className="dot" />
          <span className="dot" />
          <span className="dot" />
          <span data-testid="assistant-progress-text">{progressStage(elapsedMs)}</span>
          <span
            className="muted"
            data-testid="assistant-progress-elapsed"
            style={{ marginLeft: "auto", fontSize: 12 }}
          >
            已用时 {(elapsedMs / 1000).toFixed(1)}s
          </span>
        </div>
      ) : null}

      {view ? (
        <div className="panel">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Badge tone={statusTone(view.status)}>{statusLabel(view.status)}</Badge>
            {view.answerRunId ? (
              <span className="muted" style={{ fontSize: 12 }}>
                依据
                <code style={{ fontSize: 11.5 }}>{view.answerRunId}</code>
              </span>
            ) : null}
          </div>

          {view.warnings.map((w, i) => (
            <p key={i} className="hint" style={{ margin: "6px 0 0" }}>
              · {w}
            </p>
          ))}

          {view.kind === "clarification" ? (
            <div className="state-empty" style={{ marginTop: 10 }}>
              {view.clarificationNote}
            </div>
          ) : null}

          {view.kind === "error" && view.error ? (
            <div className="state-empty" style={{ marginTop: 10 }}>
              请求失败（{view.error.code}）：{view.error.message}
            </div>
          ) : null}

          {data ? (
            <section style={{ marginTop: 14 }}>
              <h4 style={{ margin: "0 0 6px" }}>数据侧（受控查询）</h4>
              <div className="chip-row">
                <span className="badge badge-neutral">期间：{data.period}</span>
                <span
                  className={
                    data.available ? "badge badge-hit" : "badge badge-warn"
                  }
                >
                  {data.available ? "数据可用" : "数据侧不可用（" + data.status + "）"}
                </span>
              </div>
              {data.metrics.length ? (
                <div className="kpi-grid" style={{ margin: "8px 0" }}>
                  {data.metrics.map((m) => (
                    <div className="kpi" key={m.metric_id}>
                      <div className="label">{m.label}</div>
                      <div className="value">{m.display}</div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="muted" style={{ margin: "6px 0" }}>
                  本次没有可用指标值：缺失以 — 呈现，不补 0。
                </p>
              )}
              {data.chart ? (
                <>
                <div
                  style={{
                    display: "flex",
                    justifyContent: "flex-end",
                    marginBottom: 4,
                  }}
                >
                  <ChartKindSwitch
                    kind={chartKind ?? (data.chartKind === "line" ? "line" : "bar")}
                    onChange={setChartKind}
                    pie={pieAvailability({
                      unit: data.chart.unit,
                      series: data.chart.series.map((s) => ({
                        unit: (s as { unit?: string }).unit,
                        data: s.data,
                      })),
                    })}
                  />
                </div>
                <ChartCard
                  chart={data.chart}
                  kindOverride={chartKind ?? (data.chartKind === "line" ? "line" : "bar")}
                />
                </>
              ) : data.hasRows ? (
                <table className="six-table">
                  <thead>
                    <tr>
                      {Object.keys(data.rows[0] || {}).map((k) => (
                        <th key={k}>{k}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.rows.map((row, i) => (
                      <tr key={i}>
                        {Object.keys(data.rows[0] || {}).map((k) => (
                          <td key={k}>{row[k]}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : null}
              {data.limitations.map((n, i) => (
                <p key={i} className="hint" style={{ margin: "2px 0" }}>
                  · {n}
                </p>
              ))}
            </section>
          ) : null}

          {knowledge ? (
            <section style={{ marginTop: 14 }}>
              <h4 style={{ margin: "0 0 6px" }}>制度侧（授权语料）</h4>
              {!knowledge.available ? (
                <p className="hint" style={{ margin: "2px 0" }}>
                  · 知识侧不可用（{knowledge.status}）：引用缺失不编造。
                </p>
              ) : null}
              {knowledge.answer ? (
                <p style={{ whiteSpace: "pre-wrap", margin: "4px 0" }}>
                  {knowledge.answer}
                </p>
              ) : null}
              {knowledge.citations.length ? (
                <ul style={{ margin: "6px 0", paddingLeft: 18 }}>
                  {knowledge.citations.map((c, i) => (
                    <li key={i} style={{ fontSize: 13 }}>
                      {c.title}
                      {c.version ? "（v" + c.version + "）" : ""}
                      {c.doc_id ? " · " + c.doc_id : ""}
                    </li>
                  ))}
                </ul>
              ) : null}
              {knowledge.limitations.map((n, i) => (
                <p key={i} className="hint" style={{ margin: "2px 0" }}>
                  · {n}
                </p>
              ))}
            </section>
          ) : null}

          {view.limitations.length ? (
            <div style={{ marginTop: 12 }}>
              {view.limitations.map((n, i) => (
                <p key={i} className="hint" style={{ margin: "2px 0" }}>
                  · {n}
                </p>
              ))}
            </div>
          ) : null}

          {view.kind === "answer" && !view.warnings.length ? (
            <p className="hint" style={{ margin: "10px 0 0" }}>
              以上数值与引用均来自受控结果；同屏两块共用同一 answer_run_id。
            </p>
          ) : null}
        </div>
      ) : (
        <div className="state-empty">
          输入业务问题开始：数据问题与制度问题可一次问完，结果同屏展示。
        </div>
      )}
    </div>
  );
}
