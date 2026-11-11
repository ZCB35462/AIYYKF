// L4：索引与切块真数据视图 —— 结构/一致性徽标/重建对比/空态/示例常量清零。

// vitest（node 环境）提供 fs/url；tsc 未装 @types/node，用 ts-ignore 压制
// @ts-ignore
import { readFileSync } from "fs";
// @ts-ignore
import { fileURLToPath } from "url";

import { describe, expect, it } from "vitest";

import {
  buildIndexingView,
  INDEX_EMPTY_TEXT,
  reindexNotice,
} from "./DocumentsMetricsPage";

const CHUNKING = {
  active: {
    config: { strategy: "heading", length: 500, overlap: 60, heading_path: "章/节" },
    fingerprint: "fp-cfg-1",
    release_id: "rel-9",
    source: "assets",
  },
  candidate: null,
  strategies_available: ["fixed", "heading"],
  metrics: { chunks: 128, avg_chars: 372, overlong_chunks: 3, max_chars: 800 },
};

const INDEX_STATUS = {
  fingerprint: "fp-idx-77",
  stored_fingerprint: "fp-idx-77",
  consistent: true,
  chunks: 128,
  points: 126,
  last_error: null,
  last_built_at: "2026-11-11T08:00:00",
};

describe("L4：索引与切块结构渲染", () => {
  it("切片配置 + 切块统计 + 索引状态（含嵌套 config 形状）", () => {
    const v = buildIndexingView(CHUNKING, INDEX_STATUS, "", false);
    expect(v.kind).toBe("ready");
    expect(v.strategy).toBe("heading");
    expect(v.length).toBe("500");
    expect(v.overlap).toBe("60");
    expect(v.headingPath).toBe("章/节");
    expect(v.chunksMetric).toBe("128");
    expect(v.avgChars).toBe("372");
    expect(v.overlongChunks).toBe("3");
    expect(v.maxChars).toBe("800");
    expect(v.fingerprint).toBe("fp-idx-77");
    expect(v.indexChunks).toBe("128");
    expect(v.points).toBe("126");
    expect(v.lastBuiltAt).toBe("2026-11-11T08:00:00");
    expect(v.lastError).toBe("—");
  });

  it("P7-B 兼容：active 平铺形状同样可读", () => {
    const flat = buildIndexingView(
      { active: { strategy: "fixed", length: 400, overlap: 60, heading_path: "" } },
      INDEX_STATUS,
      "",
      false
    );
    expect(flat.strategy).toBe("fixed");
    expect(flat.length).toBe("400");
  });

  it("一致性徽标：一致/不一致/未生成", () => {
    const ok = buildIndexingView(CHUNKING, INDEX_STATUS, "", false);
    expect(ok.consistencyText).toBe("一致");
    expect(ok.consistencyTone).toBe("hit");
    const bad = buildIndexingView(CHUNKING, { ...INDEX_STATUS, consistent: false }, "", false);
    expect(bad.consistencyText).toBe("不一致");
    expect(bad.consistencyTone).toBe("warn");
    const none = buildIndexingView(CHUNKING, { chunks: 1 }, "", false);
    expect(none.consistencyText).toBe("未生成");
    expect(none.consistencyTone).toBe("neutral");
    expect(none.consistent).toBeNull();
  });

  it("重建结果前后对比（chunks/points/指纹/耗时）", () => {
    const notice = reindexNotice(
      { chunks: "128", points: "126", fingerprint: "fp-idx-77" },
      { chunks: 130, points: 130, fingerprint: "fp-idx-88", duration_ms: 842 }
    );
    expect(notice).toContain("chunks 128 → 130");
    expect(notice).toContain("points 126 → 130");
    expect(notice).toContain("fp-idx-88");
    expect(notice).toContain("842 ms");
  });

  it("空态「未接入」与失败/加载三态", () => {
    const empty = buildIndexingView(null, null, "", false);
    expect(empty.kind).toBe("empty");
    expect(INDEX_EMPTY_TEXT).toBe("未接入");
    expect(buildIndexingView(null, null, "", true).kind).toBe("loading");
    expect(buildIndexingView(null, null, "无权访问", false).kind).toBe("error");
    // 只有一侧有数据也算接入
    expect(buildIndexingView(CHUNKING, null, "", false).kind).toBe("ready");
  });

  it("示例常量与「设计示例」徽标零残留（源码级）", () => {
    const src = readFileSync(
      fileURLToPath(new URL("./DocumentsMetricsPage.tsx", import.meta.url)),
      "utf8"
    );
    for (const gone of ["CHUNK_PROFILES", "固定窗口", "结构切块", "实验参数", "设计示例", "400 tokens"]) {
      expect(src).not.toContain(gone);
    }
  });
});
