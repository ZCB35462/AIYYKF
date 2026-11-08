// T35 前端: 制度版本上下文卡 —— 与经营侧口径卡同一套视觉语言。

import React from "react";
import {
  hasStaleRefs,
  staleRefs,
  statusLabel,
  transitionNotes,
  usedVersions,
  versionSummary,
  type VersionContext,
} from "./versionContextView";

export function VersionContextCard({
  context,
}: {
  context: VersionContext | null | undefined;
}) {
  if (!context || !context.resolved_as_of) return null;

  const used = usedVersions(context);
  const stale = staleRefs(context);
  const notes = transitionNotes(context);
  const warn = hasStaleRefs(context);

  return (
    <section
      className="version-context-card"
      style={{
        border: "1px solid var(--border)",
        borderRadius: 6,
        padding: "10px 12px",
        marginBottom: 10,
      }}
    >
      <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 6 }}>
        制度版本上下文
      </div>
      <div className="muted" style={{ fontSize: 12.5 }}>
        {versionSummary(context)}
      </div>

      {used.length ? (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 8 }}>
          {used.map((v) => (
            <span
              key={v.doc_id}
              className="badge badge-neutral"
              title={`生效区间 ${v.effective_range}`}
            >
              {v.doc_id} v{v.version} · {statusLabel(v.status)}
            </span>
          ))}
        </div>
      ) : null}

      {warn ? (
        <div
          style={{
            marginTop: 8,
            padding: "8px 10px",
            borderRadius: 4,
            background: "#fff7ed",
            border: "1px solid #fdba74",
            color: "#9a3412",
            fontSize: 12.5,
          }}
        >
          <strong>⚠️ 有 {stale.length} 个被引用的版本在本次作答时点并非现行有效</strong>
          <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
            {stale.map((v) => (
              <li key={v.doc_id}>
                {v.doc_id} v{v.version}
                {v.reason ? ` —— ${v.reason}` : ""}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {notes.length ? (
        <div style={{ marginTop: 8, fontSize: 12.5 }}>
          {notes.map((n, i) => (
            <div key={i} className="muted">
              过渡安排：{n.replace(/^\S+ v\S+ 过渡安排：/, "")}
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}