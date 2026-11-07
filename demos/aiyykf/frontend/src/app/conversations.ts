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
