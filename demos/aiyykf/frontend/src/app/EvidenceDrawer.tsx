// 计划 T14/T15 共享证据抽屉：按 source_id 请求来源，展示标题/版本/适用/范围/高亮摘录。

import React, { useEffect, useRef } from "react";

import type { WorkEvent } from "./contracts";

export interface EvidenceSource {
  source_id: string;
  title: string;
  version?: string;
  effective_range?: string;
  applicable_event?: string;
  read_scope?: string;
  snippet: string;
  highlight?: string;
}

function renderSnippet(src: EvidenceSource) {
  if (!src.highlight || !src.snippet.includes(src.highlight)) {
    return src.snippet;
  }
  const [before, after] = src.snippet.split(src.highlight);
  return (
    <>
      {before}
      <mark className="hl">{src.highlight}</mark>
      {after}
    </>
  );
}

export function EvidenceDrawer({
  open,
  sources,
  events,
  onClose,
  title = "原文依据",
}: {
  open: boolean;
  sources: EvidenceSource[];
  /** V03 执行摘要：只含真实事件与耗时，不含模型思维链。 */
  events?: WorkEvent[];
  onClose: () => void;
  title?: string;
}) {
  const closeRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) return;
    // D4 修复：Esc 关闭 + 打开时聚焦关闭按钮（键盘可达）
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    closeRef.current?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(20, 38, 56, 0.35)",
        display: "flex",
        justifyContent: "flex-end",
        zIndex: 60,
      }}
      onClick={onClose}
      role="dialog"
      aria-label={title}
    >
      <aside
        style={{
          width: 380,
          maxWidth: "92vw",
          background: "var(--panel)",
          height: "100%",
          overflowY: "auto",
          padding: "20px 22px",
          boxSizing: "border-box",
          borderLeft: "1px solid var(--border)",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: 12,
          }}
        >
          <h3 style={{ margin: 0 }}>{title}</h3>
          <button
            type="button"
            className="btn-secondary"
            onClick={onClose}
            ref={closeRef}
          >
            关闭
          </button>
        </div>
        {events && events.length ? (
          <div className="excerpt" style={{ marginBottom: 12 }}>
            <b style={{ fontSize: 13.5 }}>执行摘要（真实事件与耗时）</b>
            <ul style={{ margin: "8px 0 0", paddingLeft: 18, fontSize: 12.5 }}>
              {events.map((e, i) => (
                <li key={`${e.run_id}-${i}`}>
                  {e.stage}
                  {e.status ? ` · ${e.status}` : ""} · {e.duration_ms} ms
                  {typeof e.rows === "number" ? ` · ${e.rows} 行` : ""}
                </li>
              ))}
            </ul>
            <p className="muted" style={{ margin: "6px 0 0", fontSize: 12 }}>
              仅展示真实执行事件与耗时，不展示模型思维链。
            </p>
          </div>
        ) : null}
        {sources.length === 0 ? (
          <div className="state-empty">暂无来源；回答带引用后会在此展示。</div>
        ) : (
          sources.map((s) => (
            <div key={s.source_id} className="excerpt" style={{ marginBottom: 12 }}>
              <b style={{ fontSize: 13.5 }}>{s.title}</b>
              {s.version ? (
                <span className="badge badge-neutral" style={{ marginLeft: 8 }}>
                  {s.version}
                </span>
              ) : null}
              <dl className="kv">
                {s.effective_range ? (
                  <>
                    <dt>生效范围</dt>
                    <dd>{s.effective_range}</dd>
                  </>
                ) : null}
                {s.applicable_event ? (
                  <>
                    <dt>适用事件</dt>
                    <dd>{s.applicable_event}</dd>
                  </>
                ) : null}
                {s.read_scope ? (
                  <>
                    <dt>阅读范围</dt>
                    <dd>{s.read_scope}</dd>
                  </>
                ) : null}
              </dl>
              <div style={{ marginTop: 8 }}>{renderSnippet(s)}</div>
            </div>
          ))
        )}
      </aside>
    </div>
  );
}
