import { describe, expect, it } from "vitest";

import {
  appendChat,
  appendHistory,
  clearStoredConversations,
  conversationStorageKey,
  newConversation,
  parseStoredConversations,
  renameFromQuestion,
  serializeConversationMetas,
  serializeConversations,
  toConversationShell,
  toStoredConversations,
} from "./conversations";

import type { Conversation, KVStorage } from "./conversations";

/** 只实现 KVStorage 的假存储：验证只清应用专属 key。 */
class FakeStorage implements KVStorage {
  private map = new Map<string, string>();
  constructor(entries: Record<string, string> = {}) {
    for (const [k, v] of Object.entries(entries)) this.map.set(k, v);
  }
  get length(): number {
    return this.map.size;
  }
  key(index: number): string | null {
    return [...this.map.keys()][index] ?? null;
  }
  removeItem(key: string): void {
    this.map.delete(key);
  }
  keys(): string[] {
    return [...this.map.keys()];
  }
}

/** 含全部敏感字段的样例：question/answer/tools/SQL/行数据/问题派生标题。 */
const SAMPLE = (): Conversation => ({
  id: "conv-1",
  title: "2月支付金额是多少？",
  createdAt: 1700000000000,
  history: [
    {
      metrics: "M01",
      start: "2026-02-01",
      end: "2026-02-28",
      headline: "支付成功金额 300.00元",
    },
  ],
  chat: [
    {
      question: "2月支付金额是多少？",
      answer: "2月支付成功金额为 300.00 元",
      state: "completed",
      stub: false,
      tools: [{ tool: "run_sql", status: "ok", summary: "SELECT pay FROM t" }],
    },
  ],
});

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

describe("conversations persistence", () => {
  it("serialization strips question/answer/tools/SQL and keeps only metadata", () => {
    const s = serializeConversations([SAMPLE()]);
    for (const forbidden of [
      "question",
      "answer",
      "tools",
      "sql",
      "SQL",
      "SELECT",
      "run_sql",
      "300.00",
      "2月支付金额",
      "支付成功金额",
      "headline",
    ]) {
      expect(s).not.toContain(forbidden);
    }
    const parsed = JSON.parse(s) as unknown[];
    expect(parsed).toEqual([
      { id: "conv-1", createdAt: 1700000000000, chatCount: 1, historyCount: 1 },
    ]);
  });

  it("toStoredConversations keeps ids/counts for several conversations", () => {
    const a = SAMPLE();
    const b: Conversation = {
      id: "conv-2",
      title: "新会话",
      createdAt: 2,
      history: [],
      chat: [],
    };
    expect(toStoredConversations([a, b])).toEqual([
      { id: "conv-1", createdAt: 1700000000000, chatCount: 1, historyCount: 1 },
      { id: "conv-2", createdAt: 2, chatCount: 0, historyCount: 0 },
    ]);
  });

  it("storage keys stay isolated per account", () => {
    expect(conversationStorageKey("ops_east")).toBe(
      "aiyykf.conversations.v1:ops_east"
    );
    expect(conversationStorageKey("")).toBe("aiyykf.conversations.v1:anon");
  });

  it("clearStoredConversations removes only app conversation keys", () => {
    const storage = new FakeStorage({
      "aiyykf.conversations.v1:ops_east": "x",
      "aiyykf.conversations.v0:ops_east": "legacy",
      "aiyykf.conversations.v1:ops_west": "y",
      theme: "dark",
      "other.app.key": "keep",
    });
    clearStoredConversations(storage);
    expect(storage.keys().sort()).toEqual(["other.app.key", "theme"]);
  });

  it("clearStoredConversations can scope to one user", () => {
    const storage = new FakeStorage({
      "aiyykf.conversations.v1:ops_east": "x",
      "aiyykf.conversations.v1:ops_west": "y",
      theme: "dark",
    });
    clearStoredConversations(storage, "ops_east");
    expect(storage.keys().sort()).toEqual([
      "aiyykf.conversations.v1:ops_west",
      "theme",
    ]);
  });

  it("legacy full-format entries are stripped to metadata on read (旧答案不复活)", () => {
    // 旧实现把整包会话（含 question/answer/tools/SQL）写进 localStorage
    const legacy = JSON.stringify([SAMPLE()]);
    const metas = parseStoredConversations(legacy);
    expect(metas).toEqual([
      { id: "conv-1", createdAt: 1700000000000, chatCount: 1, historyCount: 1 },
    ]);
    // 重新落盘后旧答案/问题/工具/SQL 不再存在
    const rewritten = serializeConversationMetas(metas);
    for (const forbidden of [
      "300.00",
      "2月支付金额",
      "支付成功金额",
      "run_sql",
      "SELECT",
    ]) {
      expect(rewritten).not.toContain(forbidden);
    }
  });

  it("conversation shells restore without any old content", () => {
    const shell = toConversationShell({
      id: "conv-1",
      createdAt: 1700000000000,
      chatCount: 3,
      historyCount: 1,
    });
    expect(shell.chat).toEqual([]);
    expect(shell.history).toEqual([]);
    const s = JSON.stringify(shell);
    for (const forbidden of ["question", "answer", "tools", "sql", "300.00"]) {
      expect(s).not.toContain(forbidden);
    }
  });

  it("parseStoredConversations tolerates corrupt or non-array payloads", () => {
    expect(parseStoredConversations(null)).toEqual([]);
    expect(parseStoredConversations("{oops")).toEqual([]);
    expect(parseStoredConversations('{"a":1}')).toEqual([]);
    expect(parseStoredConversations('[{"id":123}]')).toEqual([]);
  });
});
