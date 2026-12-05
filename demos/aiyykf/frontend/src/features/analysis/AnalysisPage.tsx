import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ArrowUp, ChevronRight, Download, FileText, History, LoaderCircle, MessageSquarePlus, PanelLeftClose, PanelLeftOpen, RefreshCw, Star, Trash2, X } from "lucide-react";
import { api, ApiError } from "../../app/api";
import { useAuth } from "../../app/auth";
import { MarkdownText } from "../../app/MarkdownText";
import { ChartKindSwitch, type ChartViewKind } from "../../app/ChartKindSwitch";
import { pieAvailability } from "../../app/chartSpec";
import { parseSixSections } from "./sixSections";
import { answerNotice } from "./analysisNotice";
import { commonDimensions, DIMENSION_NAMES, displayValue, exclusiveEnd, inclusivePeriod, resultFor, selectThreads, starterQuestions,
  type MetricOption, type QuerySpec, type SavedMessage, type Snapshot, type ThreadItem, type WorkspaceContext } from "./workbenchModel";
import "./workbench.css";

const ChartCard = lazy(() =>
  import("../../app/ChartCard").then((module) => ({ default: module.ChartCard }))
);

interface Favorite { id: string; title: string; query_spec: QuerySpec }

export function AnalysisPage() {
  const { me } = useAuth();
  const [params, setParams] = useSearchParams();
  const [metrics, setMetrics] = useState<MetricOption[]>([]);
  const [context, setContext] = useState<WorkspaceContext | null>(null);
  const [threads, setThreads] = useState<ThreadItem[]>([]);
  const [favorites, setFavorites] = useState<Favorite[]>([]);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<SavedMessage[]>([]);
  const [question, setQuestion] = useState(params.get("prefill") === "1" ? params.get("q") || "" : "");
  const [lastQuestion, setLastQuestion] = useState("");
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [booting, setBooting] = useState(true);
  const [notice, setNotice] = useState(params.get("prefill") === "1" ? "问题已从制度问答带入，请核对后提问。" : "");
  const [error, setError] = useState("");
  const [railOpen, setRailOpen] = useState(false);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [dimension, setDimension] = useState("");
  const [kind, setKind] = useState<ChartViewKind>("bar");
  const [feedback, setFeedback] = useState("");
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const sequence = useRef(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const threadRef = useRef<string | null>(null);
  const canAnalyze = !!me?.capabilities.includes("run_analysis") && !!me?.data_scopes.length;
  const scopeNames: Record<string, string> = { "CN-ALL": "全部地区", "*": "全部地区", "CN-EAST": "华东", "CN-WEST": "华西", "CN-SOUTH": "华南", "CN-NORTH": "华北" };
  const csrf = me?.csrf_token || "";
  const result = useMemo(() => resultFor(snapshot, metrics), [snapshot, metrics]);
  const questions = context ? starterQuestions(metrics, context.coverage) : [];
  const availableDimensions = commonDimensions(result?.spec || null, metrics);

  const refreshLists = useCallback(async () => {
    const [history, saved] = await Promise.all([api<{ threads: ThreadItem[] }>("/api/threads"), api<{ favorites: Favorite[] }>("/api/analysis/favorites")]);
    setThreads(selectThreads(history.threads));
    setFavorites(saved.favorites);
  }, []);

  useEffect(() => {
    let ignore = false;
    if (!canAnalyze) { setBooting(false); return; }
    void Promise.all([api<{ metrics: MetricOption[] }>("/api/analysis/catalog"), api<WorkspaceContext>("/api/analysis/context")])
      .then(([catalog, source]) => { if (!ignore) { setMetrics(catalog.metrics); setContext(source); } })
      .catch(e => { if (!ignore) setError(e.message); })
      .finally(() => { if (!ignore) setBooting(false); });
    void refreshLists().catch(e => { if (!ignore) setNotice(e.message); });
    return () => { ignore = true; sequence.current++; };
  }, [canAnalyze, refreshLists]);

  useEffect(() => {
    if (result?.spec?.period) {
      const period = inclusivePeriod(result.spec.period);
      setStart(period.start); setEnd(period.end);
    }
    setDimension(result?.spec?.group_by?.[0] || "");
    setKind("bar");
  }, [snapshot]);

  const openThread = useCallback(async (id: string) => {
    const request = ++sequence.current;
    setBusy(true); setError(""); setNotice(""); setSnapshot(null); setMessages([]); setRailOpen(false);
    try {
      const saved = await api<{ messages: SavedMessage[] }>(`/api/threads/${encodeURIComponent(id)}/messages`);
      if (request !== sequence.current) return;
      const latest = [...saved.messages].reverse().find(m => m.role === "assistant");
      const last = [...saved.messages].reverse().find(m => m.role === "user");
      setMessages(saved.messages); setSnapshot(latest?.result || (latest ? { answer: latest.content, state: latest.status } : null));
      setLastQuestion(last?.content || ""); setThreadId(id); threadRef.current = id;
      setParams({ thread: id }, { replace: true });
      if (latest?.legacy) setNotice("此记录仅保留历史文字，没有可恢复的查询图表。请重新提问。");
    } catch (e) {
      if (request !== sequence.current) return;
      setThreadId(null); threadRef.current = null; setParams({}, { replace: true });
      setError(e instanceof Error ? e.message : "会话无法恢复，请重新提问");
    } finally { if (request === sequence.current) setBusy(false); }
  }, [setParams]);

  useEffect(() => {
    const id = params.get("thread");
    if (id && canAnalyze && id !== threadRef.current) void openThread(id);
  }, [params, canAnalyze, openThread]);

  function newThread() {
    sequence.current++; setBusy(false); setThreadId(null); threadRef.current = null; setSnapshot(null); setMessages([]);
    setLastQuestion(""); setQuestion(""); setError(""); setNotice(""); setRailOpen(false); setParams({}, { replace: true }); input.current?.focus();
  }

  async function requestResult(label: string, path: string, body: Record<string, unknown>) {
    const request = ++sequence.current;
    setBusy(true); setError(""); setNotice(""); setFeedbackOpen(false);
    try {
      const response = await api<Snapshot>(path, { method: "POST", body: { ...body, ...(threadId ? { thread_id: threadId } : {}) }, csrf });
      if (request !== sequence.current) return;
      const failed = ["failed", "denied", "empty_answer", "budget_exceeded", "ungrounded", "truncated"].includes(response.state || "");
      if (failed) { setError(answerNotice(response).notice || response.error || "本次查询未更新，请重试"); return; }
      setSnapshot(response); setLastQuestion(label); setQuestion("");
      setMessages(old => [...old, { message_id: `u-${request}`, role: "user", content: label },
        { message_id: `a-${request}`, role: "assistant", content: response.answer || "查询条件已更新", result: response }]);
      if (response.history_saved && response.thread_id) {
        threadRef.current = response.thread_id; setThreadId(response.thread_id);
        setParams({ thread: response.thread_id }, { replace: true });
      } else { setNotice("本次结果未保存到会话；继续提问将使用最近一次已保存的上下文。"); }
      void refreshLists().catch(e => setNotice(e.message));
    } catch (e) {
      if (request !== sequence.current) return;
      setError((e instanceof Error ? e.message : "请求失败") + (snapshot ? "。本轮未更新，仍显示上次结果。" : ""));
      if (e instanceof ApiError && (e.status === 409 || e.status === 403)) { setSnapshot(null); setMessages([]); setThreadId(null); threadRef.current = null; setParams({}, { replace: true }); }
    } finally { if (request === sequence.current) setBusy(false); }
  }

  function ask(value = question) { const q = value.trim(); if (q && !busy) void requestResult(q, "/api/analysis/ask", { question: q }); }
  function query(spec: QuerySpec, label: string) { if (!busy) void requestResult(label, "/api/analysis/query", { ...spec, claims: [] }); }
  function applyConditions() {
    if (!result?.spec || !start || !end || start > end) { setError("请选择有效的起止日期"); return; }
    query({ ...result.spec, period: { start, end: exclusiveEnd(end), tz: "Asia/Shanghai" }, group_by: dimension ? [dimension] : [] }, "调整查询条件");
  }
  function drill(category: string) {
    if (!result?.spec || !result.dimension || busy) return;
    query({ ...result.spec, filters: [...(result.spec.filters || []).filter(f => f.field !== result.dimension),
      { field: result.dimension, op: "eq", value: category }] }, `只看${category}`);
  }
  async function favorite() {
    if (!result) return; setActionBusy(true);
    try { await api("/api/analysis/favorites", { method: "POST", csrf, body: { result_id: result.id } }); await refreshLists(); setNotice("已收藏查询。再次打开时会按当前权限重新查询。"); }
    catch (e) { setNotice((e as Error).message); } finally { setActionBusy(false); }
  }
  async function removeFavorite(id: string) { try { await api(`/api/analysis/favorites/${encodeURIComponent(id)}`, { method: "DELETE", csrf }); await refreshLists(); } catch (e) { setNotice((e as Error).message); } }
  async function exportResult() {
    if (!result) return; setActionBusy(true);
    try {
      const response = await fetch("/api/analysis/export", { method: "POST", credentials: "include", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf }, body: JSON.stringify({ result_id: result.id }) });
      if (!response.ok) throw new Error((await response.json()).error?.message || "导出失败");
      const url = URL.createObjectURL(await response.blob()); const a = document.createElement("a"); a.href = url; a.download = "analysis.csv"; a.click(); URL.revokeObjectURL(url);
    } catch (e) { setNotice((e as Error).message); } finally { setActionBusy(false); }
  }
  async function report() {
    if (!result || !feedback.trim()) return; setActionBusy(true);
    try { await api("/api/feedback", { method: "POST", csrf, body: { result_id: result.id, target: "answer", comment: feedback.trim() } }); setFeedback(""); setFeedbackOpen(false); setNotice("问题已提交"); }
    catch (e) { setNotice((e as Error).message); } finally { setActionBusy(false); }
  }

  if (!canAnalyze) return <section className="state-empty"><h2>无权使用经营分析</h2><a href="/knowledge">进入制度问答</a></section>;
  const previousQuestions = messages.filter(m => m.role === "user");
  const recentThreads = threads.filter(t => !t.needs_reauth);
  const legacyThreads = threads.filter(t => t.needs_reauth);
  const answer = snapshot?.answer || "";
  const sections = parseSixSections(answer);
  const summary = sections?.summary || answer;
  const units = new Map(result?.values.map(v => [v.id, v.unit]));
  const labels = new Map(metrics.map(m => [m.metric_id, m.name]));

  return <section className="analysis-workspace" aria-label="经营分析工作台">
    <header className="analysis-heading"><div><h2>经营分析</h2><div className="analysis-context">
      {context?.is_demo && <span className="badge badge-warn">演示数据</span>}
      <span>{context?.coverage.start ? `覆盖 ${context.coverage.start} 至 ${context.coverage.end}` : booting ? "正在核对数据范围…" : "暂无可用数据"}</span>
      <span>范围 {me?.data_scopes.map(s => scopeNames[s] || s).join("、") || "—"}</span><span>更新至 {context?.data_cutoff || "未知"}</span></div></div>
      <button className="analysis-icon rail-toggle" onClick={() => setRailOpen(v => !v)} aria-label="切换会话列表" title="会话列表">{railOpen ? <PanelLeftClose size={19} /> : <PanelLeftOpen size={19} />}</button>
    </header>
    <div className="analysis-layout">
      <aside className={`analysis-rail${railOpen ? " is-open" : ""}`} aria-label="分析会话">
        <button className="analysis-new" onClick={newThread}><MessageSquarePlus size={17} />新建分析</button>
        <h3>最近分析</h3>
        {!recentThreads.length && <p className="muted">暂无最近分析</p>}
        <nav className="analysis-thread-list">{recentThreads.map(t => <button key={t.thread_id} className={threadId === t.thread_id ? "selected" : ""} onClick={() => void openThread(t.thread_id)} title={t.title}>
          <History size={15} /><span>{t.title || "未命名分析"}</span></button>)}</nav>
        {!!legacyThreads.length && <details className="analysis-legacy"><summary>旧版分析 · {legacyThreads.length} 条（需重新提问）</summary><nav className="analysis-thread-list">{legacyThreads.map(t => <button key={t.thread_id} disabled title="旧版分析缺少完整依赖，请重新提问"><History size={15} /><span>旧版分析</span><span className="analysis-reauth">需核验</span></button>)}</nav></details>}
        {favorites.length > 0 && <><h3>收藏问题</h3><div className="analysis-favorites">{favorites.map(f => <div key={f.id}><button disabled={busy} onClick={() => query(f.query_spec, f.title)}><Star size={14} /><span>{f.title}</span></button><button className="analysis-icon" aria-label={`取消收藏${f.title}`} title="取消收藏" onClick={() => void removeFavorite(f.id)}><Trash2 size={14} /></button></div>)}</div></>}
      </aside>
      <div className="analysis-main">
        {error && <div className="analysis-error" role="alert">{error}<button className="btn-ghost" onClick={() => ask(question || lastQuestion)} disabled={busy || !(question || lastQuestion)}><RefreshCw size={14} />重试</button></div>}
        {notice && <p className="analysis-notice" role="status">{notice}</p>}
        {booting && <div className="analysis-loading" role="status">正在加载可用指标…</div>}
        {previousQuestions.length > 1 && <details className="analysis-turn-history"><summary>本次对话 · {previousQuestions.length} 次提问</summary>{previousQuestions.map(m => <button key={m.message_id} onClick={() => setQuestion(m.content)}>{m.content}</button>)}</details>}
        {snapshot ? <article className="analysis-answer" data-testid="single-result-area">
          <div className="analysis-question">{lastQuestion}</div>
          {(snapshot.used_stub_model || snapshot.execution_kind === "test-double") && <p className="analysis-model-status">{snapshot.execution_kind === "test-double" ? "测试模型" : "演示模型 · 未配置真实模型"}</p>}
          {summary && <div className="analysis-summary"><MarkdownText text={summary} /></div>}
          {result && <>
            <div className="analysis-kpis">{result.values.map(v => <div key={v.id}><span>{v.label}</span><strong>{v.display}</strong></div>)}</div>
            {result.spec?.period && <form className="analysis-filters" onSubmit={e => { e.preventDefault(); applyConditions(); }}>
              <label>开始日期<input aria-label="开始日期" type="date" value={start} onChange={e => setStart(e.target.value)} /></label>
              <label>结束日期<input aria-label="结束日期" type="date" value={end} onChange={e => setEnd(e.target.value)} /></label>
              <label>分组<select aria-label="分析分组" value={dimension} onChange={e => setDimension(e.target.value)}><option value="">汇总</option>{availableDimensions.map(d => <option key={d} value={d}>{DIMENSION_NAMES[d] || d}</option>)}</select></label>
              <button type="submit" disabled={busy}>应用条件</button>
            </form>}
            {!!result.spec?.filters?.length && <div className="analysis-active-filters">{result.spec.filters.map((f, i) => <span key={i}>{DIMENSION_NAMES[f.field] || f.field}：{String(f.value)}</span>)}<button className="btn-ghost" disabled={busy} onClick={() => query({ ...result.spec!, filters: [] }, "清除筛选")}>清除筛选</button></div>}
            {result.charts.map((chart, i) => <section className="analysis-chart" key={i}><div className="analysis-chart-heading"><h3>{result.dimension ? DIMENSION_NAMES[result.dimension] : "指标"}对比</h3><ChartKindSwitch kind={kind} onChange={setKind} pie={pieAvailability(chart)} disabled={busy} /></div><Suspense fallback={<p className="muted">正在加载图表…</p>}><ChartCard chart={chart} kindOverride={kind} onBarClick={drill} /></Suspense></section>)}
            {result.rows.length > 0 && <details className="analysis-table"><summary>查看数据明细 · {result.rows.length} 行</summary><div className="analysis-table-scroll"><table><thead><tr>{Object.keys(result.rows[0]).map(k => <th key={k}>{labels.get(k) || DIMENSION_NAMES[k] || k}</th>)}</tr></thead><tbody>{result.rows.map((row, i) => <tr key={i}>{Object.entries(row).map(([k, v]) => <td key={k}>{units.has(k) ? displayValue(v, units.get(k) || "") : String(v ?? "—")}</td>)}</tr>)}</tbody></table></div></details>}
            {result.limitations.length > 0 && <ul className="analysis-limitations">{result.limitations.map((s, i) => <li key={i}>{s}</li>)}</ul>}
            <footer className="analysis-result-actions">
              <button className="btn-ghost" onClick={() => dialog.current?.showModal()}><FileText size={15} />口径与依据</button>
              <button className="analysis-icon" aria-label="收藏查询" title="收藏查询" disabled={actionBusy || !result.spec} onClick={() => void favorite()}><Star size={17} /></button>
              {me?.capabilities.includes("export_analysis") && <button className="analysis-icon" aria-label="导出 CSV" title="导出 CSV" disabled={actionBusy} onClick={() => void exportResult()}><Download size={17} /></button>}
              <button className="btn-ghost" onClick={() => setFeedbackOpen(v => !v)}>指出问题</button>
              <a href={`/knowledge?prefill=1&q=${encodeURIComponent(result.values.map(v => v.label).join("、") + "的制度规定是什么？")}`}>查相关制度<ChevronRight size={14} /></a>
            </footer>
            {feedbackOpen && <form className="analysis-feedback" onSubmit={e => { e.preventDefault(); void report(); }}><label>问题描述<textarea aria-label="问题描述" value={feedback} onChange={e => setFeedback(e.target.value)} maxLength={2000} /></label><button disabled={actionBusy || !feedback.trim()}>提交反馈</button></form>}
          </>}
        </article> : !booting && <div className="analysis-empty"><h3>查看经营数据</h3><div className="analysis-starters">{questions.map(q => <button key={q} onClick={() => ask(q)} disabled={busy}>{q}<ChevronRight size={16} /></button>)}</div></div>}
        <form className="analysis-composer" onSubmit={e => { e.preventDefault(); ask(); }}>
          {busy && <div className="analysis-progress" role="status"><LoaderCircle size={15} />正在查询，请稍候…</div>}
          <div><textarea ref={input} aria-label="业务问题" placeholder="例如：各渠道净收款是多少？" value={question} onChange={e => setQuestion(e.target.value)} rows={2} onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); ask(); } }} />
            <button type="submit" className="analysis-send" title="发送问题" aria-label="提问" disabled={busy || !question.trim() || booting}><ArrowUp size={20} /></button></div>
        </form>
      </div>
    </div>
    <dialog ref={dialog} className="analysis-evidence"><header><h2>口径与依据</h2><button className="analysis-icon" onClick={() => dialog.current?.close()} aria-label="关闭依据" title="关闭"><X size={19} /></button></header>
      <dl><dt>查询范围</dt><dd>{result?.spec?.period ? `${result.spec.period.start} 至 ${inclusivePeriod(result.spec.period).end}` : "—"}</dd><dt>当前授权</dt><dd>{context?.scope.map(s => ({ "CN-ALL": "全部地区", "CN-EAST": "华东", "CN-WEST": "华西", "CN-SOUTH": "华南", "CN-NORTH": "华北" }[s] || s)).join("、")}</dd><dt>数据更新至</dt><dd>{result?.cutoff || "未知"}</dd></dl>
      {!!result?.sourceRoutes.length && <section><h3>数据来源</h3><ul>{result.sourceRoutes.map(route => <li key={route.metric_id}>{route.metric_id}：{route.view}{route.status === "fallback" ? "（聚合表未覆盖，已回退宽表）" : route.status === "failed" ? "（查询失败）" : ""}</li>)}</ul></section>}
      {result?.caliber.map(c => <section key={c.metric_id}><h3>{c.name} <small>v{c.semver}（当前）</small></h3><p>{c.definition}</p><p>纳入：{c.includes.join("、")}</p><p>排除：{c.excludes.join("、")}</p>{c.change_reason && <p>变更说明：{c.change_reason}</p>}{c.approved_by && <p>审批人：{c.approved_by}</p>}</section>)}
      {!result?.caliber.length && <p>此结果未附口径定义，请联系资料维护人员核对。</p>}
    </dialog>
  </section>;
}
