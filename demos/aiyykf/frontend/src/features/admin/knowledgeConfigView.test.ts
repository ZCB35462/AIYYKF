// P7-B：检索/切片/上下文配置视图 —— 三块渲染/候选提示/差异/发布态/校验/不清空/指纹。

import { describe, expect, it } from "vitest";

import {
  buildChunkingView,
  buildContextView,
  buildRetrievalView,
  candidateNotice,
  CANDIDATE_NOTICE,
  diffSummary,
  publishOutcomeView,
  saveOutcomeView,
  validateChunkingDraft,
  validateContextDraft,
  validateRetrievalDraft,
} from "./knowledgeConfigView";

const RETRIEVAL = {
  active_profile: "hybrid-v2",
  fingerprint: "fp-retr-9f2c",
  candidate_k: 12,
  packed_k: 8,
  rerank: true,
};

const CHUNKING = {
  active: { strategy: "heading", length: 400, overlap: 60, heading_path: "章/节" },
  strategies_available: ["fixed", "heading", "structure"],
  metrics: { chunks: 128, avg_len: 372 },
  candidate: null,
};

const CONTEXT = {
  layers: ["company", "expense", "leave"],
  token_budget: 8192,
  dedupe: true,
  per_doc_cap: 3,
  active: { layers: ["company", "expense"], token_budget: 8192, dedupe: true, per_doc_cap: 3 },
  candidate: null,
};

describe("检索/切片/上下文三块渲染", () => {
  it("检索块：profile/candidate_k/packed_k/rerank", () => {
    const v = buildRetrievalView(RETRIEVAL);
    expect(v.profile).toBe("hybrid-v2");
    expect(v.candidateK).toBe("12");
    expect(v.packedK).toBe("8");
    expect(v.rerank).toBe(true);
  });

  it("指纹展示：缺失显示 —", () => {
    expect(buildRetrievalView(RETRIEVAL).fingerprint).toBe("fp-retr-9f2c");
    expect(buildRetrievalView({ active_profile: "x" }).fingerprint).toBe("—");
  });

  it("切片块：策略/长度/overlap/heading_path/统计", () => {
    const v = buildChunkingView(CHUNKING);
    expect(v.strategy).toBe("heading");
    expect(v.length).toBe("400");
    expect(v.overlap).toBe("60");
    expect(v.headingPath).toBe("章/节");
    expect(v.strategies).toEqual(["fixed", "heading", "structure"]);
    expect(v.metricsText).toContain("chunks: 128");
  });

  it("上下文块：层开关/预算/每文档上限/去重", () => {
    const v = buildContextView(CONTEXT);
    expect(v.layers.map((l) => l.id)).toEqual(["company", "expense", "leave"]);
    expect(v.layers.map((l) => l.enabled)).toEqual([true, true, false]);
    expect(v.tokenBudget).toBe("8192");
    expect(v.perDocCap).toBe("3");
    expect(v.dedupe).toBe(true);
  });
});

describe("候选与发布", () => {
  it("候选未发布提示：候选存在 → 需发布才生效", () => {
    const pending = buildChunkingView({ ...CHUNKING, candidate: { length: 500 } });
    expect(pending.candidatePending).toBe(true);
    expect(candidateNotice(pending.candidatePending)).toBe("候选 → 需发布才生效");
    expect(candidateNotice(buildChunkingView(CHUNKING).candidatePending)).toBe("");
    expect(CANDIDATE_NOTICE).toContain("需发布才生效");
  });

  it("发布前差异摘要：只列变更项", () => {
    const lines = diffSummary(
      { strategy: "heading", length: 400, overlap: 60 },
      { strategy: "heading", length: 500, overlap: 60 },
    );
    expect(lines).toEqual(["length: 400 → 500"]);
    expect(diffSummary({ a: 1 }, { a: 1 })).toEqual([]);
  });

  it("发布成功/失败态", () => {
    const ok = publishOutcomeView(true, "");
    expect(ok.ok).toBe(true);
    expect(ok.tone).toBe("hit");
    const bad = publishOutcomeView(false, "发布失败：无候选");
    expect(bad.ok).toBe(false);
    expect(bad.tone).toBe("warn");
    expect(bad.message).toBe("发布失败：无候选");
  });
});

describe("前端校验与保存", () => {
  it("非法值前端校验：切片/上下文/检索", () => {
    expect(
      validateChunkingDraft(
        { strategy: "heading", length: "400", overlap: "60", headingPath: "" },
        ["fixed", "heading"],
      )
    ).toEqual([]);
    expect(validateChunkingDraft({ strategy: "x", length: "0", overlap: "a", headingPath: "" }, ["heading"])).toHaveLength(3);
    expect(validateChunkingDraft({ strategy: "heading", length: "400", overlap: "400", headingPath: "" }, ["heading"])[0]).toContain("overlap");
    expect(validateContextDraft({ layers: [], tokenBudget: "0", perDocCap: "3", dedupe: true }).length).toBeGreaterThan(0);
    expect(validateContextDraft({ layers: ["company"], tokenBudget: "8192", perDocCap: "2", dedupe: false })).toEqual([]);
    expect(validateRetrievalDraft({ profile: "", candidateK: "x", packedK: "8", rerank: true }).length).toBeGreaterThan(0);
  });

  it("保存失败/成功都不清空表单", () => {
    const draft = { strategy: "heading", length: "500", overlap: "60", headingPath: "章/节" };
    const failed = saveOutcomeView(draft, false, "保存失败：服务端拒绝");
    expect(failed.draft).toEqual(draft); // 失败不清空
    expect(failed.outcome.ok).toBe(false);
    expect(failed.outcome.message).toContain("保存失败");
    const saved = saveOutcomeView(draft, true, "");
    expect(saved.draft).toEqual(draft); // 成功也不清空（候选继续可改）
    expect(saved.outcome.message).toBe(CANDIDATE_NOTICE);
  });
});
