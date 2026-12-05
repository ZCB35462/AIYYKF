import React, { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ArrowUp, BookOpen, ChevronRight, Copy, History, LoaderCircle, MessageSquarePlus, PanelLeftClose, PanelLeftOpen, Search, X } from "lucide-react";
import { api, ApiError } from "../../app/api";
import { useAuth } from "../../app/auth";
import { MarkdownText } from "../../app/MarkdownText";
import { versionLabel } from "../../app/versionLabel";
import type { ThreadItem } from "../analysis/workbenchModel";
import { answerPresentation, answerState, CATEGORY_NAMES, copyChecklist, guidanceCitation, locateSection, partitionCitations, visibleDocuments,
  type Citation, type DocumentCard, type FullDocument, type GuidanceItem, type KnowledgeAnswer } from "./knowledgeWorkbenchModel";
import "../analysis/workbench.css";
import "./knowledgeWorkbench.css";

interface ConsultationMessage { message_id: string; role: string; content: string; result?: KnowledgeAnswer | null; legacy?: boolean }

export function KnowledgePage() {
  const { me } = useAuth();
  const [params, setParams] = useSearchParams();
  const [question, setQuestion] = useState(params.get("prefill") === "1" ? params.get("q") || "" : "");
  const [threads, setThreads] = useState<ThreadItem[]>([]);
  const [messages, setMessages] = useState<ConsultationMessage[]>([]);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [answer, setAnswer] = useState<KnowledgeAnswer | null>(null);
  const [lastQuestion, setLastQuestion] = useState("");
  const [documents, setDocuments] = useState<DocumentCard[]>([]);
  const [libraryDate, setLibraryDate] = useState("");
  const [asOf, setAsOf] = useState("");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [department, setDepartment] = useState("");
  const [tab, setTab] = useState<"history" | "library">("history");
  const [railOpen, setRailOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [libraryLoading, setLibraryLoading] = useState(true);
  const [libraryError, setLibraryError] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(params.get("prefill") === "1" ? "问题已从经营分析带入，请核对后提问。" : "");
  const [fullDocument, setFullDocument] = useState<FullDocument | null>(null);
  const [documentError, setDocumentError] = useState("");
  const [documentLoading, setDocumentLoading] = useState(false);
  const [highlight, setHighlight] = useState<string | null>(null);
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const sequence = useRef(0);
  const documentSequence = useRef(0);
  const threadRef = useRef<string | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const canRead = !!me?.doc_scopes.length;
  const csrf = me?.csrf_token || "";

  const refreshHistory = useCallback(async () => {
    const data = await api<{ threads: ThreadItem[] }>("/api/threads");
    setThreads(data.threads.filter(t => t.workspace === "knowledge"));
  }, []);

  useEffect(() => {
    if (!canRead) { setLibraryLoading(false); return; }
    let ignore = false;
    setLibraryLoading(true); setLibraryError("");
    const search = asOf ? `?as_of=${encodeURIComponent(asOf)}` : "";
    void api<{ documents: DocumentCard[]; resolved_as_of: string }>(`/api/knowledge/library${search}`)
      .then(data => { if (!ignore) { setDocuments(data.documents); setLibraryDate(data.resolved_as_of); } })
      .catch(e => { if (!ignore) { setDocuments([]); setLibraryError(e.message); } })
      .finally(() => { if (!ignore) setLibraryLoading(false); });
    return () => { ignore = true; };
  }, [asOf, canRead]);
  useEffect(() => {
    let ignore = false;
    void refreshHistory().catch(e => { if (!ignore) setNotice(e.message); });
    return () => { ignore = true; sequence.current++; documentSequence.current++; };
  }, [refreshHistory]);

  const openThread = useCallback(async (id: string) => {
    const request = ++sequence.current;
    setBusy(true); setError(""); setNotice(""); setAnswer(null); setMessages([]); setRailOpen(false); setChecked({});
    try {
      const data = await api<{ messages: ConsultationMessage[] }>(`/api/threads/${encodeURIComponent(id)}/messages`);
      if (request !== sequence.current) return;
      const latest = [...data.messages].reverse().find(m => m.role === "assistant");
      const user = [...data.messages].reverse().find(m => m.role === "user");
      setMessages(data.messages); setLastQuestion(user?.content || "");
      setAnswer(latest?.result || (latest ? { answer: latest.content, mode: "answered", citations: [] } : null));
      setAsOf(latest?.result?.as_of || ""); setThreadId(id); threadRef.current = id;
      setParams({ thread: id }, { replace: true });
      if (latest?.legacy) setNotice("此咨询只保留历史文字；核对制度依据请重新提问。");
    } catch (e) {
      if (request !== sequence.current) return;
      setError(e instanceof Error ? e.message : "咨询无法恢复，请重新提问");
      setThreadId(null); threadRef.current = null; setParams({}, { replace: true });
    } finally { if (request === sequence.current) setBusy(false); }
  }, [setParams]);
  useEffect(() => {
    const id = params.get("thread");
    if (id && canRead && id !== threadRef.current) void openThread(id);
  }, [params, openThread, canRead]);

  function newConsultation() {
    sequence.current++; documentSequence.current++; dialog.current?.close(); setBusy(false); setAnswer(null);
    setMessages([]); setThreadId(null); threadRef.current = null; setQuestion(""); setLastQuestion(""); setChecked({});
    setError(""); setNotice(""); setRailOpen(false); setFeedbackOpen(false); setParams({}, { replace: true }); input.current?.focus();
  }

  async function ask(value = question) {
    const text = value.trim();
    if (!text || busy) return;
    const request = ++sequence.current;
    setBusy(true); setError(""); setNotice(""); setFeedbackOpen(false);
    try {
      const data = await api<KnowledgeAnswer>("/api/knowledge/ask", { method: "POST", csrf,
        body: { question: text, ...(threadId ? { thread_id: threadId } : {}), ...(asOf ? { as_of: asOf } : {}) } });
      if (request !== sequence.current) return;
      setAnswer(data); setLastQuestion(text); setQuestion(""); setChecked({});
      setMessages(old => [...old, { message_id: `u-${request}`, role: "user", content: text },
        { message_id: `a-${request}`, role: "assistant", content: data.answer, result: data }]);
      if (data.history_saved && data.thread_id) {
        setThreadId(data.thread_id); threadRef.current = data.thread_id; setParams({ thread: data.thread_id }, { replace: true });
      } else setNotice("本次回答未保存；后续提问将使用最近一次已保存的咨询上下文。");
      void refreshHistory().catch(e => setNotice(e.message));
    } catch (e) {
      if (request !== sequence.current) return;
      setError((e instanceof Error ? e.message : "提问失败") + (answer ? "。本轮未更新，仍显示上次回答。" : ""));
      if (e instanceof ApiError && (e.status === 403 || e.status === 409)) {
        setAnswer(null); setMessages([]); setThreadId(null); threadRef.current = null; setParams({}, { replace: true });
      }
    } finally { if (request === sequence.current) setBusy(false); }
  }

  async function showDocument(doc: DocumentCard | Citation, citation?: Citation) {
    const request = ++documentSequence.current;
    setFullDocument(null); setDocumentError(""); setHighlight(null); setDocumentLoading(true);
    if (!dialog.current?.open) dialog.current?.showModal();
    const versionId = doc.version_id || `${doc.doc_id}@${doc.version}`;
    const when = citation ? answer?.as_of || answer?.version_context?.resolved_as_of || libraryDate : libraryDate;
    const search = new URLSearchParams();
    if (when) search.set("as_of", when);
    if (doc.content_hash) search.set("content_hash", doc.content_hash);
    try {
      const data = await api<FullDocument>(`/api/knowledge/library/${encodeURIComponent(versionId)}?${search}`);
      if (request !== documentSequence.current) return;
      setFullDocument(data); setHighlight(locateSection(data.sections, citation));
    } catch (e) { if (request === documentSequence.current) setDocumentError((e as Error).message); }
    finally { if (request === documentSequence.current) setDocumentLoading(false); }
  }
  useEffect(() => {
    if (highlight && fullDocument) requestAnimationFrame(() => {
      const target = dialog.current?.querySelector<HTMLElement>(`[data-section="${highlight}"]`);
      target?.scrollIntoView({ block: "center" }); target?.focus({ preventScroll: true });
    });
  }, [highlight, fullDocument]);

  async function copyMaterials() {
    if (!answer) return;
    try { await navigator.clipboard.writeText(copyChecklist(answer)); setNotice("清单已复制"); }
    catch { setNotice("复制未成功，请重试或从回答中选择内容。 "); }
  }
  async function report() {
    if (!answer?.result_id || !feedback.trim()) return;
    setFeedbackBusy(true);
    try { await api("/api/feedback", { method: "POST", csrf, body: { result_id: answer.result_id, target: "knowledge", comment: feedback.trim() } }); setFeedbackOpen(false); setFeedback(""); setNotice("问题已提交"); }
    catch (e) { setNotice((e as Error).message); } finally { setFeedbackBusy(false); }
  }

  if (!canRead) return <section className="state-empty"><h2>暂无制度阅读权限</h2><p>请联系管理员确认可读范围。</p></section>;
  const filtered = visibleDocuments(documents, query, category, department);
  const recentThreads = threads.filter(t => !t.needs_reauth);
  const legacyThreads = threads.filter(t => t.needs_reauth);
  const categories = [...new Set(documents.map(d => d.category).filter(Boolean))];
  const departments = [...new Set(documents.map(d => d.owner_dept).filter(Boolean))];
  const supported = (items: GuidanceItem[] = []) => items.filter(item => guidanceCitation(item, answer?.citations || []));
  const steps = supported(answer?.guidance?.steps);
  const materials = supported(answer?.guidance?.materials);
  const turnQuestions = messages.filter(m => m.role === "user");
  const usedDate = answer?.as_of || answer?.version_context?.resolved_as_of;
  const presentation = answer ? answerPresentation(answer) : null;
  const citationGroups = answer ? partitionCitations(answer.answer, answer.citations) : { primary: [], extra: [] };
  const renderCitation = (citation: Citation) => (
    <button
      key={`${citation.version_id || citation.doc_id}-${citation.chunk_id || citation.title}`}
      className="knowledge-citation-button"
      aria-label={`查看依据：${citation.title} ${versionLabel(citation.version)}`}
      onClick={() => void showDocument(citation, citation)}
    >
      <BookOpen size={16} />
      <span>
        <b>{citation.title}</b>
        <small>{versionLabel(citation.version)} · {citation.heading_path?.join(" / ") || citation.effective_range}</small>
        <span className="knowledge-citation-snippet">{citation.snippet}</span>
      </span>
      <ChevronRight size={16} />
    </button>
  );

  const itemSource = (item: GuidanceItem) => {
    const citation = guidanceCitation(item, answer?.citations || []);
    return citation && <button type="button" className="knowledge-inline-cite" onClick={() => void showDocument(citation, citation)} title={citation.title} aria-label={`查看${item.text}的依据`}><BookOpen size={13} />{citation.title}</button>;
  };

  return <section className="analysis-workspace knowledge-workspace" aria-label="制度问答工作台">
    <header className="analysis-heading"><div><h2>制度问答</h2><div className="analysis-context"><span className="badge badge-warn">演示制度</span><span>{libraryDate ? `资料适用日期 ${libraryDate}` : "正在核对制度…"}</span></div></div>
      <button className="analysis-icon rail-toggle" aria-label="切换咨询列表" title="咨询与制度目录" onClick={() => setRailOpen(v => !v)}>{railOpen ? <PanelLeftClose size={19} /> : <PanelLeftOpen size={19} />}</button></header>
    <div className="analysis-layout">
      <aside className={`analysis-rail${railOpen ? " is-open" : ""}`} aria-label="咨询与制度目录">
        <button className="analysis-new" onClick={newConsultation}><MessageSquarePlus size={17} />新建咨询</button>
        <div className="knowledge-rail-tabs" role="tablist" aria-label="咨询侧栏"><button role="tab" aria-selected={tab === "history"} onClick={() => setTab("history")}>最近咨询</button><button role="tab" aria-selected={tab === "library"} onClick={() => setTab("library")}>制度目录</button></div>
        {tab === "history" ? <><nav className="analysis-thread-list">{!recentThreads.length && <p className="muted">暂无最近咨询</p>}{recentThreads.map(t => <button key={t.thread_id} className={threadId === t.thread_id ? "selected" : ""} onClick={() => void openThread(t.thread_id)} title={t.title}><History size={14} /><span>{t.title || "未命名咨询"}</span></button>)}</nav>{!!legacyThreads.length && <details className="analysis-legacy"><summary>旧版咨询 · {legacyThreads.length} 条（需重新提问）</summary><nav className="analysis-thread-list">{legacyThreads.map(t => <button key={t.thread_id} disabled title="旧版咨询缺少完整依赖，请重新提问"><History size={14} /><span>旧版咨询</span><span className="analysis-reauth">需核验</span></button>)}</nav></details>}</> : <div className="knowledge-library">
          <label className="knowledge-search"><Search size={15} /><input aria-label="搜索制度" value={query} onChange={e => setQuery(e.target.value)} placeholder="搜索制度名称" /></label>
          <select aria-label="制度分类" value={category} onChange={e => setCategory(e.target.value)}><option value="">全部分类</option>{categories.map(c => <option key={c} value={c}>{CATEGORY_NAMES[c!] || c}</option>)}</select>
          {departments.length > 0 && <select aria-label="责任部门" value={department} onChange={e => setDepartment(e.target.value)}><option value="">全部部门</option>{departments.map(d => <option key={d} value={d!}>{d}</option>)}</select>}
          {libraryLoading ? <p role="status">正在读取制度…</p> : libraryError ? <p role="alert">{libraryError}</p> : !filtered.length ? <p className="muted">当前条件下没有可读制度</p> : <nav>{filtered.map(doc => <button key={doc.version_id} onClick={() => void showDocument(doc)}><BookOpen size={15} /><span>{doc.title}<small>{versionLabel(doc.version)} · {CATEGORY_NAMES[doc.category || ""] || doc.category}</small></span></button>)}</nav>}
        </div>}
      </aside>
      <div className="analysis-main">
        <div className="knowledge-date"><label>事项日期<input type="date" aria-label="事项日期" value={asOf} onChange={e => setAsOf(e.target.value)} /></label><button type="button" className="btn-ghost" onClick={() => setAsOf("")} disabled={!asOf}>按今日咨询</button></div>
        {error && <div className="analysis-error" role="alert">{error}</div>}
        {notice && <p className="analysis-notice" role="status">{notice}</p>}
        {turnQuestions.length > 1 && <details className="analysis-turn-history"><summary>本次咨询 · {turnQuestions.length} 次提问</summary>{turnQuestions.map(m => <button key={m.message_id} onClick={() => setQuestion(m.content)}>{m.content}</button>)}</details>}
        {answer ? <article className="knowledge-answer" data-testid="knowledge-answer"><div className="analysis-question">{lastQuestion}</div>
          <div className="knowledge-answer-meta"><span className={answer.mode === "answered" ? "badge badge-hit" : "badge badge-warn"}>{answerState(answer.mode)}</span>{usedDate && answer.citations.length > 0 && <span>本次按 {usedDate} 的适用制度回答</span>}
            {answer.execution_kind === "test-double" ? <span>测试模型</span> : answer.execution_kind === "stub" ? <span>未配置真实模型 · 制度摘录</span> : null}</div>
          <div className="knowledge-answer-text">{presentation?.expanded && <p className="knowledge-excerpt-label">相关原文摘录</p>}<MarkdownText text={presentation?.text || answer.answer} />{presentation?.expanded && <details className="knowledge-complete-answer"><summary>查看完整回答与限制</summary><MarkdownText text={presentation.expanded} /></details>}</div>
          {!!steps.length && <section className="knowledge-guidance"><h3>办理步骤</h3><ol>{steps.map((item, i) => <li key={`${item.chunk_id}-${i}`}><span>{item.text}</span>{itemSource(item)}</li>)}</ol></section>}
          {!!materials.length && <section className="knowledge-guidance"><h3>所需材料</h3><ul className="knowledge-materials">{materials.map((item, i) => <li key={`${item.chunk_id}-${i}`}><label><input type="checkbox" checked={!!checked[String(i)]} onChange={e => setChecked(old => ({ ...old, [String(i)]: e.target.checked }))} /><span>{item.text}</span></label>{itemSource(item)}</li>)}</ul></section>}
          {(steps.length > 0 || materials.length > 0) && <button className="btn-secondary knowledge-copy" onClick={() => void copyMaterials()}><Copy size={15} />复制清单</button>}
          {answer.mode === "no_answer" && <p className="knowledge-next-step">请补充制度名称、事项或发生日期，也可以从制度目录查阅原文。</p>}
          {answer.mode === "needs_clarification" && <p className="knowledge-next-step">请补充本次事项的具体条件后继续提问。</p>}
          {answer.next_action?.workspace === "analysis" && me?.capabilities.includes("run_analysis") && <a className="knowledge-inline-cite" href={`/analysis?prefill=1&q=${encodeURIComponent(answer.next_action.question)}`}><ChevronRight size={16} />转到经营分析</a>}
          {!!answer.version_context?.transition_notes?.length && <details className="knowledge-transition"><summary>适用与过渡说明</summary>{answer.version_context.transition_notes.map((note, i) => <p key={i}>{note}</p>)}</details>}
          {!!answer.citations.length && <section className="knowledge-citations"><h3>制度依据</h3>{citationGroups.primary.map(renderCitation)}{!!citationGroups.extra.length && <details className="knowledge-citation-extra"><summary>其他检索结果 · {citationGroups.extra.length} 条</summary><div className="knowledge-citation-extra-list">{citationGroups.extra.map(renderCitation)}</div></details>}</section>}
          {answer.result_id && me?.capabilities.includes("submit_feedback") && <footer className="analysis-result-actions"><button className="btn-ghost" onClick={() => setFeedbackOpen(v => !v)}>指出问题</button></footer>}
          {feedbackOpen && <form className="analysis-feedback" onSubmit={e => { e.preventDefault(); void report(); }}><label>问题描述<textarea aria-label="问题描述" value={feedback} onChange={e => setFeedback(e.target.value)} maxLength={2000} /></label><button disabled={feedbackBusy || !feedback.trim()}>提交反馈</button></form>}
        </article> : <div className="analysis-empty"><h3>查询企业制度</h3><div className="analysis-starters">{documents.slice(0, 3).map(doc => <button key={doc.version_id} disabled={busy} onClick={() => ask(`${doc.title}有哪些规定？`)}>{doc.title}<ChevronRight size={16} /></button>)}</div>{!libraryLoading && !documents.length && <p className="muted">当前没有可读的适用制度，请联系管理员。</p>}</div>}
        <form className="analysis-composer" onSubmit={e => { e.preventDefault(); void ask(); }}>{busy && <div className="analysis-progress" role="status"><LoaderCircle size={15} />正在核对制度依据…</div>}<div><textarea ref={input} aria-label="制度问题" rows={2} placeholder="例如：请病假连续两天需要什么材料？" value={question} onChange={e => setQuestion(e.target.value)} onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void ask(); } }} /><button className="analysis-send" type="submit" aria-label="提问" title="发送问题" disabled={busy || !question.trim()}><ArrowUp size={20} /></button></div></form>
      </div>
    </div>
    <dialog ref={dialog} className="knowledge-document" onClose={() => { documentSequence.current++; setDocumentLoading(false); }}><header><h2>{fullDocument?.title || "制度原文"}</h2><button className="analysis-icon" aria-label="关闭原文" title="关闭原文" onClick={() => dialog.current?.close()}><X size={19} /></button></header>
      {documentLoading ? <p role="status">正在读取授权原文…</p> : documentError ? <p className="analysis-error" role="alert">{documentError}</p> : fullDocument && <><div className="knowledge-document-meta">{versionLabel(fullDocument.version)} · {fullDocument.effective_range}<span>{fullDocument.owner_dept ? `责任部门：${fullDocument.owner_dept}` : ""}</span></div>
        {fullDocument.sections.map(section => <section key={section.id} data-section={section.id} tabIndex={highlight === section.id ? -1 : undefined} className={highlight === section.id ? "knowledge-source-section is-cited" : "knowledge-source-section"}><MarkdownText text={section.text} /></section>)}
        {fullDocument.transition_rule && <footer className="knowledge-document-transition">适用规则：{fullDocument.transition_rule}</footer>}</>}
    </dialog>
  </section>;
}
