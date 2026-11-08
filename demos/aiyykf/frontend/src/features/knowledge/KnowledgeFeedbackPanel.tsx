import React, { useState } from "react";

/**
 * T55: 知识库问答反馈。
 *
 * **三类反馈分别指向三个优化环节** —— 这个区分是整个闭环的前提：
 *
 * | 按钮 | 含义 | 该改什么 |
 * |---|---|---|
 * | 引用不相关 | 召回到了不对的东西 | 召回：BM25 参数 / 分词 / 融合 |
 * | 上下文被切断 | 条款被切碎了 | 切片：策略 / max_chars / overlap |
 * | 口径不对 | 引的版本/制度不对 | 版本：effective_range / transition_rule |
 *
 * **混在一起就只能「凭感觉改参数」** —— 所以这三类必须分开。
 *
 * 提交后反馈**自动进候选评测集**，但**不会**直接变成回归用例：
 * 人工确认并标了金标才会转正。
 */

import {
  KNOWLEDGE_FEEDBACK_KINDS,
  type KnowledgeFeedbackKind,
} from "./knowledgeFeedbackMeta";

export type FeedbackKind = KnowledgeFeedbackKind;

export const FEEDBACK_KINDS = KNOWLEDGE_FEEDBACK_KINDS;
type Props = {
  question: string;
  csrf: string | null;
  citedChunkIds?: string[];
  onSubmitted?: (caseId: string) => void;
};

export function KnowledgeFeedbackPanel({
  question,
  csrf,
  citedChunkIds = [],
  onSubmitted,
}: Props) {
  const [kind, setKind] = useState<FeedbackKind | null>(null);
  const [comment, setComment] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "ok" | "err">("idle");
  const [message, setMessage] = useState("");

  const submit = async () => {
    if (!kind) return;
    if (!csrf) {
      setState("err");
      setMessage("请先登录");
      return;
    }
    setState("sending");
    try {
      const r = await fetch("/api/knowledge/feedback", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrf,
        },
        credentials: "include",
        body: JSON.stringify({
          question,
          kind,
          comment,
          cited_chunk_ids: citedChunkIds,
        }),
      });
      const body = await r.json();
      if (!r.ok) {
        throw new Error(body?.error?.message || "提交失败");
      }
      setState("ok");
      setMessage(body?.message || "已收到");
      onSubmitted?.(body?.candidate?.case_id || "");
    } catch (e) {
      setState("err");
      setMessage(String(e));
    }
  };

  return (
    <div className="panel" data-testid="knowledge-feedback-panel">
      <h3>这条回答有问题？</h3>
      <p className="muted" style={{ marginTop: 0 }}>
        反馈会按类型路由到对应的优化环节，先进候选评测集；
        人工确认并标了金标之后，才会转成回归用例 ——
        之后的每次调参都会跑它。
      </p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        {FEEDBACK_KINDS.map((k) => (
          <button
            key={k.kind}
            type="button"
            className={kind === k.kind ? "mode-btn mode-active" : "mode-btn"}
            title={k.hint}
            onClick={() => setKind(k.kind)}
            data-testid={`feedback-kind-${k.kind}`}
          >
            {k.label}
          </button>
        ))}
      </div>
      {kind ? (
        <p className="muted" style={{ fontSize: 12 }}>
          {FEEDBACK_KINDS.find((k) => k.kind === kind)?.hint}
        </p>
      ) : null}
      <textarea
        value={comment}
        onChange={(e) => setComment(e.target.value)}
        placeholder="补充说明（可选）"
        style={{ width: "100%", minHeight: 60 }}
        data-testid="feedback-comment"
      />
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <button
          type="button"
          className="btn"
          disabled={!kind || state === "sending"}
          onClick={submit}
          data-testid="feedback-submit"
        >
          {state === "sending" ? "提交中…" : "提交反馈"}
        </button>
        {message ? (
          <span
            className="muted"
            style={{ fontSize: 12 }}
            data-testid="feedback-message"
          >
            {message}
          </span>
        ) : null}
      </div>
    </div>
  );
}

export default KnowledgeFeedbackPanel;
