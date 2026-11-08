// T33 口径展示逻辑（纯函数，便于单测）。
//
// 前端**不做解释性改写**：口径的每一项都来自后端对指标目录的结构化投影。
// 这里只负责「怎么显示」和「能不能显示」。

import type { CaliberCitation, DriftWarningView } from "../../app/contracts";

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

/** 漂移警告是否阻断对比 —— 阻断级：没有警告直接出两个裸数字是缺陷。 */
export function driftBlocksComparison(drift: DriftWarningView | null | undefined): boolean {
  if (!drift) return false;
  return drift.blocks_comparison !== false;
}

/** 推荐处理方式（三选一里的 recommended）。 */
export function recommendedDriftOption(
  drift: DriftWarningView | null | undefined
): string | null {
  if (!drift) return null;
  const rec = (drift.options || []).find((o) => o.recommended);
  return rec ? rec.key : null;
}
