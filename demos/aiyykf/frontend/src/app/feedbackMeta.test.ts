import { describe, expect, it } from "vitest";

import {
  ROOT_CAUSE_LABELS,
  STATUS_FLOW,
  rootCauseLabel,
  statusIndex,
} from "./feedbackMeta";

describe("feedbackMeta", () => {
  it("orders the five lifecycle states", () => {
    expect(STATUS_FLOW).toEqual([
      "submitted",
      "reviewing",
      "corrected_this_round",
      "shared_pending",
      "published",
    ]);
  });

  it("statusIndex ranks monotonically and rejects unknown states", () => {
    expect(statusIndex("submitted")).toBe(0);
    expect(statusIndex("reviewing")).toBeGreaterThan(statusIndex("submitted"));
    expect(statusIndex("published")).toBe(STATUS_FLOW.length - 1);
    expect(statusIndex("mystery")).toBe(-1);
  });

  it("labels all eight root causes in Chinese with a fallback", () => {
    const codes = [
      "understanding",
      "metric_calculation",
      "data",
      "retrieval",
      "source_applicability",
      "generation",
      "cache_state",
      "permission",
    ];
    for (const c of codes) {
      expect(ROOT_CAUSE_LABELS[c]).toBeTruthy();
      expect(ROOT_CAUSE_LABELS[c]).not.toBe(c);
    }
    expect(rootCauseLabel("whatever")).toContain("未知");
    expect(rootCauseLabel(null)).toBe("—");
  });
});
