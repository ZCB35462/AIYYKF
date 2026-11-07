// Minimal markdown block parser for corpus snippets (headings / quotes /
// lists / pipe tables / paragraphs). Returns structured blocks only — React
// renders them, so no HTML is ever injected.

export type MarkdownBlock =
  | { kind: "para"; text: string }
  | { kind: "heading"; level: number; text: string }
  | { kind: "quote"; lines: string[] }
  | { kind: "list"; items: string[] }
  | { kind: "table"; header: string[]; rows: string[][] };

const CELL_SPLIT = /(?<!\\)\|/;
const HEADING_RE = /^(#{1,6})\s+(.*)$/;
const QUOTE_RE = /^>\s?(.*)$/;
const LIST_RE = /^(?:[-*]|\d+[.、])\s+(.*)$/;
const SEP_CELL_RE = /^:?-{2,}:?$/;

function splitRow(line: string): string[] {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  return s.split(CELL_SPLIT).map((c) => c.trim());
}

function isTableSeparator(cells: string[]): boolean {
  return cells.length > 0 && cells.every((c) => SEP_CELL_RE.test(c));
}

export function parseMarkdownBlocks(text: string): MarkdownBlock[] {
  const lines = (text || "").replace(/\r\n/g, "\n").split("\n");
  const blocks: MarkdownBlock[] = [];
  let para: string[] = [];
  let quote: string[] = [];
  let list: string[] = [];
  let table: string[][] = [];

  const flushPara = () => {
    if (para.length) {
      blocks.push({ kind: "para", text: para.join("\n") });
      para = [];
    }
  };
  const flushQuote = () => {
    if (quote.length) {
      blocks.push({ kind: "quote", lines: quote });
      quote = [];
    }
  };
  const flushList = () => {
    if (list.length) {
      blocks.push({ kind: "list", items: list });
      list = [];
    }
  };
  const flushTable = () => {
    if (table.length) {
      const first = table[0];
      const hasSeparator = table.length > 1 && isTableSeparator(table[1]);
      const header = hasSeparator ? first : [];
      const body = hasSeparator ? table.slice(2) : table;
      blocks.push({ kind: "table", header, rows: body });
      table = [];
    }
  };
  const flushAll = () => {
    flushPara();
    flushQuote();
    flushList();
    flushTable();
  };

  for (const raw of lines) {
    const line = raw.trimEnd();
    if (!line.trim()) {
      flushAll();
      continue;
    }
    if (line.trim().startsWith("|")) {
      flushPara();
      flushQuote();
      flushList();
      table.push(splitRow(line.trim()));
      continue;
    }
    flushTable();
    const h = line.match(HEADING_RE);
    if (h) {
      flushPara();
      flushQuote();
      flushList();
      blocks.push({ kind: "heading", level: h[1].length, text: h[2].trim() });
      continue;
    }
    const q = line.match(QUOTE_RE);
    if (q) {
      flushPara();
      flushList();
      quote.push(q[1].trim());
      continue;
    }
    const l = line.match(LIST_RE);
    if (l) {
      flushPara();
      flushQuote();
      list.push(l[1].trim());
      continue;
    }
    flushQuote();
    flushList();
    para.push(line.trim());
  }
  flushAll();
  return blocks;
}
