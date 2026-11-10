// P7-E：空答案/失败的 fail-loud 展示映射（纯函数，可单测）。
//
// 契约：任何最终答案为空都必须给出明确提示 + 重试入口 ——
// 带错误码用错误码提示；failed 无码也给通用失败提示；
// **任何分支都不得再渲染「（无回答）」空白**。

export const EMPTY_ANSWER_NOTICE =
  "模型返回了空内容（MODEL_EMPTY_ANSWER）：已自动重试仍为空，本次未能生成回答。" +
  "可点「重试」再问一次，或换个问法。";

export const NO_ANSWER_NOTICE =
  "本次未能产出答案（MODEL_NO_ANSWER）：模型未返回内容或请求失败。" +
  "可点「重试」再问一次，或换个问法。";

export const GENERIC_FAILURE_NOTICE =
  "本次回答失败，未能产出答案。可点「重试」再问一次，或换个问法。";

export interface AnswerNotice {
  /** 稳定错误码（可空） */
  code: string | null;
  /** 明确提示文案；空字符串表示正常答案（直接渲染 answer） */
  notice: string;
  /** 是否展示重试入口 */
  showRetry: boolean;
}

export interface AskOutcomeLike {
  state?: string;
  answer?: string | null;
  error?: string | null;
  error_code?: string | null;
  retryable?: boolean;
}

const FAILED_STATES = new Set([
  "failed",
  "denied",
  "budget_exceeded",
  "truncated",
  "ungrounded",
  "empty_answer",
]);

export function answerNotice(result: AskOutcomeLike): AnswerNotice {
  const answer = (result.answer || "").trim();
  if (answer) return { code: null, notice: "", showRetry: false };

  const errText = result.error || "";
  const code =
    result.error_code ||
    (errText.includes("MODEL_EMPTY_ANSWER")
      ? "MODEL_EMPTY_ANSWER"
      : errText.includes("MODEL_NO_ANSWER")
        ? "MODEL_NO_ANSWER"
        : result.state === "empty_answer"
          ? "MODEL_EMPTY_ANSWER"
          : null);
  const showRetry = result.retryable !== false;

  if (code === "MODEL_EMPTY_ANSWER") {
    return { code, notice: EMPTY_ANSWER_NOTICE, showRetry };
  }
  if (code) {
    return {
      code,
      notice: `${NO_ANSWER_NOTICE}（${code}）`,
      showRetry,
    };
  }
  // 无错误码的 failed/异常状态：通用失败提示（禁止「（无回答）」）
  if (FAILED_STATES.has(result.state || "")) {
    return { code: null, notice: GENERIC_FAILURE_NOTICE, showRetry: true };
  }
  // 其余空答案（旧响应/未知状态）：通用无答案提示 + 重试
  return { code: null, notice: GENERIC_FAILURE_NOTICE, showRetry: true };
}
