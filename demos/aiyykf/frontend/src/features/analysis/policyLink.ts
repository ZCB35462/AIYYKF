// T37 跨模块联动：把「经营分析里的发现」带到「制度问答」去问。
//
// 设计约束（07 计划已裁定）：
//   两个模块**不互调 Agent**，保持边界。
//   这里做的是**预填跳转**：分析页把问题带过去，制度页独立作答。
//   显式预填必须让用户知道「这个问题是从哪来的」，
//   否则看起来像两个模块本来就连着，那是假的。

export interface PolicyLinkTarget {
  path: string;
  query: string;
  label: string;
}

/** 从经营分析里挑出最该拿去问制度的那个问题。
 *
 * 规则：优先用推荐追问里的第一个（它通常是模型对当前结果的自然延伸），
 * 没有就用当前问题本身。**不编造问题** —— 没有就是没有。
 */
export function buildPolicyLink(
  currentQuestion: string,
  followups: string[],
): PolicyLinkTarget | null {
  const q = (followups.find((f) => f && f.trim()) || currentQuestion || "").trim();
  if (!q) return null;
  return {
    path: "/knowledge",
    query: q,
    label: "查相关制度",
  };
}

/** 生成带预填参数的跳转链接。 */
export function policyHref(target: PolicyLinkTarget): string {
  return `${target.path}?q=${encodeURIComponent(target.query)}&prefill=1`;
}

/** 制度页收到的预填参数。prefill=1 才算预填 ——
 * 否则用户自己搜「q=xxx」也不该被当成预填。
 */
export interface PrefillState {
  question: string;
  prefilled: boolean;
}

export function readPrefill(search: string): PrefillState {
  const params = new URLSearchParams(search || "");
  const q = (params.get("q") || "").trim();
  const prefilled = params.get("prefill") === "1" && !!q;
  return { question: q, prefilled };
}