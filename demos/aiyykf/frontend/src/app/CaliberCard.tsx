// T33 口径卡：答案卡上的「这个数是怎么算的」。
//
// 设计原则：**口径不是模型写的**。
// 这里展示的每一项都来自后端对指标目录的结构化投影（带版本号），
// 前端只负责呈现，不做任何解释性改写。
//
// 面试可以这样讲：
// """模型说的话我不信，我只信结构化字段投影"""。

import React from "react";
import type { CaliberCitation } from "./contracts";
import {
  caliberHistory,
  caliberSummary,
  showableCitations,
} from "../features/analysis/caliberView";
import { VersionBadge } from "./VersionBadge";
import { versionLabel } from "./versionLabel";

/** 口径版本徽章：指标名 + 版本号。
 *
 * T37：统一走共享的 `VersionBadge` —— 经营侧的「指标@版本」
 * 与制度侧的「制度@版本」必须是同一套视觉语言，
 * 否则「两个模块同一套口径叙事」只是嘴上说说。
 */
export function CaliberVersionBadge({ citation }: { citation: CaliberCitation }) {
  const label = citation.name || citation.metric_id;
  return (
    <VersionBadge
      items={[{ label, value: versionLabel(citation.semver) }]}
      title={`口径版本 ${citation.semver}`}
    />
  );
}

/**
 * 口径卡：指标名@版本 + 口径原文 + 纳入/排除清单 + 变更历史。
 * 折叠态只显示一行摘要，展开后显示完整口径。
 *
 * 计划 25 R3（口径单版化）：出数只按当前版；版本链退为「变更历史」展示。
 * 漂移横幅/三选一交互已退场（单版跨期天然可比）。
 */
export function CaliberCard({
  citations,
}: {
  citations: CaliberCitation[];
}) {
  const [open, setOpen] = React.useState(false);
  if (!citations || citations.length === 0) return null;

  const summary = caliberSummary(showableCitations(citations));

  return (
    <section
      className="caliber-card"
      style={{
        border: "1px solid #e5e7eb",
        borderRadius: 8,
        padding: 12,
        margin: "12px 0",
        background: "#f9fafb",
      }}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        style={{
          background: "none",
          border: "none",
          padding: 0,
          cursor: "pointer",
          fontWeight: 600,
          color: "#1f2937",
        }}
      >
        {open ? "▾" : "▸"} 统计口径（{citations.length} 个指标）
      </button>
      <div style={{ color: "#4b5563", fontSize: 13, marginTop: 4 }}>
        {summary}
      </div>

      {open ? (
        <div style={{ marginTop: 10 }}>
          {citations.map((c) => (
            <div
              key={c.metric_id}
              style={{
                borderTop: "1px solid #e5e7eb",
                paddingTop: 10,
                marginTop: 10,
              }}
            >
              <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                <CaliberVersionBadge citation={c} />
                {c.unit ? <span className="badge badge-neutral">单位：{c.unit}</span> : null}
              </div>
              {c.definition ? (
                <div style={{ marginTop: 6, color: "#1f2937" }}>口径：{c.definition}</div>
              ) : null}
              {c.includes.length ? (
                <div style={{ marginTop: 4, color: "#065f46" }}>
                  ✓ 算入：{c.includes.join("、")}
                </div>
              ) : null}
              {c.excludes.length ? (
                <div style={{ marginTop: 4, color: "#991b1b" }}>
                  ✗ 不算：{c.excludes.join("、")}
                </div>
              ) : null}
              {c.grain_note ? (
                <div style={{ marginTop: 4, color: "#4b5563" }}>粒度：{c.grain_note}</div>
              ) : null}
              {c.valid_from ? (
                <div style={{ marginTop: 4, color: "#4b5563" }}>
                  生效期：{c.valid_from} ~ {c.valid_to ?? "至今"}
                </div>
              ) : null}
              {c.change_reason ? (
                <div style={{ marginTop: 4, color: "#92400e" }}>
                  变更原因：{c.change_reason}
                  {c.approved_by ? `（审批人：${c.approved_by}）` : ""}
                </div>
              ) : null}
              {/* 计划 25 R3：口径只出当前版，版本链退为变更历史（条目列表化，可扩展） */}
              {(() => {
                const history = caliberHistory(c);
                return history.length ? (
                  <div style={{ marginTop: 6 }}>
                    <div style={{ color: "#4b5563", fontWeight: 600 }}>变更历史</div>
                    {history.map((h) => (
                      <div key={h.version} style={{ marginTop: 2, color: "#4b5563", fontSize: 13 }}>
                        {h.current ? "●" : "○"} {versionLabel(h.version)}
                        {h.current ? "（当前）" : ""}
                        {h.validFrom ? ` · ${h.validFrom} ~ ${h.validTo ?? "至今"}` : ""}
                        {h.changeReason ? ` · ${h.changeReason}` : ""}
                        {h.approvedBy ? ` · 审批人：${h.approvedBy}` : ""}
                      </div>
                    ))}
                  </div>
                ) : null;
              })()}
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
