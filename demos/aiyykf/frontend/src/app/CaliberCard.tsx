// T33 口径卡：答案卡上的「这个数是怎么算的」。
//
// 设计原则：**口径不是模型写的**。
// 这里展示的每一项都来自后端对指标目录的结构化投影（带版本号），
// 前端只负责呈现，不做任何解释性改写。
//
// 面试可以这样讲：
// """模型说的话我不信，我只信结构化字段投影"""。

import React from "react";
import type { CaliberCitation, DriftWarningView } from "./contracts";
import { caliberSummary, showableCitations } from "../features/analysis/caliberView";
import { VersionBadge } from "./VersionBadge";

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
      items={[{ label, value: `v${citation.semver}` }]}
      title={`口径版本 ${citation.semver}`}
    />
  );
}

/**
 * 口径漂移警告横幅。
 * 跨版本对比时必须**先看到它，再看到数字** —— 两个不同口径的数字直接相减没有意义。
 */
export function DriftWarningBanner({
  warning,
  onResolve,
}: {
  warning: DriftWarningView;
  onResolve?: (optionKey: string) => void;
}) {
  return (
    <div
      className="caliber-drift"
      role="alert"
      style={{
        border: "1px solid #d97706",
        background: "#fff7ed",
        borderRadius: 8,
        padding: 12,
        margin: "12px 0",
      }}
    >
      <div style={{ fontWeight: 600, color: "#92400e" }}>
        ⚠️ 口径变更警告：对比跨过了 {warning.metric_name || warning.metric_id} 的口径变更点
      </div>
      {warning.change_reason ? (
        <div style={{ color: "#7c2d12", marginTop: 6 }}>
          变更原因：{warning.change_reason}
        </div>
      ) : null}
      {warning.change_date ? (
        <div style={{ color: "#7c2d12" }}>变更生效日：{warning.change_date}</div>
      ) : null}
      {warning.approved_by ? (
        <div style={{ color: "#7c2d12" }}>审批人：{warning.approved_by}</div>
      ) : null}
      <div style={{ color: "#7c2d12", marginTop: 6 }}>
        两个数字口径不同，直接比会失真。
      </div>
      {warning.migration_note ? (
        <div style={{ color: "#7c2d12", marginTop: 4 }}>
          迁移说明：{warning.migration_note}
        </div>
      ) : null}
      <div style={{ marginTop: 8, display: "flex", gap: 8, flexWrap: "wrap" }}>
        {warning.options.map((opt) => (
          <button
            key={opt.key}
            type="button"
            className={`badge ${opt.recommended ? "badge-warn" : "badge-neutral"}`}
            style={{ cursor: onResolve ? "pointer" : "default" }}
            onClick={() => onResolve?.(opt.key)}
            title={opt.recommended ? "推荐处理方式" : undefined}
          >
            {opt.label}
            {opt.recommended ? "（推荐）" : ""}
          </button>
        ))}
      </div>
    </div>
  );
}

/**
 * 口径卡：指标名@版本 + 口径原文 + 纳入/排除清单。
 * 折叠态只显示一行摘要，展开后显示完整口径。
 */
export function CaliberCard({
  citations,
  drift,
  onResolveDrift,
}: {
  citations: CaliberCitation[];
  drift?: DriftWarningView | null;
  onResolveDrift?: (optionKey: string) => void;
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
      {drift ? (
        <DriftWarningBanner warning={drift} onResolve={onResolveDrift} />
      ) : null}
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
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
