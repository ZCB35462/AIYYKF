// T42 前端: 质量规则库视图 —— 规则编号 / 级别 / 理由。
//
// 为什么要有这个:
// 规则没有编号就没法被引用, 没有级别就没法谈门禁, 没有理由就没法解释
// 「这个候选为什么被激活拦住」。这一层把三样都摆出来。

export interface QualityRuleView {
  code: string;
  name: string;
  category: string;
  severity: "blocker" | "warning" | "info" | string;
  expression: string;
  rationale: string;
  on_fail: string;
  blocks_activation: boolean;
}

export interface DataStandardView {
  code: string;
  name: string;
  domain: string;
  rule: string;
  applies_to: string[];
  severity: string;
  rationale: string;
}

export interface QualityRuleIndex {
  version: string;
  updated_at: string;
  standards: DataStandardView[];
  rules: QualityRuleView[];
  severity_counts: Record<string, number>;
}

/** 严重级别的展示信息 —— 中文名 + 徽章色调 + 是否阻断激活。 */
export const SEVERITY_VIEW: Record<
  string,
  { label: string; tone: "danger" | "warn" | "info" | "neutral"; blocking: boolean }
> = {
  blocker: { label: "阻断", tone: "danger", blocking: true },
  warning: { label: "告警", tone: "warn", blocking: false },
  info: { label: "提示", tone: "info", blocking: false },
};

export function severityView(severity: string) {
  return (
    SEVERITY_VIEW[String(severity || "").toLowerCase()] || {
      label: String(severity || "未知"),
      tone: "neutral" as const,
      blocking: false,
    }
  );
}

/** 阻断激活的规则 —— 这些不过，数据集就不能上线。 */
export function blockingRules(index: QualityRuleIndex | null): QualityRuleView[] {
  if (!index) return [];
  return (index.rules || []).filter((r) => r.blocks_activation);
}

/** 按级别分组，顺序固定为 阻断 → 告警 → 提示。 */
export function rulesBySeverity(
  index: QualityRuleIndex | null
): Array<{ severity: string; rules: QualityRuleView[] }> {
  if (!index) return [];
  const order = ["blocker", "warning", "info"];
  const out: Array<{ severity: string; rules: QualityRuleView[] }> = [];
  for (const level of order) {
    const items = (index.rules || []).filter(
      (r) => String(r.severity || "").toLowerCase() === level
    );
    if (items.length) out.push({ severity: level, rules: items });
  }
  return out;
}

/** 按类别分组（用于「这条规则管什么」）。 */
export function ruleCategories(index: QualityRuleIndex | null): string[] {
  if (!index) return [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const r of index.rules || []) {
    const c = r.category || "未分类";
    if (!seen.has(c)) {
      seen.add(c);
      out.push(c);
    }
  }
  return out;
}

/** 规则摘要文本：编号 + 名称 + 级别。 */
export function ruleSummary(rule: QualityRuleView): string {
  const sev = severityView(rule.severity);
  return `${rule.code} ${rule.name}（${sev.label}）`;
}
