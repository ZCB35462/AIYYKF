/**
 * 六段式回答范式解析（ChatBI改造交付包 V1.1）：
 * ①结论摘要 → ②数据明细 → ③可视化 → 🟡业务推演·潜在风险 → ⑤推荐追问 → ⑥统计口径。
 * 模型按 system prompt 用固定标记分节；本解析器把纯文本拆成结构化区块，
 * 事实区（①②③）与推演区（④）强制隔离渲染。
 */

export type SixSections = {
  summary: string;
  detail: string;
  visualization: string;
  /** 无推演区块（模型隐藏/开关关闭）时为 null */
  deduction: string | null;
  followups: string[];
  methodology: string;
};

// 【业务推演 · 潜在风险】/【统计口径 ▼】含空白与符号，标记匹配放宽；
// 🟡 前缀属于推演标记本身，不留在上一段（可视化）句尾
const SECTION_RE =
  /(【结论摘要】|【数据明细】|【可视化】|🟡?【业务推演[^】]*】|【推荐追问】|【统计口径[^】]*】)/g;

const DEDUCTION_DISCLAIMER =
  "以下为基于现有数据的业务推演预判，属于可能性分析，非确定发生结果，请结合业务实际确认";

/** 推演区块首行若无免责句则补上（交付包固定免责句要求）。 */
export function ensureDisclaimer(deduction: string): string {
  const text = deduction.trim();
  if (!text) return `${DEDUCTION_DISCLAIMER}\n`;
  return text.includes("可能性分析") ? text : `${DEDUCTION_DISCLAIMER}\n${text}`;
}

// 指标编号 → 中文名（与目录接口同源；交付包规则：面向用户文字禁用编号，
// 模型漏改时此处兜底替换）
export const METRIC_ZH: Record<string, string> = {
  M01: "支付成功金额",
  M02: "成功退款金额",
  M03: "期间净收款",
  M04: "支付订单数",
  M05: "支付客户数",
  M06: "支付订单客单价",
  M08: "采购下单量",
  M09: "客户履约发出量",
  M12: "验收收货量",
  M14: "实存量",
  M15: "可售实存量",
  M20: "采购退供量",
  M21: "报损量",
};

/** 段内文本清理：剥 markdown 强调星号与节尾散落的 "##"（模型常写 "## 【数据明细】"，标记切分后 ## 落在上一段尾）；
 *  指标编号 Mxx 替换为中文名。 */
function cleanSection(text: string): string {
  return text
    .replace(/\*\*/g, "")
    .replace(/\bM\d{2}\b/g, (m) => METRIC_ZH[m] || m)
    .replace(/\s*#+\s*$/, "")
    .split("\n")
    .filter((l) => !/^\s*#{1,6}\s*$/.test(l))
    .join("\n")
    .trim();
}

/** 剥离行首列表标记（"- " / "• " / "1. " / "2) "）。
 *
 *  数字序号必须紧跟 . ) 、 才是序号——否则 "2 月的支付金额…" 会被误当成
 *  第 2 条而吃掉开头的 "2 "，把月份说成 "月"。真实模型输出的追问句
 *  以 "2 月…" 这类数量词开头很常见，不能靠"数字开头即序号"来判断。 */
export function stripListPrefix(line: string): string {
  return line
    .replace(/^[-•·]\s+/, "")
    .replace(/^\d{1,2}\s*[.)、,，]\s*/, "");
}

/** 解析失败（无①标记）返回 null，调用方回退旧渲染。 */
export function parseSixSections(text: string): SixSections | null {
  if (!text || !text.includes("【结论摘要】")) return null;
  const parts = text.split(SECTION_RE);
  const get = (markerRe: RegExp): string => {
    for (let i = 1; i < parts.length - 1; i += 2) {
      if (markerRe.test(parts[i])) return cleanSection(parts[i + 1] || "");
    }
    return "";
  };
  const deductionRaw = get(/^🟡?【业务推演/);
  const followRaw = get(/^【推荐追问】$/);
  const followups = followRaw
    .split("\n")
    .map((l) => stripListPrefix(l).trim())
    .filter((l) => l.length > 4 && !l.startsWith("【"));
  return {
    summary: get(/^【结论摘要】$/),
    detail: get(/^【数据明细】$/),
    visualization: get(/^【可视化】$/),
    deduction: deductionRaw ? ensureDisclaimer(deductionRaw) : null,
    followups,
    methodology: get(/^【统计口径/),
  };
}

/** 推演区块逐行分级：🔴高/🟡中/🟢低风险行、✅建议动作行、免责行。 */
export type DeduceLine =
  | { kind: "disclaimer"; text: string }
  | { kind: "risk"; level: "h" | "m" | "g"; text: string }
  | { kind: "action"; text: string }
  | { kind: "plain"; text: string };

export function parseDeduceLines(deduction: string): DeduceLine[] {
  return deduction
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean)
    // 真实模型输出可能带弹头前缀（"- 🟡中风险｜…"），先剥掉再识别分级
    .map((raw): DeduceLine => {
      const line = raw.replace(/^[-•·]\s*/, "").replace(/\*\*/g, "");
      if (line.includes("可能性分析，非确定发生结果")) {
        return { kind: "disclaimer", text: line };
      }
      if (line.startsWith("🔴")) return { kind: "risk", level: "h", text: line.replace(/^🔴【?高?风险】?[:：｜]?\s*/, "").trim() };
      if (line.startsWith("🟡")) return { kind: "risk", level: "m", text: line.replace(/^🟡【?中?风险】?[:：｜]?\s*/, "").trim() };
      if (line.startsWith("🟢")) return { kind: "risk", level: "g", text: line.replace(/^🟢【?低?风险】?[:：｜]?\s*/, "").trim() };
      if (/^[✅√]|^建议动作/.test(line)) return { kind: "action", text: line.replace(/^[✅√]\s*/, "") };
      return { kind: "plain", text: line };
    });
}
