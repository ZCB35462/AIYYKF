// Pure conversation model for the analysis workbench left column.
// Persistence (localStorage) and React wiring live in the page; these
// functions stay side-effect free and testable.

import type { ToolSummary } from "./contracts";

export interface HistEntry {
  metrics: string;
  start: string;
  end: string;
  headline: string;
}

export interface ChatEntry {
  question: string;
  answer: string;
  state: string;
  stub: boolean;
  tools: ToolSummary[];
}

export interface Conversation {
  id: string;
  title: string;
  createdAt: number;
  history: HistEntry[];
  chat: ChatEntry[];
}

const HISTORY_CAP = 8;
const CHAT_CAP = 10;

export function newConversation(
  now: number = Date.now(),
  rng: () => number = Math.random
): Conversation {
  return {
    id: `c-${now.toString(36)}-${Math.floor(rng() * 1e6).toString(36)}`,
    title: "新会话",
    createdAt: now,
    history: [],
    chat: [],
  };
}

export function appendHistory(
  conv: Conversation,
  entry: HistEntry
): Conversation {
  const rest = conv.history.filter(
    (h) =>
      !(h.metrics === entry.metrics && h.start === entry.start && h.end === entry.end)
  );
  return { ...conv, history: [entry, ...rest].slice(0, HISTORY_CAP) };
}

export function appendChat(conv: Conversation, entry: ChatEntry): Conversation {
  return { ...conv, chat: [...conv.chat, entry].slice(-CHAT_CAP) };
}

export function renameFromQuestion(
  conv: Conversation,
  question: string
): Conversation {
  if (conv.title !== "新会话" || !question.trim()) {
    return conv;
  }
  return { ...conv, title: question.trim().slice(0, 24) };
}

// —— 持久化（localStorage）：只落会话元数据 ——
// 旧实现把整段 Conversation（含 question/answer/tools/SQL/行数据）序列化进
// localStorage，撤权后旧答案仍留在浏览器里。新格式只保留会话 ID、时间与计数
// 等元数据：问答正文、标题（由问题派生）、工具观察、SQL 一律不落盘。
// 页面内存里的当次结果不受影响。

export interface StoredConversationMeta {
  id: string;
  createdAt: number;
  chatCount: number;
  historyCount: number;
}

const STORAGE_PREFIX = "aiyykf.conversations.";

export function conversationStorageKey(user: string): string {
  return `${STORAGE_PREFIX}v1:${user || "anon"}`;
}

/** 持久化前剥离 question/answer/tools/SQL，只留会话元数据。 */
export function toStoredConversations(
  convs: Conversation[]
): StoredConversationMeta[] {
  return convs.map((c) => ({
    id: c.id,
    createdAt: c.createdAt,
    chatCount: c.chat.length,
    historyCount: c.history.length,
  }));
}

export function serializeConversations(convs: Conversation[]): string {
  return JSON.stringify(toStoredConversations(convs));
}

/** 直接持久化元数据列表（如恢复回填），仍不落任何问答内容。 */
export function serializeConversationMetas(
  metas: StoredConversationMeta[]
): string {
  return JSON.stringify(metas);
}

function countOf(explicit: unknown, legacy: unknown): number {
  if (typeof explicit === "number" && Number.isFinite(explicit)) return explicit;
  return Array.isArray(legacy) ? legacy.length : 0;
}

/** 单条存储项 → 元数据；旧整包格式也只取元数据，旧答案/问题/工具/SQL 不复活。 */
function toStoredMeta(v: unknown): StoredConversationMeta | null {
  if (!v || typeof v !== "object") return null;
  const c = v as Record<string, unknown>;
  if (typeof c.id !== "string" || typeof c.createdAt !== "number") return null;
  return {
    id: c.id,
    createdAt: c.createdAt,
    chatCount: countOf(c.chatCount, c.chat),
    historyCount: countOf(c.historyCount, c.history),
  };
}

/** 读取持久化内容：空/损坏/旧格式一律只回元数据（失败关闭）。 */
export function parseStoredConversations(raw: string | null): StoredConversationMeta[] {
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const metas: StoredConversationMeta[] = [];
    for (const v of parsed) {
      const meta = toStoredMeta(v);
      if (meta) metas.push(meta);
    }
    return metas;
  } catch {
    return [];
  }
}

/** 元数据 → 空壳会话：只回话 ID/时间，不带任何旧问答内容。 */
export function toConversationShell(meta: StoredConversationMeta): Conversation {
  return {
    id: meta.id,
    title: "历史会话",
    createdAt: meta.createdAt,
    history: [],
    chat: [],
  };
}

/** localStorage 的最小接口（便于测试注入假存储）。 */
export interface KVStorage {
  readonly length: number;
  key(index: number): string | null;
  removeItem(key: string): void;
}

/** 只清理本应用会话 key（含旧版本 key）；绝不 localStorage.clear()。 */
export function clearStoredConversations(
  storage: KVStorage,
  user?: string
): void {
  const suffix = user !== undefined ? `:${user || "anon"}` : null;
  const doomed: string[] = [];
  for (let i = 0; i < storage.length; i++) {
    const key = storage.key(i);
    if (!key || !key.startsWith(STORAGE_PREFIX)) continue;
    if (suffix !== null && !key.endsWith(suffix)) continue;
    doomed.push(key);
  }
  for (const key of doomed) {
    storage.removeItem(key);
  }
}
