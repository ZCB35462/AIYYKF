// T55: 知识库问答反馈的元数据与路由（对应后端 improvement/eval_candidates.py）。
//
// **三类反馈必须指向三个不同的优化环节** —— 这个区分是整个闭环的前提：
// 混在一起就只能「凭感觉改参数」。

export type KnowledgeFeedbackKind =
  | "citation_irrelevant"
  | "context_truncated"
  | "wrong_version";

export type OptimizationLane = "retrieval" | "chunking" | "versioning";

export type FeedbackKindMeta = {
  kind: KnowledgeFeedbackKind;
  label: string;
  lane: OptimizationLane;
  hint: string;
};

export const KNOWLEDGE_FEEDBACK_KINDS: FeedbackKindMeta[] = [
  {
    kind: "citation_irrelevant",
    label: "引用不相关",
    lane: "retrieval",
    hint: "召回的制度不是问的那一条 —— 该调召回（BM25 参数 / 分词 / 融合）",
  },
  {
    kind: "context_truncated",
    label: "上下文被切断",
    lane: "chunking",
    hint: "引的条款被切碎了，前后条件对不上 —— 该调切片策略",
  },
  {
    kind: "wrong_version",
    label: "口径/版本不对",
    lane: "versioning",
    hint: "引的制度版本或适用时点不对 —— 该调版本区间与过渡规则",
  },
];

export function feedbackMeta(
  kind: KnowledgeFeedbackKind | null | undefined,
): FeedbackKindMeta | null {
  if (!kind) return null;
  return (
    KNOWLEDGE_FEEDBACK_KINDS.find((k) => k.kind === kind) || null
  );
}

export function feedbackLane(
  kind: KnowledgeFeedbackKind | null | undefined,
): OptimizationLane | null {
  return feedbackMeta(kind)?.lane ?? null;
}

export function feedbackLabel(
  kind: KnowledgeFeedbackKind | null | undefined,
): string {
  return feedbackMeta(kind)?.label ?? "未选择";
}

// 拒答分两种 —— 用户/运维要知道**下一步该做什么**，不是只知道「没答」
export const REFUSAL_REASONS = [
  "no_candidate_retrieved",
  "insufficient_relevance",
] as const;

export type RefusalReason = (typeof REFUSAL_REASONS)[number];

export const REFUSAL_HINTS: Record<string, string> = {
  no_candidate_retrieved:
    "没有检索到相关条款 —— 换一个更具体的制度关键词再试",
  insufficient_relevance:
    "召回到了候选但相关性不足 —— 这是召回/排序的问题，不是措辞问题",
};

export function refusalHint(reason: string | null | undefined): string {
  if (!reason) return "";
  return REFUSAL_HINTS[reason] || `未知拒答类型（${reason}）`;
}

export function isRefusalReason(
  reason: string | null | undefined,
): reason is RefusalReason {
  return (
    !!reason && (REFUSAL_REASONS as readonly string[]).includes(reason)
  );
}
