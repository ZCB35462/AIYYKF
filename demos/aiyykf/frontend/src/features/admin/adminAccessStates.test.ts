// 小修：403 ≠ 无数据 —— 无权限显式文案、200 空才是暂无数据、403 不渲染内容。

import { describe, expect, it } from "vitest";

import {
  buildDocumentsView,
  buildIndexingView,
  buildSubjectsView,
  DOC_FORBIDDEN_TEXT,
  EMPTY_CATEGORY_TEXT,
  INDEX_FORBIDDEN_TEXT,
  normalizeAdminError,
  SUBJECTS_FORBIDDEN_TEXT,
} from "./DocumentsMetricsPage";

const FORBIDDEN = { status: 403, message: "无权访问" };

const DOCS_PAYLOAD = {
  pack: "enterprise-v1",
  doc_count: 1,
  categories: [
    {
      category: "公司制度",
      count: 1,
      docs: [
        {
          doc_id: "DOC-1",
          title: "制度1",
          version: "1.0",
          status: "生效",
          owner_dept: "管理部",
          effective_range: "2026-01-01/2026-12-31",
          doc_type: "制度",
          read_scopes: ["employee"],
        },
      ],
    },
  ],
};

const SUBJECTS_PAYLOAD = [
  {
    subject: "sales_received",
    name: "销售回款",
    grain: "明细",
    publishable: true,
    limitations: [],
    metrics: [],
    dimensions: [],
  },
];

describe("403 → 无权限文案（不是空目录）", () => {
  it("制度文档：403 → 无权查看制度目录，不显示「暂无文档」", () => {
    const view = buildDocumentsView(null, FORBIDDEN, false);
    expect(view.kind).toBe("forbidden");
    expect(view.notice).toBe(DOC_FORBIDDEN_TEXT);
    expect(view.notice).not.toContain("暂无");
  });

  it("403 时不渲染分类树/表格（模型侧：非 ready 且无分类行）", () => {
    const view = buildDocumentsView(DOCS_PAYLOAD, FORBIDDEN, false);
    // 页面只在 kind === "ready" 时渲染分类树/表格/详情
    expect(view.kind).not.toBe("ready");
    expect(view.categories).toEqual([]);
    expect(view.docCount).toBe(0);
  });

  it("其它 tab 403 同理：主题与指标 / 索引与切块", () => {
    const subj = buildSubjectsView(SUBJECTS_PAYLOAD, FORBIDDEN, false);
    expect(subj.kind).toBe("forbidden");
    expect(subj.notice).toBe(SUBJECTS_FORBIDDEN_TEXT);
    expect(subj.subjects).toEqual([]);
    const idx = buildIndexingView(
      { active: { strategy: "heading" } },
      { chunks: 5 },
      FORBIDDEN,
      false
    );
    expect(idx.kind).toBe("forbidden");
    expect(idx.notice).toBe(INDEX_FORBIDDEN_TEXT);
  });
});

describe("200 空 → 暂无数据文案", () => {
  it("制度文档 200 空 → 「该分类暂无文档」；主题/索引各有自己的空态", () => {
    const docs = buildDocumentsView({}, "", false);
    expect(docs.kind).toBe("empty");
    expect(docs.notice).toBe(EMPTY_CATEGORY_TEXT);
    const subj = buildSubjectsView([], "", false);
    expect(subj.kind).toBe("empty");
    expect(subj.notice).toBe("暂无企业主题");
    const idx = buildIndexingView(null, null, "", false);
    expect(idx.kind).toBe("empty");
    expect(idx.notice).toBe("未接入");
  });
});

describe("正常 200 与其他错误不受影响", () => {
  it("200 有数据 → ready（notice 空），三块都不变", () => {
    const docs = buildDocumentsView(DOCS_PAYLOAD, "", false);
    expect(docs.kind).toBe("ready");
    expect(docs.notice).toBe("");
    expect(docs.categories).toHaveLength(1);
    const subj = buildSubjectsView(SUBJECTS_PAYLOAD, "", false);
    expect(subj.kind).toBe("ready");
    expect(subj.notice).toBe("");
    const idx = buildIndexingView(
      { active: { strategy: "heading" } },
      { chunks: 5, points: 5, consistent: true },
      "",
      false
    );
    expect(idx.kind).toBe("ready");
    expect(idx.indexChunks).toBe("5");
  });

  it("非 403 错误 → error（原文透出），旧字符串错误兼容", () => {
    const e500 = buildDocumentsView(null, { status: 500, message: "服务端错误" }, false);
    expect(e500.kind).toBe("error");
    expect(e500.notice).toBe("服务端错误");
    const legacy = buildDocumentsView(null, "无权访问", false);
    expect(legacy.kind).toBe("error"); // 无状态码的字符串按普通错误，不冒充 403
    expect(normalizeAdminError(FORBIDDEN).status).toBe(403);
    expect(normalizeAdminError("x")).toEqual({ status: null, message: "x" });
  });
});
