import { describe, expect, it } from "vitest";
import { copyChecklist, locateSection, guidanceCitation, visibleDocuments, answerState, answerPresentation, partitionCitations } from "./knowledgeWorkbenchModel";

const sections = [{ id: "one", title: "第一章", start: 0, text: "# 第一章\n普通规定。" },
  { id: "two", title: "病假材料", start: 20, text: "## 病假材料\n连续两天需提交医疗机构证明。" }];
describe("knowledge business projection", () => {
  it("puts the first used document in the primary citation group", () => {
    const citations = [
      { doc_id: "A", version: "v1.0", chunk_id: "a1", title: "A" },
      { doc_id: "B", version: "v2.0", chunk_id: "b1", title: "B" },
      { doc_id: "C", version: "v3.0", chunk_id: "c1", title: "C" },
    ];
    const split = partitionCitations("先看[2]，再看[1]，最后[3]。", citations);
    expect(split.primary.map((c) => c.doc_id)).toEqual(["B"]);
    expect(split.extra.map((c) => c.doc_id)).toEqual(["A", "C"]);
  });
  it("keeps all citations when the answer has no markers", () => {
    const citations = [{ doc_id: "A", version: "1.0", title: "A" }];
    expect(partitionCitations("没有编号的摘录", citations)).toEqual({ primary: citations, extra: [] });
  });
  it("locates actual snippet before title fallback without inventing a match", () => {
    expect(locateSection(sections, { snippet: "需提交医疗机构证明" })).toBe("two");
    expect(locateSection(sections, { snippet: "截断片段", heading_path: ["第一章", "病假材料"] })).toBe("two");
    expect(locateSection(sections, { snippet: "未出现" })).toBeNull();
  });
  it("ties guidance to the exact chunk and version instead of its retrieved index", () => {
    const citations = [{ doc_id: "p", version_id: "p@1", chunk_id: "c1", title: "制度" }];
    expect(guidanceCitation({ doc_id: "p", version_id: "p@1", chunk_id: "c1", citation: 3, text: "材料" }, citations)).toBe(citations[0]);
    expect(guidanceCitation({ doc_id: "p", version_id: "p@2", chunk_id: "c1", citation: 1, text: "材料" }, citations)).toBeUndefined();
  });
  it("copies a single checklist with only supplied items and source titles", () => {
    const answer = { answer: "原文", mode: "answered", citations: [{ doc_id: "p", version_id: "p@1", chunk_id: "c1", title: "请假管理办法" }],
      guidance: { steps: [], materials: [{ text: "医疗证明", doc_id: "p", version_id: "p@1", chunk_id: "c1", citation: 1 }] } };
    expect(copyChecklist(answer)).toContain("医疗证明（请假管理办法）");
    expect(copyChecklist(answer)).not.toContain("申请已提交");
  });
  it("filters by category and department from actual document metadata", () => {
    const docs = [{ version_id: "a", title: "请假", category: "leave", owner_dept: "人事" }, { version_id: "b", title: "报销", category: "expense", owner_dept: "财务" }];
    expect(visibleDocuments(docs, "请", "leave", "人事").map(d => d.version_id)).toEqual(["a"]);
    expect(visibleDocuments(docs, "", "leave", "财务")).toEqual([]);
  });
  it("distinguishes unanswered and clarification without showing retrieval internals", () => {
    expect(answerState("no_answer")).toBe("未找到充分依据");
    expect(answerState("needs_clarification")).toBe("需要补充条件");
    expect(answerState("unsupported")).toBe("当前不支持");
    expect(answerState("wrong_workspace")).toBe("请到经营分析查询");
  });
  it("shows a direct excerpt but preserves the complete extractive answer", () => {
    const answer = { answer: "根据制度库检索到的相关条款：完整文字", mode: "answered", citations: [{ doc_id: "p", title: "办法", snippet: "连续两天需证明。" }] };
    expect(answerPresentation(answer)).toEqual({ text: "连续两天需证明。", expanded: answer.answer });
  });
});
