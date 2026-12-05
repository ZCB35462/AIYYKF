// 我的历史：GET /api/threads（本人问答记录）为主，localStorage 会话合并回退。
// 历史快照仅作回看，不代表当前结果；恢复前需重新检查权限与版本。

import { useEffect, useMemo, useState } from "react";
import { useAuth } from "../../app/auth";
import {
  conversationStorageKey,
  parseStoredConversations,
  serializeConversationMetas,
  toConversationShell,
  type Conversation,
  type StoredConversationMeta,
} from "../../app/conversations";
import { VersionBadge } from "../../app/VersionBadge";
import { statusView } from "../../app/statuses";
import { historyDisplayTitle, splitHistoryItems } from "./historyView";

// 会话存储与工作台同规则：按登录账号隔离；key/序列化统一走 conversations.ts

type Scene = "analysis" | "knowledge";
type SceneFilter = "all" | Scene;
type RangeFilter = "30d" | "90d" | "all";

const SCENE_LABEL: Record<Scene, string> = {
  analysis: "经营分析",
  knowledge: "制度办理",
};

interface ThreadView {
  thread_id: string;
  workspace: string;
  title: string;
  question: string;
  state: string;
  dataset_id: string;
  created_at: string;
  needs_reauth?: boolean;
}

interface QaEntry {
  question: string;
  answer: string;
}

/** 列表/详情统一的展示模型：服务端 thread 与本地会话各转一条。 */
interface HistoryItem {
  id: string;
  title: string;
  ts: number;
  scene: Scene;
  qa: QaEntry[];
  state: string;
  datasetId: string;
  needsReauth: boolean;
  conversation?: Conversation;
}

/** 读取本地会话；空 / 损坏一律按无记录处理（try/catch 兜底）。
 *  本地只存会话元数据：旧整包格式也只取元数据，旧答案不复活（M0-P01）。 */
function loadConversations(user: string): Conversation[] {
  try {
    return parseStoredConversations(
      localStorage.getItem(conversationStorageKey(user))
    ).map(toConversationShell);
  } catch {
    return [];
  }
}

async function fetchThreads(): Promise<ThreadView[]> {
  const r = await fetch("/api/threads", { credentials: "include" });
  if (!r.ok) throw new Error(`加载失败 (${r.status})`);
  const body = (await r.json()) as { threads?: ThreadView[] };
  return Array.isArray(body.threads) ? body.threads : [];
}

function parseSqliteTime(s: string): number {
  const d = new Date(s.replace(" ", "T"));
  return Number.isNaN(d.getTime()) ? 0 : d.getTime();
}

function convToItem(c: Conversation): HistoryItem {
  return {
    id: c.id,
    title: c.title,
    ts: c.createdAt,
    scene: "analysis",
    qa: c.chat.map((e) => ({ question: e.question, answer: e.answer })),
    state: c.chat.length ? c.chat[c.chat.length - 1].state : "completed",
    datasetId: "",
    needsReauth: false,
    conversation: c,
  };
}

/** 知识侧 mode → 统一状态（计划 §3），不再外露原始英文枚举。 */
function mapKnowledgeState(state: string): string {
  switch (state) {
    case "answered":
      return "completed";
    case "needs_clarification":
      return "needs_clarification";
    case "no_answer":
    case "insufficient":
      return "insufficient_evidence";
    default:
      return state || "completed";
  }
}

function threadToItem(t: ThreadView): HistoryItem {
  return {
    id: `th-${t.thread_id}`,
    title: t.title || t.question.slice(0, 24),
    ts: parseSqliteTime(t.created_at),
    scene: t.workspace === "knowledge" ? "knowledge" : "analysis",
    qa: [{ question: t.question, answer: "" }],
    state: mapKnowledgeState(t.state),
    datasetId: t.dataset_id || "",
    needsReauth: !!t.needs_reauth,
  };
}

function pad2(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

function formatWhen(ts: number): string {
  if (!ts) return "—";
  const d = new Date(ts);
  const now = new Date();
  const hm = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  const sameDay = (a: Date, b: Date) =>
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate();
  if (sameDay(d, now)) return `今天 ${hm}`;
  const yesterday = new Date(
    now.getFullYear(),
    now.getMonth(),
    now.getDate() - 1
  );
  if (sameDay(d, yesterday)) return `昨天 ${hm}`;
  return `${pad2(d.getMonth() + 1)}月${pad2(d.getDate())}日 ${hm}`;
}

function inRange(ts: number, range: RangeFilter): boolean {
  if (range === "all") return true;
  const days = range === "30d" ? 30 : 90;
  return ts >= Date.now() - days * 86400000;
}

function truncate(text: string, max = 240): string {
  if (!text) return "（快照详情可回工作台查看）";
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

function Detail({ item }: { item: HistoryItem }) {
  // 检查后恢复（图05/T04）：服务端校验归属/能力/数据集在位后回填快照。
  const { me } = useAuth();
  const [restoring, setRestoring] = useState(false);
  const [restoreMsg, setRestoreMsg] = useState("");
  const sv = statusView(item.state);

  // 服务端记录均可恢复：分析帖校验数据集在位；制度帖只校验归属与能力
  const canRestore =
    !item.needsReauth &&
    item.id.startsWith("th-") &&
    (!!item.datasetId || item.scene === "knowledge");
  const onRestore = async () => {
    if (!canRestore) return;
    setRestoring(true);
    setRestoreMsg("");
    try {
      const id = item.id.startsWith("th-") ? item.id.slice(3) : item.id;
      const r = await fetch(`/api/threads/${encodeURIComponent(id)}/restore`, {
        method: "POST",
        credentials: "include",
      });
      const body = await r.json();
      if (!r.ok) {
        setRestoreMsg(
          body?.error?.message || "恢复失败：请重新登录后再试。"
        );
        return;
      }
      if (item.scene === "analysis" || item.scene === "knowledge") {
        window.location.assign(`/${item.scene}?thread=${encodeURIComponent(id)}`);
        return;
      }
      // 快照回填：只登记会话元数据供工作台续问；
      // 问答内容不落 localStorage（M0-P01：旧答案不再落盘）
      const meta: StoredConversationMeta = {
        id: item.id,
        createdAt: Date.now(),
        chatCount: 1,
        historyCount: 0,
      };
      try {
        const key = conversationStorageKey(me?.user_id || "");
        const list = parseStoredConversations(localStorage.getItem(key));
        localStorage.setItem(
          key,
          serializeConversationMetas(
            [meta, ...list.filter((m) => m.id !== meta.id)].slice(0, 12)
          )
        );
      } catch {
        /* 存储不可用时仅丢持久化 */
      }
      setRestoreMsg("已检查并恢复：会话已登记到工作台会话列表；问答内容不落本地存储，如需查看请重新提问。");
    } catch (e) {
      setRestoreMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setRestoring(false);
    }
  };
  const latest = item.conversation?.history.length
    ? item.conversation.history[0]
    : null;

  return (
    <div className="panel">
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <span className={`badge badge-${sv.tone === "danger" ? "danger" : sv.tone === "ok" ? "hit" : sv.tone === "info" ? "info" : sv.tone === "warn" ? "warn" : "neutral"}`}>
          {sv.label}
        </span>
        {item.needsReauth ? <span className="badge badge-warn">旧版记录</span> : null}
        <h3 style={{ margin: 0 }}>{historyDisplayTitle(item)}</h3>
      </div>
      <p className="muted" style={{ margin: "4px 0 12px" }}>
        {formatWhen(item.ts)} · {SCENE_LABEL[item.scene]} · {item.qa.length} 轮对话
        · 与当前结果相互独立
      </p>

      <h5>对话摘要</h5>
      {item.needsReauth ? (
        <p className="note" role="status">
          该旧版记录缺少完整依赖或权限已变化，原问题与旧答案已按安全策略隐藏；请重新提问。
        </p>
      ) : item.qa.length ? (
        <div>
          {item.qa.slice(-5).map((e, i) => (
            <div key={i} style={{ marginBottom: 10 }}>
              <p style={{ fontWeight: 600, margin: "0 0 2px" }}>{e.question}</p>
              <p className="muted" style={{ margin: 0 }}>
                {truncate(e.answer)}
              </p>
            </div>
          ))}
        </div>
      ) : (
        <p className="muted">该会话没有问答记录。</p>
      )}

      {latest ? (
        <>
          <h5 style={{ marginTop: 14 }}>结果预览</h5>
          <dl className="kv">
            <dt>结论</dt>
            <dd>{latest.headline}</dd>
            <dt>期间</dt>
            <dd>
              {latest.start} ~ {latest.end}
            </dd>
            <dt>指标</dt>
            <dd>{latest.metrics}</dd>
          </dl>
          {item.conversation && item.conversation.history.length > 1 ? (
            <p className="hint">
              另有 {item.conversation.history.length - 1} 条更早的结果快照。
            </p>
          ) : null}
        </>
      ) : null}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "minmax(0, 1fr) 320px",
          gap: 16,
          marginTop: 14,
          alignItems: "start",
        }}
      >
        <div className="panel" style={{ marginBottom: 0 }}>
          <h5 style={{ marginTop: 0 }}>数据与版本</h5>
          <dl className="kv">
            <dt>数据集</dt>
            <dd>
              {item.datasetId ? (
                <VersionBadge
                  items={[{ label: "数据集", value: item.datasetId, stale: true }]}
                />
              ) : (
                <span className="muted">本地会话未记录数据集</span>
              )}
            </dd>
          </dl>
          <p className="hint" style={{ margin: "8px 0 0" }}>
            历史快照基于当时的数据集与口径生成，可能与当前不同。
          </p>
        </div>

        <div className="panel" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>记录信息</h3>
          <dl className="kv">
            <dt>场景</dt>
            <dd>{SCENE_LABEL[item.scene]}</dd>
            <dt>提问时间</dt>
            <dd>{formatWhen(item.ts)}</dd>
            <dt>记录状态</dt>
            <dd>
              <span
                className={`badge ${
                  sv.tone === "danger"
                    ? "badge-danger"
                    : sv.tone === "ok"
                      ? "badge-hit"
                      : sv.tone === "info"
                        ? "badge-info"
                        : sv.tone === "warn"
                          ? "badge-warn"
                          : "badge-neutral"
                }`}
              >
                {sv.label}
              </span>
            </dd>
            <dt>记录类型</dt>
            <dd>历史快照</dd>
            <dt>来源</dt>
            <dd>我的提问</dd>
          </dl>
          <h5 style={{ marginTop: 12 }}>操作</h5>
          <p className="note" style={{ marginTop: 0 }}>
            {sv.next}
          </p>
          {restoreMsg ? (
            <p className="note note-info" role="status" style={{ marginTop: 8 }}>
              {restoreMsg}
            </p>
          ) : null}
          <div className="form-row" style={{ marginBottom: 0 }}>
            <button
              type="button"
              onClick={() => void onRestore()}
              disabled={!canRestore || restoring}
              title={
                item.needsReauth
                  ? "旧版记录缺少完整依赖，请重新提问"
                  : canRestore
                    ? "服务端将校验数据集与权限后恢复该记录"
                    : "本地会话无服务端记录，无法恢复"
              }
            >
              {restoring ? "恢复中…" : "检查后恢复"}
            </button>
            <button
              type="button"
              className="btn-secondary"
              disabled
              title="演示环境暂不提供跳转，请回到对应工作台查看原会话"
            >
              查看原记录
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export function HistoryPage() {
  const { me } = useAuth();
  const [items, setItems] = useState<HistoryItem[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [keyword, setKeyword] = useState("");
  const [scene, setScene] = useState<SceneFilter>("all");
  const [range, setRange] = useState<RangeFilter>("30d");
  const [selectedId, setSelectedId] = useState("");

  useEffect(() => {
    let alive = true;
    (async () => {
      const convs = loadConversations(me?.user_id || "").map(convToItem);
      try {
        const threads = await fetchThreads();
        if (!alive) return;
        setItems([...threads.map(threadToItem), ...convs]);
      } catch {
        if (!alive) return;
        // 服务端不可用时回退到本地会话，不显示空白成功
        setLoadError("服务端记录暂不可用，以下为本地会话记录。");
        setItems(convs);
      }
    })();
    return () => {
      alive = false;
    };
  }, [me]);

  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return (items || [])
      .filter((c) => inRange(c.ts, range))
      .filter((c) => scene === "all" || c.scene === scene)
      .filter((c) => {
        if (!kw) return true;
        const hay = [c.title, ...c.qa.flatMap((e) => [e.question, e.answer])]
          .join("\n")
          .toLowerCase();
        return hay.includes(kw);
      })
      .sort((a, b) => b.ts - a.ts);
  }, [items, keyword, scene, range]);

  const { recoverable, legacy } = splitHistoryItems(filtered);
  const selected =
    filtered.find((c) => c.id === selectedId) ?? recoverable[0] ?? filtered[0] ?? null;
  const renderPick = (c: HistoryItem) => (
    <li key={c.id}>
      <button
        type="button"
        className={`pick-item${selected?.id === c.id ? " pick-active" : ""}`}
        onClick={() => setSelectedId(c.id)}
      >
        <span className="pick-title">{historyDisplayTitle(c)}</span>
        <span className="pick-meta">
          {formatWhen(c.ts)} · {SCENE_LABEL[c.scene]}
          {c.needsReauth ? " · 需核验" : ""}
        </span>
      </button>
    </li>
  );

  return (
    <div>
      <div className="page-head">
        <h2>我的历史</h2>
        <p className="page-sub">找回自己的分析与办理记录</p>
      </div>

      {loadError ? (
        <p className="note" role="status" style={{ marginTop: 0 }}>
          {loadError}
        </p>
      ) : null}

      <div className="panel">
        <div className="form-row">
          <input
            aria-label="搜索我的记录"
            placeholder="搜索我的记录"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            style={{ width: 220 }}
          />
          <select
            aria-label="场景"
            value={scene}
            onChange={(e) => setScene(e.target.value as SceneFilter)}
          >
            <option value="all">全部场景</option>
            <option value="analysis">经营分析</option>
            <option value="knowledge">制度办理</option>
          </select>
          <select
            aria-label="时间范围"
            value={range}
            onChange={(e) => setRange(e.target.value as RangeFilter)}
          >
            <option value="30d">最近30天</option>
            <option value="90d">最近90天</option>
            <option value="all">全部</option>
          </select>
          <span className="hint">
            共 {filtered.length} 条
            {legacy.length ? ` · 旧版需核验 ${legacy.length} 条` : ""}
          </span>
        </div>
        <div className="tabs">
          {(["all", "analysis", "knowledge"] as const).map((s) => (
            <button
              key={s}
              type="button"
              className={`tab${scene === s ? " tab-active" : ""}`}
              onClick={() => setScene(s)}
            >
              {s === "all" ? "全部" : SCENE_LABEL[s]}
            </button>
          ))}
        </div>
      </div>

      {items === null ? (
        <div className="state-loading">
          <span className="dot" />
          正在加载历史记录…
        </div>
      ) : items.length === 0 ? (
        <div className="state-empty">
          暂无记录，去经营分析或制度办理工作台开始一次提问
        </div>
      ) : filtered.length === 0 ? (
        <div className="state-empty">没有符合当前筛选的记录</div>
      ) : (
        <div className="cols-list-detail">
          <div>
            {recoverable.length ? (
              <ul className="pick-list">{recoverable.map(renderPick)}</ul>
            ) : (
              <p className="hint">没有可直接恢复的记录。</p>
            )}
            {legacy.length ? (
              <details className="history-legacy" open={recoverable.length === 0}>
                <summary>旧版记录 · {legacy.length} 条（需重新提问）</summary>
                <ul className="pick-list">{legacy.map(renderPick)}</ul>
              </details>
            ) : null}
          </div>
          {selected ? <Detail item={selected} /> : null}
        </div>
      )}
    </div>
  );
}
