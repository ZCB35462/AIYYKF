// T35 前端: 制度版本上下文 —— 这份回答按哪一版制度作。
//
// 为什么要有：
//   经营侧问数，数字带口径版本（M02 v1.0.0 / v2.0.0）；
//   制度侧问答，条款也带版本（POL-LEAVE-002 v2.0）。
//   **两个模块必须用同一套词汇** —— 否则「口径一致」这个主张就是空的。
//
// 这一层只做呈现与判断，不做任何制度解释。

import { versionLabel } from "../../app/versionLabel";

export interface VersionRef {
  doc_id: string;
  version: string;
  effective_range: string;
  status: string;
  reason?: string;
}

export interface VersionContext {
  resolved_as_of: string;
  used_versions: VersionRef[];
  stale_refs: VersionRef[];
  transition_notes: string[];
}

/** 版本状态 → 中文标签。未知状态不当成「有效」。 */
export function statusLabel(status: string): string {
  const s = (status || "").trim().toLowerCase();
  if (s === "effective") return "现行有效";
  if (s === "superseded") return "已废止";
  if (s === "draft" || s === "pending") return "草稿/待发布";
  return status || "状态未声明";
}

/** 是否存在不适用的引用 —— 存在就必须在界面上警告。 */
export function hasStaleRefs(vc: VersionContext | null | undefined): boolean {
  return !!vc && Array.isArray(vc.stale_refs) && vc.stale_refs.length > 0;
}

export function usedVersions(vc: VersionContext | null | undefined): VersionRef[] {
  return vc && Array.isArray(vc.used_versions) ? vc.used_versions : [];
}

export function staleRefs(vc: VersionContext | null | undefined): VersionRef[] {
  return vc && Array.isArray(vc.stale_refs) ? vc.stale_refs : [];
}

export function transitionNotes(vc: VersionContext | null | undefined): string[] {
  return vc && Array.isArray(vc.transition_notes) ? vc.transition_notes : [];
}

/** 一句话摘要：这个回答按哪一天、哪几版制度作答。 */
export function versionSummary(vc: VersionContext | null | undefined): string {
  if (!vc || !vc.resolved_as_of) return "";
  const used = usedVersions(vc);
  if (used.length === 0) return `按 ${vc.resolved_as_of} 解析，未匹配到生效版本`;
  const labels = used.map((v) => `${v.doc_id} ${versionLabel(v.version)}`);
  return `按 ${vc.resolved_as_of} 生效版本作答：${labels.join("、")}`;
}

/** 引用是否落在本次生效版本集合里 —— 落在外面就要标出来。 */
export function isStaleCitation(
  vc: VersionContext | null | undefined,
  docId: string,
): boolean {
  return staleRefs(vc).some((v) => v.doc_id === docId);
}
