import { describe, expect, it } from "vitest";
import { historyDisplayTitle, splitHistoryItems } from "./historyView";

describe("history view", () => {
  it("labels legacy records without inventing a hidden title", () => {
    expect(historyDisplayTitle({ title: "历史需要重新核验", needsReauth: true })).toBe("旧版记录");
    expect(historyDisplayTitle({ title: "2月支付金额", needsReauth: false })).toBe("2月支付金额");
    expect(historyDisplayTitle({ title: " ", needsReauth: false })).toBe("未命名会话");
  });

  it("keeps recoverable records separate from legacy records", () => {
    const split = splitHistoryItems([
      { id: 1, needsReauth: false },
      { id: 2, needsReauth: true },
      { id: 3, needsReauth: false },
    ]);
    expect(split.recoverable.map((item) => item.id)).toEqual([1, 3]);
    expect(split.legacy.map((item) => item.id)).toEqual([2]);
  });
});
