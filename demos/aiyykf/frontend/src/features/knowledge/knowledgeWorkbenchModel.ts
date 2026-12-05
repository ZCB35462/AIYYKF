export interface DocumentCard {
  doc_id?: string; version_id: string; title: string; category?: string; version?: string;
  effective_range?: string; status?: string; content_hash?: string; owner_dept?: string | null;
}
export interface Citation {
  doc_id: string; title: string; version?: string; version_id?: string; chunk_id?: string;
  snippet?: string; heading_path?: string[]; content_hash?: string | null; effective_range?: string;
}
export interface GuidanceItem { text: string; citation: number; doc_id: string; chunk_id?: string; version_id?: string }
export interface KnowledgeAnswer {
  answer: string; mode: string; citations: Citation[]; result_id?: string; thread_id?: string | null; history_saved?: boolean;
  guidance?: { steps: GuidanceItem[]; materials: GuidanceItem[] } | null;
  as_of?: string | null; execution_kind?: string; version_context?: { resolved_as_of?: string; transition_notes?: string[] };
  refusal_reason?: string | null; next_action?: { workspace: "analysis"; question: string } | null;
}
export interface DocumentSection { id: string; title: string; start: number; text: string }
export interface FullDocument extends DocumentCard { body: string; sections: DocumentSection[]; resolved_as_of: string; transition_rule?: string }

export const CATEGORY_NAMES: Record<string, string> = { company: "公司通则", leave: "请假休假", attendance: "考勤", expense: "费用报销",
  procurement: "采购", warehouse: "仓储", sales: "销售", aftersales: "售后", data: "数据管理", hr: "人事" };

export function locateSection(sections: DocumentSection[], citation?: Pick<Citation, "snippet" | "heading_path">): string | null {
  if (!citation) return null;
  const compact = (text: string) => text.replace(/[\s#*|]/g, "");
  const snippet = compact(citation.snippet || "");
  if (snippet.length >= 4) {
    const exact = sections.find(s => compact(s.text).includes(snippet));
    if (exact) return exact.id;
    const fragments = (citation.snippet || "").split(/[。；\n…]/).map(compact).filter(s => s.length >= 8);
    const partial = sections.find(s => fragments.some(f => compact(s.text).includes(f)));
    if (partial) return partial.id;
  }
  for (const heading of [...(citation.heading_path || [])].reverse()) {
    const found = sections.find(s => compact(s.title) === compact(heading));
    if (found) return found.id;
  }
  return null;
}

export function guidanceCitation(item: GuidanceItem, citations: Citation[]): Citation | undefined {
  return citations.find(c => c.doc_id === item.doc_id && c.chunk_id === item.chunk_id &&
    (c.version_id || `${c.doc_id}@${c.version}`) === item.version_id);
}

export function copyChecklist(answer: KnowledgeAnswer): string {
  const sections: string[] = [];
  for (const [title, items] of [["办理步骤", answer.guidance?.steps || []], ["所需材料", answer.guidance?.materials || []]] as const) {
    if (!items.length) continue;
    sections.push(title);
    items.forEach((item, index) => {
      const citation = guidanceCitation(item, answer.citations);
      if (citation) sections.push(`${index+1}. ${item.text}（${citation.title}）`);
    });
  }
  return sections.join("\n");
}

export function visibleDocuments(docs: DocumentCard[], query: string, category: string, department: string): DocumentCard[] {
  const needle = query.trim().toLowerCase();
  return docs.filter(d => (!category || d.category === category) && (!department || d.owner_dept === department) &&
    (!needle || `${d.title} ${d.owner_dept || ""}`.toLowerCase().includes(needle)));
}

export function answerState(mode: string): string {
  return ({ answered: "已找到依据", no_answer: "未找到充分依据", needs_clarification: "需要补充条件", denied: "无阅读权限",
    unsupported: "当前不支持", wrong_workspace: "请到经营分析查询" } as Record<string, string>)[mode] || "本次未完成";
}

export function answerPresentation(answer: KnowledgeAnswer): { text: string; expanded: string | null } {
  const extractive = answer.answer.startsWith("根据制度库检索到的相关条款");
  const first = answer.citations[0]?.snippet;
  if (extractive && first) return { text: first, expanded: answer.answer };
  return { text: answer.answer, expanded: null };
}

/** Split evidence into the first source the model actually used and the rest. */
export function partitionCitations(
  answer: string,
  citations: Citation[],
): { primary: Citation[]; extra: Citation[] } {
  const order: number[] = [];
  for (const match of (answer || "").matchAll(/\[(\d+)\]/g)) {
    const index = Number(match[1]);
    if (Number.isInteger(index) && index >= 1 && index <= citations.length && !order.includes(index)) {
      order.push(index);
    }
  }
  if (!order.length) return { primary: citations, extra: [] };

  const firstDoc = citations[order[0] - 1]?.doc_id;
  const primary = order
    .map((index) => citations[index - 1])
    .filter((citation) => citation?.doc_id === firstDoc);
  const primaryIds = new Set(primary);
  const extra = order
    .map((index) => citations[index - 1])
    .filter((citation) => citation && !primaryIds.has(citation));
  const uncited = citations.filter((_, index) => !order.includes(index + 1));
  return { primary: primary.length ? primary : citations, extra: [...extra, ...uncited] };
}
