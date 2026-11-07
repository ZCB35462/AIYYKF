import { describe, expect, it } from "vitest";

import {
  appendChat,
  appendHistory,
  newConversation,
  renameFromQuestion,
} from "./conversations";

const HIST = (start: string) => ({
  metrics: "M01",
  start,
  end: "2026-03-01",
  headline: "支付成功金额 300.00元",
});

describe("conversations", () => {
  it("creates an empty conversation with unique ids", () => {
    let n = 0;
    const rng = () => 0.1;
    const a = newConversation(1000, rng);
    const b = newConversation(1001, () => 0.2);
    n;
    expect(a.history).toEqual([]);
    expect(a.chat).toEqual([]);
    expect(a.id).not.toEqual(b.id);
    expect(a.title).toBe("新会话");
  });

  it("appendHistory moves a repeated query to the top and caps at 8", () => {
    let conv = newConversation(1, () => 0.3);
    for (let i = 0; i < 10; i++) {
      conv = appendHistory(conv, HIST(`2026-02-0${i % 10}`));
    }
    expect(conv.history.length).toBe(8);
    // re-appending an existing entry moves it to the front without growth
    const target = conv.history[5];
    conv = appendHistory(conv, target);
    expect(conv.history.length).toBe(8);
    expect(conv.history[0].start).toBe(target.start);
  });

  it("appendChat appends entries and caps at 10", () => {
    let conv = newConversation(1, () => 0.4);
    for (let i = 0; i < 12; i++) {
      conv = appendChat(conv, {
        question: `q${i}`,
        answer: `a${i}`,
        state: "completed",
        stub: false,
        tools: [],
      });
    }
    expect(conv.chat.length).toBe(10);
    expect(conv.chat[0].question).toBe("q2");
    expect(conv.chat[9].question).toBe("q11");
  });

  it("renameFromQuestion sets the title once, from the first question", () => {
    const conv = newConversation(1, () => 0.5);
    const renamed = renameFromQuestion(conv, "2月支付金额是多少？");
    expect(renamed.title).toBe("2月支付金额是多少？");
    const kept = renameFromQuestion(renamed, "另一个问题");
    expect(kept.title).toBe("2月支付金额是多少？");
  });
});
