// T42b 前端: 数据产品契约卡 —— 这个数从哪来、什么口径版本、过了哪些门禁。
//
// 为什么要有这个:
// BI 报表是给人看的, 人会看口径备注、会质疑数字;
// AI 应用是模型驱动的, 模型从不质疑 —— 它只会很自信地说错。
// 所以契约必须显式: 口径版本 / 质量门禁 / 新鲜度, 三样缺一不可。

import React from "react";
import type { DataProductSummary } from "./contracts";

/** 一张契约卡是否可信：口径版本 / 质量门禁 / 新鲜度三者都要有。 */
export function contractComplete(p: DataProductSummary): boolean {
  return !!p.caliber_version && p.quality_gate.length > 0 && !!p.freshness;
}

export function DataProductCard({ products }: { products: DataProductSummary[] }) {
  const [open, setOpen] = React.useState(false);
  if (!products || products.length === 0) return null;

  const incomplete = products.filter((p) => !contractComplete(p));

  return (
    <section
      className="data-product-card"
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
        {open ? "▾" : "▸"} 数据来源与契约（{products.length} 个数据产品）
      </button>
      {incomplete.length ? (
        <div style={{ color: "#92400e", fontSize: 12.5, marginTop: 4 }}>
          ⚠️ {incomplete.length} 个数据产品的契约不完整（口径版本 / 质量门禁 / 新鲜度缺项）
        </div>
      ) : null}

      {open ? (
        <div style={{ marginTop: 10 }}>
          {products.map((p) => (
            <div
              key={p.id}
              style={{
                borderTop: "1px solid #e5e7eb",
                paddingTop: 10,
                marginTop: 10,
              }}
            >
              <div style={{ fontWeight: 600, fontSize: 13.5 }}>{p.name}</div>
              <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
                {p.domain} · {p.layer} · {p.serving_table} · 粒度 {p.grain}
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 6 }}>
                {p.caliber_versions && p.caliber_versions.length ? (
                  <span
                    className="badge badge-neutral"
                    title="这张数据产品实际服务的全部口径版本"
                  >
                    口径 {p.caliber_versions.join(" / ")}
                  </span>
                ) : p.caliber_version ? (
                  <span className="badge badge-neutral">口径 {p.caliber_version}</span>
                ) : (
                  <span className="badge badge-warn">口径版本未声明</span>
                )}
                {p.freshness ? (
                  <span className="badge badge-neutral">新鲜度 {p.freshness}</span>
                ) : (
                  <span className="badge badge-warn">新鲜度未声明</span>
                )}
                {p.quality_gate.map((code) => (
                  <span key={code} className="badge badge-hit" title="质量门禁规则编号">
                    {code}
                  </span>
                ))}
              </div>
              {p.consumers.length ? (
                <div className="muted" style={{ fontSize: 11.5, marginTop: 6 }}>
                  消费方：{p.consumers.join("、")}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
