// T55: 反馈三类路由的元数据 —— **纯逻辑测试**（前端没有 testing-library，
// 按项目既有约定：组件逻辑抽到独立模块，测模块）。
import { describe, expect, it } from "vitest";
import {
  KNOWLEDGE_FEEDBACK_KINDS,
  REFUSAL_REASONS,
  feedbackLabel,
  feedbackLane,
  feedbackMeta,
  isRefusalReason,
  refusalHint,
} from "./knowledgeFeedbackMeta";

describe("知识库反馈类型", () => {
  it("提供三类反馈", () => {
    expect(KNOWLEDGE_FEEDBACK_KINDS).toHaveLength(3);
  });

  it("三类反馈指向三个不同的优化环节", () => {
    const lanes = KNOWLEDGE_FEEDBACK_KINDS.map((k) => k.lane);
    expect(new Set(lanes).size).toBe(3);
    expect(lanes.sort()).toEqual(["chunking", "retrieval", "versioning"]);
  });

  it("每类都有中文标签和可执行的提示", () => {
    for (const k of KNOWLEDGE_FEEDBACK_KINDS) {
      expect(k.label.length).toBeGreaterThan(0);
      expect(k.hint.length).toBeGreaterThan(4);
    }
  });

  it("提示里点了该改哪个环节", () => {
    const hints = KNOWLEDGE_FEEDBACK_KINDS.map((k) => k.hint).join(" ");
    expect(hints).toContain("召回");
    expect(hints).toContain("切片");
    expect(hints).toContain("版本");
  });

  it("按类型查得到环节和标签", () => {
    expect(feedbackLane("citation_irrelevant")).toBe("retrieval");
    expect(feedbackLane("context_truncated")).toBe("chunking");
    expect(feedbackLane("wrong_version")).toBe("versioning");
    expect(feedbackLabel("citation_irrelevant")).toBe("引用不相关");
  });

  it("未知类型返回 null 而不是瞎猜", () => {
    expect(feedbackMeta("nope" as never)).toBeNull();
    expect(feedbackLane(null)).toBeNull();
    expect(feedbackLabel(undefined)).toBe("未选择");
  });
});

describe("拒答类型", () => {
  it("只有两种拒答", () => {
    expect(REFUSAL_REASONS).toHaveLength(2);
  });

  it("两种拒答的下一步动作不同", () => {
    const a = refusalHint("no_candidate_retrieved");
    const b = refusalHint("insufficient_relevance");
    expect(a).not.toBe(b);
    expect(a).toContain("关键词");
    expect(b).toContain("召回");
  });

  it("未知拒答类型不静默吞掉", () => {
    expect(refusalHint("nope")).toContain("未知拒答类型");
    expect(refusalHint(null)).toBe("");
  });

  it("能判断是不是已知拒答类型", () => {
    expect(isRefusalReason("no_candidate_retrieved")).toBe(true);
    expect(isRefusalReason("insufficient_relevance")).toBe(true);
    expect(isRefusalReason("nope")).toBe(false);
    expect(isRefusalReason(null)).toBe(false);
  });
});
