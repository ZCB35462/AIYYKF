// 计划 T14 共享状态组件：StatusPanel({state, message, traceId, onRetry?})。
// 用统一状态表渲染显式状态，不显示空白成功。

import React from "react";
import { statusView } from "./statuses";

export function StatusPanel({
  state,
  message,
  traceId,
  onRetry,
  retryLabel = "重试",
}: {
  state: string;
  message?: string;
  traceId?: string | null;
  onRetry?: () => void;
  retryLabel?: string;
}) {
  const v = statusView(state);
  const noteClass =
    v.tone === "danger"
      ? "note"
      : v.tone === "warn"
        ? "note"
        : "note note-info";
  return (
    <div className={noteClass} role={v.tone === "danger" ? "alert" : "status"}>
      <b>{v.label}</b>
      {message ? <span> — {message}</span> : <span> — {v.next}</span>}
      {traceId ? (
        <div style={{ marginTop: 4, fontSize: 12 }}>
          错误ID：<code>{traceId}</code>
          <span className="hint">（反馈时请提供，与结果分开记录）</span>
        </div>
      ) : null}
      {onRetry ? (
        <div style={{ marginTop: 8 }}>
          <button type="button" className="btn-ghost" onClick={onRetry}>
            {retryLabel}
          </button>
        </div>
      ) : null}
    </div>
  );
}
