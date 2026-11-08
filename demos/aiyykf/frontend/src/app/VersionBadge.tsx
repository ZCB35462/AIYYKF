// 计划 T14 共享版本徽章：数据集/口径/组件版本一组展示。

import React from "react";

export interface VersionItem {
  label: string;
  value: string;
  stale?: boolean;
}

export function VersionBadge({
  items,
  title,
}: {
  items: VersionItem[];
  /** 整组徽章的说明（tooltip）—— 口径版本、制度版本共用。 */
  title?: string;
}) {
  return (
    <span
      style={{
        display: "inline-flex",
        flexWrap: "wrap",
        gap: 6,
        alignItems: "center",
      }}
    >
      {items.map((it) => (
        <span
          key={it.label}
          className={`badge ${it.stale ? "badge-warn" : "badge-neutral"}`}
          title={it.stale ? "可能与当前数据/口径不一致" : title}
        >
          {it.label} {it.value}
          {it.stale ? "（旧）" : ""}
        </span>
      ))}
    </span>
  );
}
