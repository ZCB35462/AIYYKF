import { describe, it, expect } from "vitest";
import { buildPolicyLink, policyHref, readPrefill } from "./policyLink";

describe("T37 跨模块联动：经营分析 → 制度问答", () => {
  it("优先用推荐追问里的第一个（模型对当前结果的自然延伸）", () => {
    const link = buildPolicyLink("2月支付金额是多少？", ["退款口径变过吗？", "分渠道看呢？"]);
    expect(link?.query).toBe("退款口径变过吗？");
    expect(link?.path).toBe("/knowledge");
  });

  it("没有推荐追问时用当前问题", () => {
    const link = buildPolicyLink("2月支付金额是多少？", []);
    expect(link?.query).toBe("2月支付金额是多少？");
  });

  it("没有可用问题时不给链接（不编造问题）", () => {
    expect(buildPolicyLink("", [])).toBeNull();
    expect(buildPolicyLink("   ", ["  "])).toBeNull();
  });

  it("跳过空的推荐追问", () => {
    const link = buildPolicyLink("当前问题", ["", "   ", "真实追问"]);
    expect(link?.query).toBe("真实追问");
  });

  it("跳转链接带 q 与 prefill", () => {
    const link = buildPolicyLink("退款怎么算", []);
    const href = policyHref(link!);
    expect(href).toContain("q=");
    expect(href).toContain("prefill=1");
    expect(href).toContain(encodeURIComponent("退款怎么算"));
  });

  it("中文问题要正确编码", () => {
    const link = buildPolicyLink("退款口径变过吗？", []);
    const href = policyHref(link!);
    expect(href).not.toContain("退款");
    expect(readPrefill(href.split("?")[1]).question).toBe("退款口径变过吗？");
  });

  it("prefill=1 才算预填 —— 用户自己搜 q 不算", () => {
    expect(readPrefill("q=退款").prefilled).toBe(false);
    expect(readPrefill("q=退款&prefill=1").prefilled).toBe(true);
    expect(readPrefill("prefill=1").prefilled).toBe(false);
    expect(readPrefill("").prefilled).toBe(false);
  });

  it("解析出来的问题去掉了首尾空白", () => {
    expect(readPrefill("q=%20%20退款%20%20&prefill=1").question).toBe("退款");
  });
});