// L5：chunking.active.config.params 为后端 effective 合并后的生效值，
// 视图必须优先采用 params（否则长度/overlap/heading_path 会显示「—」）。
import { describe, expect, it } from "vitest";

import { buildChunkingView } from "./knowledgeConfigView";

describe("buildChunkingView params merge (L5)", () => {
  it("prefers active.config.params for effective values", () => {
    const view = buildChunkingView({
      active: {
        config: {
          strategy: "S1-heading",
          params: { max_chars: 600, length: 600, overlap: 0, heading_path: true },
        },
        fingerprint: "fp-1",
        source: "baseline",
      },
    });
    expect(view.strategy).toBe("S1-heading");
    expect(view.length).toBe("600");
    expect(view.overlap).toBe("0");
    expect(view.headingPath).toBe("true");
  });

  it("falls back to flat config when params is absent", () => {
    const view = buildChunkingView({
      active: { config: { strategy: "fixed", length: 400, overlap: 40 } },
    });
    expect(view.length).toBe("400");
    expect(view.overlap).toBe("40");
  });

  it("keeps 「—」 when neither params nor flat value is present", () => {
    const view = buildChunkingView({ active: { config: { strategy: "S1-heading", params: {} } } });
    expect(view.length).toBe("—");
    expect(view.overlap).toBe("—");
  });
});
