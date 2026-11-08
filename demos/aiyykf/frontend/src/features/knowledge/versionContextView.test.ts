import { describe, it, expect } from "vitest";
import {
  hasStaleRefs,
  isStaleCitation,
  staleRefs,
  statusLabel,
  transitionNotes,
  usedVersions,
  versionSummary,
  type VersionContext,
} from "./versionContextView";

const ctx: VersionContext = {
  resolved_as_of: "2026-11-08",
  used_versions: [
    {
      doc_id: "POL-LEAVE-002",
      version: "2.0",
      effective_range: "2026-01-01/2026-12-31",
      status: "effective",
    },
  ],
  stale_refs: [
    {
      doc_id: "POL-LEAVE-001",
      version: "1.0",
      effective_range: "2025-01-01/2025-12-31",
      status: "superseded",
      reason: "该版本已于 2025-12-31 失效，晚于作答时点",
    },
  ],
  transition_notes: ["POL-LEAVE-002 v2.0 过渡安排：以请假申请提交日判断适用版本"],
};

describe("T35 制度版本上下文", () => {
  it("状态有中文名", () => {
    expect(statusLabel("effective")).toBe("现行有效");
    expect(statusLabel("superseded")).toBe("已废止");
  });

  it("未知状态不当成有效（宁可说不知道）", () => {
    expect(statusLabel("mystery")).toBe("mystery");
    expect(statusLabel("")).toBe("状态未声明");
  });

  it("有废止引用时必须警告", () => {
    expect(hasStaleRefs(ctx)).toBe(true);
    expect(hasStaleRefs(null)).toBe(false);
    expect(hasStaleRefs({ ...ctx, stale_refs: [] })).toBe(false);
  });

  it("用掉和不适用的版本分开", () => {
    expect(usedVersions(ctx).map((v) => v.doc_id)).toEqual(["POL-LEAVE-002"]);
    expect(staleRefs(ctx).map((v) => v.doc_id)).toEqual(["POL-LEAVE-001"]);
  });

  it("摘要说清按哪一天哪一版", () => {
    const s = versionSummary(ctx);
    expect(s).toContain("2026-11-08");
    expect(s).toContain("POL-LEAVE-002");
    expect(s).toContain("v2.0");
  });

  it("没有上下文时摘要为空", () => {
    expect(versionSummary(null)).toBe("");
  });

  it("能判断某个引用是否落在生效集合之外", () => {
    expect(isStaleCitation(ctx, "POL-LEAVE-001")).toBe(true);
    expect(isStaleCitation(ctx, "POL-LEAVE-002")).toBe(false);
  });

  it("过渡安排可读", () => {
    expect(transitionNotes(ctx)).toHaveLength(1);
    expect(transitionNotes(ctx)[0]).toContain("提交日");
  });
});