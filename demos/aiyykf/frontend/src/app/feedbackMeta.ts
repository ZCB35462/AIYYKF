// Feedback lifecycle + root-cause display metadata (mirrors the backend
// FeedbackStatus / RootCause enums from improvement/feedback.py).

export const STATUS_FLOW = [
  "submitted",
  "reviewing",
  "corrected_this_round",
  "shared_pending",
  "published",
] as const;

export const STATUS_LABELS: Record<string, string> = {
  submitted: "已提交",
  reviewing: "复核中",
  corrected_this_round: "本轮已修正",
  shared_pending: "共享待发布",
  published: "已发布",
};

const FALLBACK = "未知分类";

export const ROOT_CAUSE_LABELS: Record<string, string> = {
  understanding: "理解偏差",
  metric_calculation: "指标计算",
  data: "数据问题",
  retrieval: "检索偏差",
  source_applicability: "原文适用",
  generation: "生成偏差",
  cache_state: "缓存状态",
  permission: "权限问题",
};

export function rootCauseLabel(code: string | null): string {
  if (!code) return "—";
  return ROOT_CAUSE_LABELS[code] || `未知分类（${code}）`;
}

export function statusIndex(status: string): number {
  const i = (STATUS_FLOW as readonly string[]).indexOf(status);
  return i;
}
