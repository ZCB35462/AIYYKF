import { describe, expect, it } from "vitest";

import { parseMarkdownBlocks } from "./markdown";

describe("parseMarkdownBlocks", () => {
  it("renders plain paragraphs as para blocks", () => {
    const blocks = parseMarkdownBlocks("普通文本一行");
    expect(blocks).toEqual([{ kind: "para", text: "普通文本一行" }]);
  });

  it("parses hash headings with level", () => {
    const blocks = parseMarkdownBlocks("## 第五章 年假额度\n正文");
    expect(blocks[0]).toEqual({ kind: "heading", level: 2, text: "第五章 年假额度" });
    expect(blocks[1]).toEqual({ kind: "para", text: "正文" });
  });

  it("parses blockquote lines into one quote block", () => {
    const blocks = parseMarkdownBlocks("> 第一行\n> 第二行\n后文");
    expect(blocks[0]).toEqual({ kind: "quote", lines: ["第一行", "第二行"] });
    expect(blocks[1]).toEqual({ kind: "para", text: "后文" });
  });

  it("parses bullet lists into one list block", () => {
    const blocks = parseMarkdownBlocks("- 甲\n- 乙\n1. 丙");
    expect(blocks).toEqual([{ kind: "list", items: ["甲", "乙", "丙"] }]);
  });

  it("parses pipe tables with separator into header+rows", () => {
    const md = [
      "| 条件 | 口径 |",
      "| --- | --- |",
      "| 缺条件 | 属个人余额事实 |",
      "| 已知 | 可回答 |",
    ].join("\n");
    expect(parseMarkdownBlocks(md)).toEqual([
      {
        kind: "table",
        header: ["条件", "口径"],
        rows: [
          ["缺条件", "属个人余额事实"],
          ["已知", "可回答"],
        ],
      },
    ]);
  });

  it("keeps a separator-less pipe line as a row-only table", () => {
    expect(parseMarkdownBlocks("| a | b |")).toEqual([
      { kind: "table", header: [], rows: [["a", "b"]] },
    ]);
  });

  it("never leaks markdown syntax characters into block text", () => {
    const blocks = parseMarkdownBlocks("## 标题\n> 引用\n- 项\n| a |\n| --- |");
    const flat = JSON.stringify(blocks);
    expect(flat).not.toMatch(/#{1,6} |^> |- |---/m);
  });
});
