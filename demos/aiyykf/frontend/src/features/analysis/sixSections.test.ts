import { describe, expect, it } from "vitest";
import {
  ensureDisclaimer,
  parseDeduceLines,
  parseSixSections,
  stripListPrefix,
} from "./sixSections";

const SAMPLE = `【结论摘要】
2月期间净收款 80,000.00 元，较 1 月 100,000.00 元下降 20,000.00 元（-20%）；下滑全部来自线上渠道。

【数据明细】
统计周期：2026-02-01 ~ 2026-03-01
期间净收款：80,000.00元｜上月：100,000.00元｜环比-20%

【可视化】
下方柱状图展示渠道净收款变动。

🟡【业务推演 · 潜在风险】
以下为基于现有数据的业务推演预判，属于可能性分析，非确定发生结果，请结合业务实际确认
🟡中风险：线上退款 2 万元（环比 +5,000 元），若延续将侵蚀线上渠道毛利，存在月度渠道考核不达标的可能性。
✅ 建议动作：下钻线上退款明细与原因分布，排查退款集中批次。

【推荐追问】
- 线上退款上升是退款率上升还是订单量减少？
- 2月线上净收款的周度趋势如何？
- 哪些门店贡献了线下的净收款？

【统计口径 ▼】
金额单位：元；净收款=支付成功金额-成功退款金额；期间左闭右开。`;

describe("parseSixSections", () => {
  it("拆出六段结构与追问列表", () => {
    const s = parseSixSections(SAMPLE);
    expect(s).not.toBeNull();
    expect(s!.summary).toContain("80,000.00 元");
    expect(s!.detail).toContain("2026-02-01");
    expect(s!.visualization).toContain("柱状图");
    expect(s!.deduction).toContain("可能性分析");
    expect(s!.methodology).toContain("左闭右开");
    expect(s!.followups).toHaveLength(3);
    expect(s!.followups[0]).toBe("线上退款上升是退款率上升还是订单量减少？");
  });

  it("无①标记时返回 null（回退旧渲染）", () => {
    expect(parseSixSections("随便一段没有分节标记的回答")).toBeNull();
    expect(parseSixSections("")).toBeNull();
  });

  it("模型省略推演块时 deduction 为 null", () => {
    const noDeduce = SAMPLE.split("🟡【业务推演")[0] + "【推荐追问】\n- 只看线上呢？\n\n【统计口径 ▼】\n单位：元。";
    const s = parseSixSections(noDeduce);
    expect(s).not.toBeNull();
    expect(s!.deduction).toBeNull();
  });
});

describe("stripListPrefix（列表标记剥离）", () => {
  it("剥掉真正的列表序号", () => {
    expect(stripListPrefix("- 只看线上呢？")).toBe("只看线上呢？");
    expect(stripListPrefix("• 只看线上呢？")).toBe("只看线上呢？");
    expect(stripListPrefix("1. 只看线上呢？")).toBe("只看线上呢？");
    expect(stripListPrefix("2) 只看线上呢？")).toBe("只看线上呢？");
    expect(stripListPrefix("3、只看线上呢？")).toBe("只看线上呢？");
  });

  it("数字开头的数量词不被误当成序号（回归）", () => {
    // 真实模型输出："- 2 月的支付金额中，线上和线下分别贡献了多少？"
    // 旧正则 /^[-•·\d.)\s]+/ 会吃掉 "2 "，把月份说成 "月"。
    expect(stripListPrefix("- 2 月的支付金额中，线上和线下分别贡献了多少？")).toBe(
      "2 月的支付金额中，线上和线下分别贡献了多少？"
    );
    expect(stripListPrefix("- 2 月退款了多少？")).toBe("2 月退款了多少？");
    expect(stripListPrefix("- 2 月一共下了多少单？")).toBe("2 月一共下了多少单？");
  });

  it("追问段落整体不被截断月份", () => {
    const s = parseSixSections(
      "【结论摘要】2月支付成功金额 100,000 元。\n\n【推荐追问】\n- 2 月的支付金额中，线上和线下分别贡献了多少？\n- 2 月退款了多少？\n\n【统计口径 ▼】\n单位：元。"
    );
    expect(s!.followups).toHaveLength(2);
    expect(s!.followups[0]).toContain("2 月的支付金额");
    expect(s!.followups[1]).toContain("2 月退款了");
  });
});

describe("ensureDisclaimer", () => {
  it("缺失免责句时自动补齐（交付包固定文案）", () => {
    const out = ensureDisclaimer("🟡中风险：存在毛利不达标的可能性。");
    expect(out.startsWith("以下为基于现有数据的业务推演预判")).toBe(true);
  });
  it("已含免责句时不重复追加", () => {
    const line = "以下为基于现有数据的业务推演预判，属于可能性分析，非确定发生结果，请结合业务实际确认\n🟢低风险：指标缓慢偏离。";
    expect(ensureDisclaimer(line)).toBe(line);
  });
});

describe("parseDeduceLines", () => {
  it("识别免责行/分级风险行/建议动作行", () => {
    const s = parseSixSections(SAMPLE)!;
    const lines = parseDeduceLines(s.deduction!);
    expect(lines[0].kind).toBe("disclaimer");
    const risk = lines.find((l) => l.kind === "risk");
    expect(risk && "level" in risk && risk.level).toBe("m");
    expect(risk && "text" in risk && risk.text).toContain("侵蚀线上渠道毛利");
    const action = lines.find((l) => l.kind === "action");
    expect(action && "text" in action && action.text).toContain("下钻线上退款明细");
  });
});

describe("cleanSection（模型 markdown 噪声）", () => {
  it("剥掉 ** 强调星号与节尾散落的 ##", () => {
    const withNoise = `【结论摘要】
2月支付成功金额为 **100,000元**，环比下降。##

【数据明细】
金额 30000 分`;
    const s = parseSixSections(withNoise);
    expect(s!.summary).toBe("2月支付成功金额为 100,000元，环比下降。");
    expect(s!.summary).not.toContain("**");
  });
  it("推演行剥 ** 后正常分级", () => {
    const lines = parseDeduceLines("🟡中风险：存在 **毛利不达标** 的可能性。");
    expect(lines[0]).toMatchObject({ kind: "risk", level: "m" });
    expect(lines[0] && "text" in lines[0] && lines[0].text).toBe(
      "存在 毛利不达标 的可能性。"
    );
  });
});

describe("指标编码兜底替换（交付包：面向用户文字禁编号）", () => {
  it("口径段的 Mxx 替换为中文名", () => {
    const s = parseSixSections(
      "【结论摘要】2月支付订单数下降。\n\n【统计口径 ▼】\n指标：M04 支付订单数、M01 支付成功金额；期间为2月。"
    );
    expect(s!.methodology).toContain("支付订单数");
    expect(s!.methodology).not.toMatch(/\bM\d{2}\b/);
  });
});
