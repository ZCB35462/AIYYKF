export type HistoryScene = "analysis" | "knowledge";

export interface HistoryListEntry {
  title: string;
  ts: number;
  scene: HistoryScene;
  needsReauth?: boolean;
}

/** Legacy records deliberately have no safe title; use a stable, honest label. */
export function historyDisplayTitle(item: Pick<HistoryListEntry, "title" | "needsReauth">): string {
  return item.needsReauth ? "旧版记录" : (item.title.trim() || "未命名会话");
}

export function splitHistoryItems<T extends Pick<HistoryListEntry, "needsReauth">>(
  items: T[],
): { recoverable: T[]; legacy: T[] } {
  return {
    recoverable: items.filter((item) => !item.needsReauth),
    legacy: items.filter((item) => item.needsReauth),
  };
}
