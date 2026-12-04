// T33 口径展示逻辑（纯函数，便于单测）。
//
// 前端**不做解释性改写**：口径的每一项都来自后端对指标目录的结构化投影。
// 这里只负责「怎么显示」和「能不能显示」。

import type { CaliberCitation } from "../../app/contracts";

/** 口径摘要：指标名@版本，逗号分隔。用于折叠态一行摘要。 */
export function caliberSummary(citations: CaliberCitation[]): string {
  if (!citations || citations.length === 0) return "";
  return citations
    .map((c) => `${c.name || c.metric_id} v${c.semver}`)
    .join("；");
}

/** 一条口径引用是否值得上卡：必须有指标号和版本号。 */
export function isShowableCitation(c: CaliberCitation): boolean {
  return !!c && !!c.metric_id && !!c.semver;
}

/** 过滤出可展示的口径引用。 */
export function showableCitations(citations: CaliberCitation[]): CaliberCitation[] {
  return (citations || []).filter(isShowableCitation);
}

/** 口径版本徽章列表：用于底栏「这个数是哪一版口径算的」。 */
export function versionBadges(
  metricVersions: Record<string, string> | undefined,
  metricNames: Record<string, string>
): Array<{ metric_id: string; label: string; version: string }> {
  if (!metricVersions) return [];
  return Object.entries(metricVersions)
    .filter(([, ver]) => !!ver)
    .map(([metric_id, version]) => ({
      metric_id,
      version,
      label: metricNames[metric_id] || metric_id,
    }));
}

/** 口径变更历史条目（计划 25 R3：只出当前版，历史退为展示信息）。 */
export interface CaliberHistoryEntry {
  version: string;
  current: boolean;
  validFrom: string;
  validTo: string | null;
  changeReason: string;
  approvedBy: string;
}

/** 口径变更历史：当前版一条目起步，列表化布局可随未来历史链扩展。 */
export function caliberHistory(c: CaliberCitation): CaliberHistoryEntry[] {
  if (!c || !c.semver) return [];
  return [
    {
      version: c.semver,
      current: true,
      validFrom: c.valid_from || "",
      validTo: c.valid_to ?? null,
      changeReason: c.change_reason || "",
      approvedBy: c.approved_by || "",
    },
  ];
}
