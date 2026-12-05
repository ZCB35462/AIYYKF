import { describe, expect, it } from "vitest";
import { versionBody, versionLabel } from "./versionLabel";

describe("versionLabel", () => {
  it("does not duplicate an existing v prefix", () => {
    expect(versionLabel("v1.4")).toBe("v1.4");
    expect(versionLabel("V2.0")).toBe("v2.0");
    expect(versionLabel("vv1.4")).toBe("v1.4");
  });

  it("adds one prefix to metric semvers", () => {
    expect(versionLabel("1.0.0")).toBe("v1.0.0");
    expect(versionLabel("2.0")).toBe("v2.0");
  });

  it("handles empty values and body-only labels", () => {
    expect(versionLabel(null)).toBe("");
    expect(versionLabel("  ")).toBe("");
    expect(versionBody("v1.4")).toBe("1.4");
    expect(versionBody("1.0.0")).toBe("1.0.0");
  });
});
