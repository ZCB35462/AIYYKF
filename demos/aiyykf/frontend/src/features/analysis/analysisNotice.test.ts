import { describe, expect, it } from "vitest";

import {
  EMPTY_ANSWER_NOTICE,
  GENERIC_FAILURE_NOTICE,
  answerNotice,
} from "./analysisNotice";

describe("P7-E 空答案 fail-loud 映射", () => {
  it("带错误码：明确提示 + 可重试", () => {
    const out = answerNotice({
      state: "failed",
      answer: "",
      error_code: "MODEL_NO_ANSWER",
      retryable: true,
    });
    expect(out.code).toBe("MODEL_NO_ANSWER");
    expect(out.notice).toContain("重试");
    expect(out.showRetry).toBe(true);
    expect(out.notice).not.toContain("（无回答）");
  });

  it("MODEL_EMPTY_ANSWER 走既有空应答提示", () => {
    const out = answerNotice({
      state: "empty_answer",
      answer: "",
      error: "MODEL_EMPTY_ANSWER：模型返回空内容",
    });
    expect(out.code).toBe("MODEL_EMPTY_ANSWER");
    expect(out.notice).toBe(EMPTY_ANSWER_NOTICE);
    expect(out.showRetry).toBe(true);
  });

  it("failed 无错误码：通用失败提示（不得「（无回答）」）", () => {
    const out = answerNotice({ state: "failed", answer: "" });
    expect(out.code).toBeNull();
    expect(out.notice).toBe(GENERIC_FAILURE_NOTICE);
    expect(out.showRetry).toBe(true);
    expect(out.notice).not.toContain("（无回答）");
  });

  it("未知状态的空答案也有通用提示 + 重试", () => {
    const out = answerNotice({ state: "completed", answer: "" });
    expect(out.notice).toBe(GENERIC_FAILURE_NOTICE);
    expect(out.showRetry).toBe(true);
    expect(out.notice).not.toContain("（无回答）");
  });

  it("非空答案不受影响（直接渲染 answer）", () => {
    const out = answerNotice({ state: "completed", answer: "2 月回款 150.00 元" });
    expect(out.notice).toBe("");
    expect(out.showRetry).toBe(false);
    expect(out.code).toBeNull();
  });

  it("retryable=false 不展示重试", () => {
    const out = answerNotice({
      state: "failed",
      answer: "",
      error_code: "MODEL_NO_ANSWER",
      retryable: false,
    });
    expect(out.showRetry).toBe(false);
  });
});
