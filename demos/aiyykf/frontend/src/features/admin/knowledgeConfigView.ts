// P7-B：检索/切片/上下文配置的纯视图模型 —— 页面只从这里渲染。
//
// 规则在这里定死、可单测：
//   1. 保存=候选：任何保存都标注「候选 → 需发布才生效」；
//   2. 发布前显示差异摘要（diffSummary）；
//   3. 保存失败/成功都不清空表单（saveOutcomeView 原样交回草稿）；
//   4. 非法值前端校验（validate*Draft）先于请求拦截；
//   5. 指纹（fingerprint）如实展示，缺失显示 —。
//
// 契约字段以 task-67 约定为准，解析做防御式归一化（联调以实际返回为准）。

import type { ChunkingSettings, ContextSettings, KnowledgeRetrievalSettings } from "./api";

export const CANDIDATE_NOTICE = "候选 → 需发布才生效";

// K1：后台 API 必须带真实 CSRF —— 未就绪/空 csrf 不发请求（fail-closed），
// 空 csrf 头会被服务端按 CSRF_FAILED 403 拒绝（人肉 E2E 抓到的真 bug）。
export function adminRequestCsrf(
  ready: boolean,
  csrf: string | undefined | null
): string | null {
  const token = (csrf || "").trim();
  return ready && token ? token : null;
}

function str(v: unknown, fallback = ""): string {
  return v === null || v === undefined ? fallback : String(v);
}

function intText(v: unknown, fallback = ""): string {
  if (v === null || v === undefined || v === "") return fallback;
  const n = Number(v);
  return Number.isFinite(n) ? String(n) : fallback;
}

function isPositiveInt(s: string): boolean {
  return /^[0-9]+$/.test((s || "").trim()) && Number(s.trim()) > 0;
}

function isNonNegativeInt(s: string): boolean {
  return /^[0-9]+$/.test((s || "").trim());
}

function obj(v: unknown): Record<string, unknown> {
  return v && typeof v === "object" ? (v as Record<string, unknown>) : {};
}

function fieldOf(
  source: Record<string, unknown>,
  keys: string[],
  fallback = ""
): string {
  for (const k of keys) {
    const v = source[k];
    if (v !== undefined && v !== null && v !== "") return str(v);
  }
  return fallback;
}

// --- 检索 profile --------------------------------------------------------

export type RetrievalView = {
  profile: string;
  fingerprint: string;
  candidateK: string;
  packedK: string;
  rerank: boolean;
  candidatePending: boolean;
};

export function buildRetrievalView(r: unknown): RetrievalView {
  const raw = obj(r);
  const candidate = obj(raw.candidate);
  return {
    profile: fieldOf(raw, ["active_profile", "profile"], "—"),
    fingerprint: fieldOf(raw, ["fingerprint"], "—"),
    candidateK: intText(raw.candidate_k ?? candidate.candidate_k, "—"),
    packedK: intText(raw.packed_k ?? candidate.packed_k, "—"),
    rerank: Boolean(raw.rerank ?? candidate.rerank),
    candidatePending: Object.keys(candidate).length > 0,
  };
}

// --- 切片 ---------------------------------------------------------------

export type ChunkingView = {
  strategy: string;
  length: string;
  overlap: string;
  headingPath: string;
  strategies: string[];
  metricsText: string;
  candidatePending: boolean;
};

export function buildChunkingView(c: unknown): ChunkingView {
  const raw = obj(c);
  const active = obj(raw.active);
  const candidate = obj(raw.candidate);
  // L4：active 可能嵌套 config（active.config.{strategy,...}），两种形状都认
  const activeCfg =
    active.config && typeof active.config === "object"
      ? obj(active.config)
      : active;
  // L5：生效参数可能在 active.config.params 里（后端 effective_chunking 合并后的值），
  // 与平铺形状合并；params 优先（它是真正生效值），缺失字段回落平铺/raw。
  const params = obj(activeCfg.params);
  const merged = Object.keys(params).length ? { ...activeCfg, ...params } : activeCfg;
  const src = Object.keys(merged).length ? merged : raw;
  const metrics = obj(raw.metrics);
  const metricsText = Object.entries(metrics)
    .filter(([, v]) => v !== null && v !== undefined && typeof v !== "object")
    .map(([k, v]) => k + ": " + String(v))
    .join(" · ");
  return {
    strategy: fieldOf(src, ["strategy"], "—"),
    length: intText(src.length ?? src.chunk_size ?? src.size, "—"),
    overlap: intText(src.overlap, "—"),
    headingPath: fieldOf(src, ["heading_path", "headingPath"], ""),
    strategies: Array.isArray(raw.strategies_available)
      ? raw.strategies_available.map((s) => String(s))
      : [],
    metricsText,
    candidatePending: Object.keys(candidate).length > 0,
  };
}

// --- 上下文 -------------------------------------------------------------

export type ContextLayerView = { id: string; label: string; enabled: boolean };

export type ContextView = {
  layers: ContextLayerView[];
  tokenBudget: string;
  perDocCap: string;
  dedupe: boolean;
  candidatePending: boolean;
};

export function buildContextView(c: unknown): ContextView {
  const raw = obj(c);
  const active = obj(raw.active);
  const candidate = obj(raw.candidate);
  const enabledList = Array.isArray(active.layers)
    ? (active.layers as unknown[]).map((x) => String(x))
    : null;
  const layers: ContextLayerView[] = Array.isArray(raw.layers)
    ? (raw.layers as unknown[]).map((entry) => {
        const e = obj(entry);
        const id = fieldOf(e, ["id", "name", "layer"]) || str(entry);
        const hasEnabled = typeof e.enabled === "boolean";
        return {
          id,
          label: fieldOf(e, ["label"], id),
          enabled: hasEnabled
            ? Boolean(e.enabled)
            : enabledList
              ? enabledList.includes(id)
              : true,
        };
      })
    : [];
  return {
    layers,
    tokenBudget: intText(
      active.token_budget ?? raw.token_budget,
      "—"
    ),
    perDocCap: intText(active.per_doc_cap ?? raw.per_doc_cap, "—"),
    dedupe: Boolean(active.dedupe ?? raw.dedupe),
    candidatePending: Object.keys(candidate).length > 0,
  };
}

// --- 候选/差异/发布 ------------------------------------------------------

export function candidateNotice(pending: boolean): string {
  return pending ? CANDIDATE_NOTICE : "";
}

/** 发布前差异摘要：只列变更项（key: old → new）；无差异返回空。 */
export function diffSummary(active: unknown, candidate: unknown): string[] {
  const a = obj(active);
  const c = obj(candidate);
  const out: string[] = [];
  for (const key of Object.keys(c)) {
    const before = a[key];
    const after = c[key];
    // 按字符串比较：草稿输入是字符串、服务端是数字，"500" 与 500 不算差异
    if (str(before, "—") === str(after, "—")) continue;
    out.push(key + ": " + str(before, "—") + " → " + str(after, "—"));
  }
  return out;
}

export type OutcomeView = { ok: boolean; message: string; tone: "hit" | "warn" };

export function publishOutcomeView(ok: boolean, message: string): OutcomeView {
  return {
    ok,
    message: message || (ok ? "已发布，配置生效" : "发布失败"),
    tone: ok ? "hit" : "warn",
  };
}

// --- 草稿与校验（保存不清空：outcome 只带消息，草稿原样交回） ----------

export type RetrievalDraft = {
  profile: string;
  candidateK: string;
  packedK: string;
  rerank: boolean;
};

export type ChunkingDraft = {
  strategy: string;
  length: string;
  overlap: string;
  headingPath: string;
};

export type ContextDraft = {
  layers: string[];
  tokenBudget: string;
  perDocCap: string;
  dedupe: boolean;
};

export function validateRetrievalDraft(draft: RetrievalDraft): string[] {
  const errs: string[] = [];
  if (!(draft.profile || "").trim()) errs.push("检索 profile 不能为空");
  if (!isPositiveInt(draft.candidateK)) errs.push("candidate_k 必须是正整数");
  if (!isPositiveInt(draft.packedK)) errs.push("packed_k 必须是正整数");
  return errs;
}

export function validateChunkingDraft(
  draft: ChunkingDraft,
  strategies: string[]
): string[] {
  const errs: string[] = [];
  if (strategies.length && !strategies.includes(draft.strategy)) {
    errs.push("切片策略必须从可用策略中选择");
  }
  if (!isPositiveInt(draft.length)) errs.push("chunk 长度必须是正整数");
  if (!isNonNegativeInt(draft.overlap)) errs.push("overlap 必须是非负整数");
  if (isPositiveInt(draft.length) && isNonNegativeInt(draft.overlap)) {
    if (Number(draft.overlap) >= Number(draft.length)) {
      errs.push("overlap 必须小于 chunk 长度");
    }
  }
  return errs;
}

export function validateContextDraft(draft: ContextDraft): string[] {
  const errs: string[] = [];
  if (!draft.layers.length) errs.push("至少启用一个上下文层");
  if (!isPositiveInt(draft.tokenBudget)) errs.push("token 预算必须是正整数");
  if (!isPositiveInt(draft.perDocCap)) errs.push("每文档块上限必须是正整数");
  return errs;
}

export type SaveOutcome<T> = { draft: T; outcome: OutcomeView };

/** 保存结果视图：**草稿原样交回（保存成功/失败都不清空表单）**。 */
export function saveOutcomeView<T>(
  draft: T,
  ok: boolean,
  message: string
): SaveOutcome<T> {
  return {
    draft,
    outcome: {
      ok,
      message: ok
        ? message || CANDIDATE_NOTICE
        : message || "保存失败（表单内容已保留）",
      tone: ok ? "hit" : "warn",
    },
  };
}
