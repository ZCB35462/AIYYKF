// 后台·资料与口径（效果图 10-documents-metrics）：指标、制度与索引资产按版本核验。
// L2：制度文档 tab 已接真实资产清单（GET /api/admin/knowledge/documents）；
// 仍不发起写操作（编辑/候选为后续工作，按钮保持禁用）。

import React, { useEffect, useRef, useState } from "react";
import { useAuth } from "../../app/auth";
import {
  ApiError,
  fetchEnterpriseSubjectSample,
  fetchEnterpriseSubjects,
  fetchIndexStatus,
  fetchKnowledgeDocuments,
  rebuildIndex,
  fetchKnowledgeSettings,
  fetchSemanticModel,
  fetchSemanticModels,
  publishChunking,
  publishContext,
  publishRetrieval,
  rollbackChunking,
  rollbackContext,
  rollbackRetrieval,
  saveChunkingCandidate,
  saveContextCandidate,
  switchRetrievalProfile,
  type EnterpriseMetricView,
  type EnterpriseSubjectView,
  type KnowledgeSettings,
  type ModelDetailView,
  type SemanticModelEntry,
} from "./api";
import {
  buildChunkingView,
  buildContextView,
  buildRetrievalView,
  candidateNotice,
  diffSummary,
  publishOutcomeView,
  saveOutcomeView,
  validateChunkingDraft,
  validateContextDraft,
  validateRetrievalDraft,
  type ChunkingDraft,
  type ContextDraft,
  type OutcomeView,
  type RetrievalDraft,
  adminRequestCsrf,
} from "./knowledgeConfigView";

// --- M1 V01：语义模型视图（真实数据；纯函数便于单测） -------------------

export function modelStatusText(status: string): string {
  return status === "published"
    ? "已发布"
    : status === "failed"
      ? "验证阻断"
      : "待发布";
}

export type ModelRowView = {
  model_id: string;
  business_name: string;
  version: string;
  status: string;
  status_text: string;
  watermark: string;
};

export function buildModelView(
  models: SemanticModelEntry[] | null,
  error: string,
  loading: boolean
): { kind: "loading" | "empty" | "error" | "ready"; rows: ModelRowView[] } {
  if (loading) return { kind: "loading", rows: [] };
  if (error) return { kind: "error", rows: [] };
  if (!models) return { kind: "loading", rows: [] };
  if (models.length === 0) return { kind: "empty", rows: [] };
  return {
    kind: "ready",
    rows: models.map((m) => ({
      model_id: m.model_id,
      business_name: m.business_name,
      version: m.version,
      status: m.status,
      status_text: modelStatusText(m.status),
      watermark: m.watermark === "unknown" ? "未知（未核验）" : m.watermark,
    })),
  };
}

// --- M2 O03：检索/打包/生成 分段诊断视图（不做单一总分） -------------------

export type StageEntry = {
  stage: string;
  required: number;
  delivered: number;
  missing: string[];
  reasons: string[];
  checked: boolean;
};

export type StagedDiagnosticsLike = {
  retrieval: StageEntry;
  packing: StageEntry;
  generation: StageEntry;
  bottleneck: string;
};

export const STAGE_LABELS: Record<string, string> = {
  retrieval: "检索（纯检索，无模型费用）",
  packing: "打包（进生成上下文）",
  generation: "生成（答案引用/事实）",
};

export function buildStageRows(
  diag: StagedDiagnosticsLike | null
): { stage: string; label: string; counts: string; reasons: string[] }[] {
  if (!diag) return [];
  return (["retrieval", "packing", "generation"] as const).map((key) => {
    const entry = diag[key];
    return {
      stage: key,
      label: STAGE_LABELS[key] || key,
      counts: entry.checked
        ? String(entry.delivered) + "/" + String(entry.required)
        : "未核验（不推断）",
      reasons: entry.reasons,
    };
  });
}

export function StageDiagnosticsView({
  diag,
}: {
  diag: StagedDiagnosticsLike | null;
}) {
  const rows = buildStageRows(diag);
  return (
    <section style={{ marginTop: 16 }}>
      <h4>检索 / 打包 / 生成 分段诊断</h4>
      <p className="muted" style={{ margin: "4px 0" }}>
        三段独立计数与原因，不做单一总分；哪一段丢失就归哪一段。
      </p>
      {rows.length === 0 ? (
        <p className="muted">尚未运行诊断 —— 运行后按段显示命中/丢失与原因。</p>
      ) : (
        <>
          <table style={{ width: "100%", fontSize: 13 }}>
            <thead>
              <tr>
                <th>阶段</th>
                <th>交付/所需</th>
                <th>原因</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.stage}>
                  <td>{r.label}</td>
                  <td>{r.counts}</td>
                  <td>{r.reasons.length ? r.reasons.join("；") : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {diag && diag.bottleneck !== "none" ? (
            <p style={{ margin: "6px 0", fontSize: 13 }}>
              <b>瓶颈段：{STAGE_LABELS[diag.bottleneck] || diag.bottleneck}</b>
            </p>
          ) : null}
        </>
      )}
    </section>
  );
}

const GROUP_TITLES = ["基础字段", "指标维度", "质量来源", "验证发布"] as const;

export function buildModelGroups(
  detail: ModelDetailView | null
): { title: string; fields: [string, string][] }[] {
  return GROUP_TITLES.map((title) => {
    const raw = (detail?.groups || {})[title] || {};
    const fields = Object.entries(raw).map(([k, v]) => [
      k,
      v == null || v === ""
        ? "unknown"
        : typeof v === "object"
          ? JSON.stringify(v)
          : String(v),
    ]) as [string, string][];
    return { title, fields };
  });
}

// --- P6-B：主题与指标浏览（纯函数） --------------------------------------

// K4：样例数据的金额列是**整数分** —— 列头标注单位，别让读者以为是元。
export function sampleColumnHeader(col: string): string {
  return col.includes("金额") ? col + "（分）" : col;
}

export const SAMPLE_UNIT_NOTE = "金额列单位为分（整数分），不是元。";

export type SubjectMetricRowView = {
  id: string;
  label: string;
  unit: string;
  timeField: string;
  agg: string;
  derivedText: string;
  authoritative: boolean;
  /** 非权威来源 → ⚠「仅展示/质量」；权威 → 空串 */
  warnBadge: string;
};

export type SubjectRowView = {
  subject: string;
  name: string;
  grain: string;
  publishable: boolean;
  maturityText: string;
  maturityTone: "hit" | "warn";
  limitations: string[];
  metrics: SubjectMetricRowView[];
};

export function metricRowView(m: EnterpriseMetricView): SubjectMetricRowView {
  const authoritative = Boolean(m.authoritative);
  return {
    id: String(m.id || ""),
    label: String(m.label || m.id || ""),
    unit: String(m.unit || "—"),
    timeField: String(m.time_field || "—"),
    agg: String(m.agg || "—"),
    derivedText: m.derived ? "派生" : "直接",
    authoritative,
    warnBadge: authoritative ? "" : "⚠ 仅展示/质量",
  };
}

export function buildSubjectsView(
  subjects: EnterpriseSubjectView[] | null,
  error: AdminErrorLike,
  loading: boolean
): {
  kind: "loading" | "empty" | "error" | "forbidden" | "ready";
  subjects: SubjectRowView[];
  notice: string;
} {
  if (loading) return { kind: "loading", subjects: [], notice: "" };
  // 403 = 权限不足（显式说，不显示成空列表）
  const err = normalizeAdminError(error);
  if (err.status === 403) {
    return { kind: "forbidden", subjects: [], notice: SUBJECTS_FORBIDDEN_TEXT };
  }
  if (err.message) return { kind: "error", subjects: [], notice: err.message };
  if (!subjects) return { kind: "loading", subjects: [], notice: "" };
  if (!subjects.length) {
    return { kind: "empty", subjects: [], notice: "暂无企业主题" };
  }
  return {
    kind: "ready",
    subjects: subjects.map((s) => ({
      subject: String(s.subject || ""),
      name: String(s.name || s.subject || ""),
      grain: String(s.grain || "—"),
      publishable: Boolean(s.publishable),
      maturityText: s.publishable ? "可发布" : "未成熟",
      maturityTone: s.publishable ? "hit" : "warn",
      limitations: Array.isArray(s.limitations) ? s.limitations.map(String) : [],
      metrics: Array.isArray(s.metrics) ? s.metrics.map(metricRowView) : [],
    })),
    notice: "",
  };
}

/** sample 单元格脱敏：凭据类内容掩码，其余原样。 */
export function maskSampleCell(v: unknown): string {
  if (v === null || v === undefined) return "—";
  let s = typeof v === "string" ? v : String(v);
  s = s.replace(
    /(sk-[A-Za-z0-9_-]{6,}|(api[_-]?key|password|token|secret)\s*[=:]\s*\S+)/gi,
    "***"
  );
  return s;
}

export type SampleTableView = {
  kind: "loading" | "empty" | "ready";
  columns: string[];
  cells: string[][];
};

/** sample 行 → 最多 5 行脱敏表格视图（形状不符/空 → empty）。 */
export function buildSampleView(rows: unknown): SampleTableView {
  if (!Array.isArray(rows) || !rows.length) {
    return { kind: "empty", columns: [], cells: [] };
  }
  const first = rows[0];
  if (!first || typeof first !== "object") {
    return { kind: "empty", columns: [], cells: [] };
  }
  const columns = Object.keys(first as Record<string, unknown>);
  const cells = rows.slice(0, 5).map((r) =>
    columns.map((c) => maskSampleCell((r as Record<string, unknown>)[c]))
  );
  return { kind: "ready", columns, cells };
}

type TabId = "metrics" | "subjects" | "retrieval" | "documents" | "indexing";

const TABS: { id: TabId; label: string }[] = [
  { id: "metrics", label: "指标词典" },
  { id: "subjects", label: "主题与指标" },
  { id: "retrieval", label: "检索与切片" },
  { id: "documents", label: "制度文档" },
  { id: "indexing", label: "索引与切块" },
];

// --- L2：制度文档真数据（GET /api/admin/knowledge/documents） -------------
// 硬编码假常量（CATEGORIES/DOCS/虚构摘录）已删除：
// 分类/篇数/文档行/详情全部来自服务端契约。

export type DocEntryView = {
  doc_id: string;
  title: string;
  version: string;
  status: string;
  statusTone: "hit" | "warn" | "neutral";
  owner_dept: string;
  effective_range: string;
  doc_type: string;
  readScopesText: string;
};

export type DocCategoryView = { id: string; name: string; count: number };

export type DocumentsView = {
  kind: "loading" | "empty" | "error" | "forbidden" | "ready";
  pack: string;
  docCount: number;
  categories: DocCategoryView[];
  statusOptions: string[];
  /** 非 ready 态的提示文案（403=无权限 / 200 空=暂无文档 / 错误=原文） */
  notice: string;
};

export const EMPTY_CATEGORY_TEXT = "该分类暂无文档";

// --- 小修：403 ≠ 无数据 —— 权限不足必须显式说，绝不能显示成空目录 -------

export type AdminErrorLike =
  | string
  | { status?: number | null; message?: string }
  | null;

export const DOC_FORBIDDEN_TEXT =
  "无权查看制度目录（需要「查看文档」或「发布配置」权限）";
export const SUBJECTS_FORBIDDEN_TEXT = "无权查看主题与指标（需要管理权限）";
export const RETRIEVAL_FORBIDDEN_TEXT = "无权查看检索与切片配置（需要管理权限）";
export const INDEX_FORBIDDEN_TEXT = "无权查看索引与切块状态（需要管理权限）";

/** 错误归一：字符串（旧调用/测试）无状态 → 按普通错误处理。 */
export function normalizeAdminError(err: AdminErrorLike): {
  status: number | null;
  message: string;
} {
  if (!err) return { status: null, message: "" };
  if (typeof err === "string") return { status: null, message: err };
  return { status: err.status ?? null, message: String(err.message || "") };
}

export function docStatusTone(status: string): "hit" | "warn" | "neutral" {
  const s = (status || "").toLowerCase();
  if (s.includes("生效") || s.includes("publish") || s.includes("effective") || s.includes("active")) {
    return "hit";
  }
  if (s.includes("候选") || s.includes("candidate") || s.includes("draft") || s.includes("待")) {
    return "warn";
  }
  return "neutral";
}

function docEntry(raw: unknown): DocEntryView {
  const d = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const status = String(d.status || "—");
  const scopes = Array.isArray(d.read_scopes)
    ? (d.read_scopes as unknown[]).map(String)
    : [];
  return {
    doc_id: String(d.doc_id || "—"),
    title: String(d.title || d.doc_id || "—"),
    version: String(d.version || "—"),
    status,
    statusTone: docStatusTone(status),
    owner_dept: String(d.owner_dept || "—"),
    effective_range: String(d.effective_range || "—"),
    doc_type: String(d.doc_type || "—"),
    readScopesText: scopes.length ? scopes.join("、") : "—",
  };
}

export function buildDocumentsView(
  payload: unknown,
  error: AdminErrorLike,
  loading: boolean
): DocumentsView {
  const base: DocumentsView = {
    kind: "loading",
    pack: "—",
    docCount: 0,
    categories: [],
    statusOptions: [],
    notice: "",
  };
  if (loading) return base;
  // 403 = 权限不足（显式说，不显示成空目录）；其他错误照原文
  const err = normalizeAdminError(error);
  if (err.status === 403) {
    return { ...base, kind: "forbidden", notice: DOC_FORBIDDEN_TEXT };
  }
  if (err.message) return { ...base, kind: "error", notice: err.message };
  const p = (payload && typeof payload === "object" ? payload : {}) as Record<string, unknown>;
  const rawCats = Array.isArray(p.categories) ? (p.categories as unknown[]) : [];
  const categories: DocCategoryView[] = rawCats.map((c) => {
    const g = (c && typeof c === "object" ? c : {}) as Record<string, unknown>;
    const docs = Array.isArray(g.docs) ? (g.docs as unknown[]).map(docEntry) : [];
    return {
      id: String(g.category || ""),
      name: String(g.category || "未命名分类"),
      count: typeof g.count === "number" ? g.count : docs.length,
    };
  });
  const docs = rawCats
    .flatMap((c) => (((c as Record<string, unknown>) || {}).docs as unknown[]) || [])
    .map(docEntry);
  const statusOptions = [...new Set(docs.map((d) => d.status).filter((s) => s && s !== "—"))];
  const docCount = typeof p.doc_count === "number" ? p.doc_count : docs.length;
  const pack = String(p.pack || "—");
  if (!categories.length) {
    // 200 但分类为空 —— 才是「暂无文档」
    return {
      kind: "empty",
      pack,
      docCount,
      categories,
      statusOptions,
      notice: EMPTY_CATEGORY_TEXT,
    };
  }
  return {
    kind: "ready",
    pack,
    docCount,
    categories,
    statusOptions,
    notice: "",
  };
}

export function docsOfCategory(payload: unknown, category: string): DocEntryView[] {
  const p = (payload && typeof payload === "object" ? payload : {}) as Record<string, unknown>;
  const rawCats = Array.isArray(p.categories) ? (p.categories as unknown[]) : [];
  const hit = rawCats.find(
    (c) => String(((c as Record<string, unknown>) || {}).category || "") === category
  );
  const docs =
    hit && Array.isArray((hit as Record<string, unknown>).docs)
      ? ((hit as Record<string, unknown>).docs as unknown[])
      : [];
  return docs.map(docEntry);
}

/** 右侧真实详情（服务端字段原样投影，不编造摘录）。 */
export function docDetailRows(doc: DocEntryView): Array<[string, string]> {
  return [
    ["文档编号", doc.doc_id],
    ["版本", doc.version],
    ["状态", doc.status],
    ["归口部门", doc.owner_dept],
    ["有效期", doc.effective_range],
    ["文档类型", doc.doc_type],
    ["阅读范围", doc.readScopesText],
  ];
}

// --- P7-B：检索与切片配置（检索 profile / 切片 / 上下文，候选→发布） -----
// 纯逻辑在 knowledgeConfigView.ts（单测覆盖）；这里只做取数与接线。
// 保存=候选（标注「候选 → 需发布才生效」）；发布前显示差异摘要；
// 保存成功/失败都不清空表单（saveOutcomeView 原样交回草稿）。

function DiffList({ lines }: { lines: string[] }) {
  if (!lines.length) return null;
  return (
    <div style={{ margin: "6px 0" }}>
      <b style={{ fontSize: 13 }}>发布前差异摘要：</b>
      <ul style={{ margin: "2px 0", paddingLeft: 18 }}>
        {lines.map((l, i) => (
          <li key={i} style={{ fontSize: 13 }}>
            {l}
          </li>
        ))}
      </ul>
    </div>
  );
}

function OutcomeBadge({ outcome }: { outcome: OutcomeView | null }) {
  if (!outcome) return null;
  return (
    <span
      className={"badge " + (outcome.tone === "hit" ? "badge-hit" : "badge-warn")}
      role="status"
    >
      {outcome.message}
    </span>
  );
}

function ErrList({ errs }: { errs: string[] }) {
  if (!errs.length) return null;
  return (
    <ul style={{ margin: "2px 0", paddingLeft: 18 }}>
      {errs.map((e, i) => (
        <li key={i} style={{ fontSize: 13, color: "#b33" }}>
          {e}
        </li>
      ))}
    </ul>
  );
}

function RetrievalConfigTab() {
  // K1：后台 API 必须带真实 CSRF（空 csrf 头会被服务端 CSRF_FAILED 403）
  const { me, ready } = useAuth();
  // null（未就绪/空）→ ""，各请求点以 !csrf 守卫不发请求
  const csrf = adminRequestCsrf(ready, me?.csrf_token) ?? "";
  const [cfg, setCfg] = useState<KnowledgeSettings | null>(null);
  const [err, setErr] = useState<AdminErrorLike>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState("");
  // 草稿只在首次加载时初始化：保存成功/失败、重拉配置都不清空表单
  const initRef = useRef(false);
  const [rDraft, setRDraft] = useState<RetrievalDraft>({
    profile: "",
    candidateK: "",
    packedK: "",
    rerank: false,
  });
  const [cDraft, setCDraft] = useState<ChunkingDraft>({
    strategy: "",
    length: "",
    overlap: "",
    headingPath: "",
  });
  const [xDraft, setXDraft] = useState<ContextDraft>({
    layers: [],
    tokenBudget: "",
    perDocCap: "",
    dedupe: false,
  });
  const [rErrs, setRErrs] = useState<string[]>([]);
  const [cErrs, setCErrs] = useState<string[]>([]);
  const [xErrs, setXErrs] = useState<string[]>([]);
  const [rOut, setROut] = useState<OutcomeView | null>(null);
  const [cOut, setCOut] = useState<OutcomeView | null>(null);
  const [xOut, setXOut] = useState<OutcomeView | null>(null);

  const load = async () => {
    if (!csrf) return; // 未就绪/无 CSRF 不发请求
    setLoading(true);
    setErr(null);
    try {
      const body = await fetchKnowledgeSettings(csrf);
      setCfg(body);
      if (!initRef.current) {
        initRef.current = true;
        const rv = buildRetrievalView(body?.retrieval);
        const cv = buildChunkingView(body?.chunking);
        const xv = buildContextView(body?.context);
        setRDraft({
          profile: rv.profile === "—" ? "" : rv.profile,
          candidateK: rv.candidateK === "—" ? "" : rv.candidateK,
          packedK: rv.packedK === "—" ? "" : rv.packedK,
          rerank: rv.rerank,
        });
        setCDraft({
          strategy: cv.strategy === "—" ? "" : cv.strategy,
          length: cv.length === "—" ? "" : cv.length,
          overlap: cv.overlap === "—" ? "" : cv.overlap,
          headingPath: cv.headingPath,
        });
        setXDraft({
          layers: xv.layers.filter((l) => l.enabled).map((l) => l.id),
          tokenBudget: xv.tokenBudget === "—" ? "" : xv.tokenBudget,
          perDocCap: xv.perDocCap === "—" ? "" : xv.perDocCap,
          dedupe: xv.dedupe,
        });
      }
    } catch (e) {
      setErr(
          e instanceof ApiError
            ? { status: e.status, message: e.message }
            : { status: null, message: String(e) }
        );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [csrf]);

  const rView = buildRetrievalView(cfg?.retrieval);
  const cView = buildChunkingView(cfg?.chunking);
  const xView = buildContextView(cfg?.context);

  // 发布前差异摘要：服务端有候选用候选，否则用当前草稿预览差异
  const rDiff = diffSummary(
    {
      profile: rView.profile,
      candidate_k: rView.candidateK,
      packed_k: rView.packedK,
      rerank: rView.rerank,
    },
    {
      profile: rDraft.profile,
      candidate_k: rDraft.candidateK,
      packed_k: rDraft.packedK,
      rerank: rDraft.rerank,
    }
  );
  const chunkActive = (cfg?.chunking?.active || {}) as Record<string, unknown>;
  const chunkCandidate = cfg?.chunking?.candidate || {};
  const chunkPending = (
    Object.keys(chunkCandidate).length
      ? chunkCandidate
      : {
          strategy: cDraft.strategy,
          length: cDraft.length,
          overlap: cDraft.overlap,
          heading_path: cDraft.headingPath,
        }
  ) as Record<string, unknown>;
  const cDiff = diffSummary(chunkActive, chunkPending);
  const ctxActive = (cfg?.context?.active || {}) as Record<string, unknown>;
  const ctxCandidate = cfg?.context?.candidate || {};
  const ctxPending = (
    Object.keys(ctxCandidate).length
      ? ctxCandidate
      : {
          layers: xDraft.layers,
          token_budget: xDraft.tokenBudget,
          per_doc_cap: xDraft.perDocCap,
          dedupe: xDraft.dedupe,
        }
  ) as Record<string, unknown>;
  const xDiff = diffSummary(ctxActive, ctxPending);

  const onSaveRetrieval = async () => {
    const errs = validateRetrievalDraft(rDraft);
    setRErrs(errs);
    if (errs.length) return;
    setBusy("retrieval");
    try {
      const res = await switchRetrievalProfile(csrf, {
        profile: rDraft.profile,
        candidate_k: Number(rDraft.candidateK),
        packed_k: Number(rDraft.packedK),
        rerank: rDraft.rerank,
      });
      const saved = saveOutcomeView(rDraft, true, (res.warnings || []).join("；"));
      setRDraft(saved.draft);
      setROut(saved.outcome);
      await load();
    } catch (e) {
      const saved = saveOutcomeView(
        rDraft,
        false,
        e instanceof ApiError ? e.message : String(e)
      );
      setRDraft(saved.draft);
      setROut(saved.outcome);
    } finally {
      setBusy("");
    }
  };
  const onPublishRetrieval = async () => {
    setBusy("retrieval-publish");
    try {
      await publishRetrieval(csrf);
      setROut(publishOutcomeView(true, "已发布：检索配置生效"));
      await load();
    } catch (e) {
      setROut(
        publishOutcomeView(false, e instanceof ApiError ? e.message : String(e))
      );
    } finally {
      setBusy("");
    }
  };
  const onRollbackRetrieval = async () => {
    setBusy("retrieval-rollback");
    try {
      await rollbackRetrieval(csrf);
      setROut(publishOutcomeView(true, "已回滚：候选已丢弃"));
      await load();
    } catch (e) {
      setROut(
        publishOutcomeView(false, e instanceof ApiError ? e.message : String(e))
      );
    } finally {
      setBusy("");
    }
  };

  const onSaveChunking = async () => {
    const errs = validateChunkingDraft(cDraft, cView.strategies);
    setCErrs(errs);
    if (errs.length) return;
    setBusy("chunking");
    try {
      const res = await saveChunkingCandidate(csrf, {
        strategy: cDraft.strategy,
        length: Number(cDraft.length),
        overlap: Number(cDraft.overlap),
        heading_path: cDraft.headingPath,
      });
      const saved = saveOutcomeView(cDraft, true, (res.warnings || []).join("；"));
      setCDraft(saved.draft);
      setCOut(saved.outcome);
      await load();
    } catch (e) {
      const saved = saveOutcomeView(
        cDraft,
        false,
        e instanceof ApiError ? e.message : String(e)
      );
      setCDraft(saved.draft);
      setCOut(saved.outcome);
    } finally {
      setBusy("");
    }
  };
  const onPublishChunking = async () => {
    setBusy("chunking-publish");
    try {
      await publishChunking(csrf);
      setCOut(publishOutcomeView(true, "已发布：切片配置生效"));
      await load();
    } catch (e) {
      setCOut(
        publishOutcomeView(false, e instanceof ApiError ? e.message : String(e))
      );
    } finally {
      setBusy("");
    }
  };
  const onRollbackChunking = async () => {
    setBusy("chunking-rollback");
    try {
      await rollbackChunking(csrf);
      setCOut(publishOutcomeView(true, "已回滚：候选已丢弃"));
      await load();
    } catch (e) {
      setCOut(
        publishOutcomeView(false, e instanceof ApiError ? e.message : String(e))
      );
    } finally {
      setBusy("");
    }
  };

  const onSaveContext = async () => {
    const errs = validateContextDraft(xDraft);
    setXErrs(errs);
    if (errs.length) return;
    setBusy("context");
    try {
      const res = await saveContextCandidate(csrf, {
        layers: xDraft.layers,
        token_budget: Number(xDraft.tokenBudget),
        per_doc_cap: Number(xDraft.perDocCap),
        dedupe: xDraft.dedupe,
      });
      const saved = saveOutcomeView(xDraft, true, (res.warnings || []).join("；"));
      setXDraft(saved.draft);
      setXOut(saved.outcome);
      await load();
    } catch (e) {
      const saved = saveOutcomeView(
        xDraft,
        false,
        e instanceof ApiError ? e.message : String(e)
      );
      setXDraft(saved.draft);
      setXOut(saved.outcome);
    } finally {
      setBusy("");
    }
  };
  const onPublishContext = async () => {
    setBusy("context-publish");
    try {
      await publishContext(csrf);
      setXOut(publishOutcomeView(true, "已发布：上下文配置生效"));
      await load();
    } catch (e) {
      setXOut(
        publishOutcomeView(false, e instanceof ApiError ? e.message : String(e))
      );
    } finally {
      setBusy("");
    }
  };
  const onRollbackContext = async () => {
    setBusy("context-rollback");
    try {
      await rollbackContext(csrf);
      setXOut(publishOutcomeView(true, "已回滚：候选已丢弃"));
      await load();
    } catch (e) {
      setXOut(
        publishOutcomeView(false, e instanceof ApiError ? e.message : String(e))
      );
    } finally {
      setBusy("");
    }
  };

  return (
    <div>
      {loading ? (
        <div className="state-loading">
          <span className="dot" />
          加载检索/切片/上下文配置…
        </div>
      ) : null}
      {err ? (
        <p className="note" role="alert">
          {normalizeAdminError(err).message}
        </p>
      ) : null}

      {normalizeAdminError(err).status === 403 ? (
        <div className="panel">
          <p className="note" role="alert">
            {RETRIEVAL_FORBIDDEN_TEXT}
          </p>
        </div>
      ) : (
        <>
      <div className="panel">
        <h3 style={{ marginTop: 0 }}>检索 profile</h3>
        {rView.candidatePending ? (
          <p className="note note-info" role="status">
            {candidateNotice(true)}
          </p>
        ) : null}
        <div className="form-row">
          <label>活动 profile</label>
          <code>{rView.profile}</code>
          <span className="hint">
            指纹
            <code style={{ fontSize: 11 }}>{rView.fingerprint}</code>
          </span>
        </div>
        <div className="form-row">
          <label>候选参数</label>
          <input
            aria-label="profile"
            value={rDraft.profile}
            onChange={(ev) => setRDraft({ ...rDraft, profile: ev.target.value })}
            style={{ width: 130 }}
          />
          <input
            aria-label="candidate_k"
            value={rDraft.candidateK}
            onChange={(ev) => setRDraft({ ...rDraft, candidateK: ev.target.value })}
            placeholder="candidate_k"
            style={{ width: 90 }}
          />
          <input
            aria-label="packed_k"
            value={rDraft.packedK}
            onChange={(ev) => setRDraft({ ...rDraft, packedK: ev.target.value })}
            placeholder="packed_k"
            style={{ width: 90 }}
          />
          <label
            style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 13 }}
          >
            <input
              type="checkbox"
              checked={rDraft.rerank}
              onChange={(ev) => setRDraft({ ...rDraft, rerank: ev.target.checked })}
            />
            rerank
          </label>
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void onSaveRetrieval()}
            disabled={busy !== "" || !csrf}
          >
            保存候选
          </button>
        </div>
        <ErrList errs={rErrs} />
        <DiffList lines={rDiff} />
        <div className="form-row">
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void onPublishRetrieval()}
            disabled={busy !== "" || !csrf}
          >
            发布
          </button>
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void onRollbackRetrieval()}
            disabled={busy !== "" || !csrf}
          >
            回滚
          </button>
          <OutcomeBadge outcome={rOut} />
        </div>
      </div>

      <div className="panel">
        <h3 style={{ marginTop: 0 }}>切片</h3>
        {cView.candidatePending ? (
          <p className="note note-info" role="status">
            {candidateNotice(true)}
          </p>
        ) : null}
        <div className="form-row">
          <label>策略</label>
          <select
            aria-label="切片策略"
            value={cDraft.strategy}
            onChange={(ev) => setCDraft({ ...cDraft, strategy: ev.target.value })}
          >
            {(cView.strategies.length ? cView.strategies : [cDraft.strategy || "fixed"]).map(
              (s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              )
            )}
          </select>
          <input
            aria-label="chunk 长度"
            value={cDraft.length}
            onChange={(ev) => setCDraft({ ...cDraft, length: ev.target.value })}
            placeholder="长度"
            style={{ width: 80 }}
          />
          <input
            aria-label="overlap"
            value={cDraft.overlap}
            onChange={(ev) => setCDraft({ ...cDraft, overlap: ev.target.value })}
            placeholder="overlap"
            style={{ width: 80 }}
          />
          <input
            aria-label="heading_path"
            value={cDraft.headingPath}
            onChange={(ev) => setCDraft({ ...cDraft, headingPath: ev.target.value })}
            placeholder="heading_path"
            style={{ width: 140 }}
          />
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void onSaveChunking()}
            disabled={busy !== "" || !csrf}
          >
            保存候选
          </button>
        </div>
        {cView.metricsText ? (
          <p className="hint" style={{ margin: "2px 0" }}>
            预览统计：{cView.metricsText}
          </p>
        ) : null}
        <ErrList errs={cErrs} />
        <DiffList lines={cDiff} />
        <div className="form-row">
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void onPublishChunking()}
            disabled={busy !== "" || !csrf}
          >
            发布
          </button>
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void onRollbackChunking()}
            disabled={busy !== "" || !csrf}
          >
            回滚
          </button>
          <OutcomeBadge outcome={cOut} />
        </div>
      </div>

      <div className="panel">
        <h3 style={{ marginTop: 0 }}>上下文</h3>
        {xView.candidatePending ? (
          <p className="note note-info" role="status">
            {candidateNotice(true)}
          </p>
        ) : null}
        <div className="form-row">
          <label>层开关</label>
          {xView.layers.map((l) => (
            <label
              key={l.id}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
                marginRight: 10,
                fontSize: 13,
              }}
            >
              <input
                type="checkbox"
                checked={xDraft.layers.includes(l.id)}
                onChange={(ev) =>
                  setXDraft((d) => ({
                    ...d,
                    layers: ev.target.checked
                      ? [...d.layers, l.id]
                      : d.layers.filter((x) => x !== l.id),
                  }))
                }
              />
              {l.label}
            </label>
          ))}
        </div>
        <div className="form-row">
          <label>token 预算</label>
          <input
            aria-label="token 预算"
            value={xDraft.tokenBudget}
            onChange={(ev) => setXDraft({ ...xDraft, tokenBudget: ev.target.value })}
            style={{ width: 90 }}
          />
          <label>每文档块上限</label>
          <input
            aria-label="每文档块上限"
            value={xDraft.perDocCap}
            onChange={(ev) => setXDraft({ ...xDraft, perDocCap: ev.target.value })}
            style={{ width: 70 }}
          />
          <label
            style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 13 }}
          >
            <input
              type="checkbox"
              checked={xDraft.dedupe}
              onChange={(ev) => setXDraft({ ...xDraft, dedupe: ev.target.checked })}
            />
            去重
          </label>
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void onSaveContext()}
            disabled={busy !== "" || !csrf}
          >
            保存候选
          </button>
        </div>
        <ErrList errs={xErrs} />
        <DiffList lines={xDiff} />
        <div className="form-row">
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void onPublishContext()}
            disabled={busy !== "" || !csrf}
          >
            发布
          </button>
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void onRollbackContext()}
            disabled={busy !== "" || !csrf}
          >
            回滚
          </button>
          <OutcomeBadge outcome={xOut} />
        </div>
      </div>
        </>
      )}
    </div>
  );
}

// --- L4：索引与切块真数据（settings/knowledge + index-status + reindex） --
// 硬编码切块样例常量已删除；取不到数据显示「未接入」空态。

export const INDEX_EMPTY_TEXT = "未接入";

export type IndexingView = {
  kind: "loading" | "empty" | "error" | "forbidden" | "ready";
  notice: string;
  strategy: string;
  length: string;
  overlap: string;
  headingPath: string;
  chunksMetric: string;
  avgChars: string;
  overlongChunks: string;
  maxChars: string;
  fingerprint: string;
  storedFingerprint: string;
  consistent: boolean | null;
  consistencyText: string;
  consistencyTone: "hit" | "warn" | "neutral";
  indexChunks: string;
  points: string;
  lastBuiltAt: string;
  lastError: string;
};

function rec(v: unknown): Record<string, unknown> {
  return v && typeof v === "object" ? (v as Record<string, unknown>) : {};
}

function ival(v: unknown): string {
  return v === null || v === undefined || v === "" ? "—" : String(v);
}

export function buildIndexingView(
  chunking: unknown,
  indexStatus: unknown,
  error: AdminErrorLike,
  loading: boolean
): IndexingView {
  const base: IndexingView = {
    kind: "loading",
    notice: "",
    strategy: "—",
    length: "—",
    overlap: "—",
    headingPath: "—",
    chunksMetric: "—",
    avgChars: "—",
    overlongChunks: "—",
    maxChars: "—",
    fingerprint: "—",
    storedFingerprint: "—",
    consistent: null,
    consistencyText: "未生成",
    consistencyTone: "neutral",
    indexChunks: "—",
    points: "—",
    lastBuiltAt: "—",
    lastError: "—",
  };
  if (loading) return base;
  // 403 = 权限不足（显式说，不显示成「未接入」）
  const err = normalizeAdminError(error);
  if (err.status === 403) {
    return { ...base, kind: "forbidden", notice: INDEX_FORBIDDEN_TEXT };
  }
  if (err.message) return { ...base, kind: "error", notice: err.message };
  const ch = rec(chunking);
  const active = rec(ch.active);
  // active 可能嵌套 config（active.config.{strategy,...}）；L5 起生效参数在
  // config.params（后端 effective 合并值），需与平铺字段合并，params 优先。
  const cfg = rec(active.config);
  const cfgParams = rec(cfg.params);
  const mergedCfg =
    Object.keys(cfgParams).length > 0 ? { ...cfg, ...cfgParams } : cfg;
  const src = Object.keys(mergedCfg).length ? mergedCfg : active;
  const metrics = rec(ch.metrics);
  const st = rec(indexStatus);
  const hasData = Object.keys(ch).length > 0 || Object.keys(st).length > 0;
  if (!hasData) {
    return { ...base, kind: "empty", notice: INDEX_EMPTY_TEXT };
  }
  const consistent =
    typeof st.consistent === "boolean" ? st.consistent : null;
  return {
    kind: "ready",
    strategy: ival(src.strategy),
    length: ival(src.length ?? src.chunk_size),
    overlap: ival(src.overlap),
    headingPath: ival(src.heading_path),
    chunksMetric: ival(metrics.chunks),
    avgChars: ival(metrics.avg_chars),
    overlongChunks: ival(metrics.overlong_chunks),
    maxChars: ival(metrics.max_chars),
    fingerprint: ival(st.fingerprint),
    storedFingerprint: ival(st.stored_fingerprint),
    consistent,
    consistencyText:
      consistent === null ? "未生成" : consistent ? "一致" : "不一致",
    consistencyTone:
      consistent === null ? "neutral" : consistent ? "hit" : "warn",
    indexChunks: ival(st.chunks),
    points: ival(st.points),
    lastBuiltAt: ival(st.last_built_at),
    lastError: st.last_error ? String(st.last_error) : "—",
    notice: "",
  };
}

/** 重建结果前后对比（chunks/points/指纹/耗时）。 */
export function reindexNotice(
  before: { chunks: string; points: string; fingerprint: string },
  after: unknown
): string {
  const a = rec(after);
  return (
    "重建完成：chunks " + before.chunks + " → " + ival(a.chunks) +
    " · points " + before.points + " → " + ival(a.points) +
    " · 指纹 " + String(a.fingerprint || "—") +
    " · 耗时 " + ival(a.duration_ms) + " ms"
  );
}

function IndexingTab() {
  const { me, ready } = useAuth();
  const csrf = adminRequestCsrf(ready, me?.csrf_token) ?? "";
  const [chunking, setChunking] = useState<unknown>(null);
  const [status, setStatus] = useState<unknown>(null);
  const [err, setErr] = useState<AdminErrorLike>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  const load = async () => {
    if (!csrf) return;
    setLoading(true);
    setErr(null);
    try {
      const [k, s] = await Promise.all([
        fetchKnowledgeSettings(csrf),
        fetchIndexStatus(csrf),
      ]);
      setChunking((k && (k as { chunking?: unknown }).chunking) ?? null);
      setStatus(s);
    } catch (e) {
      setChunking(null);
      setStatus(null);
      setErr(
          e instanceof ApiError
            ? { status: e.status, message: e.message }
            : { status: null, message: String(e) }
        );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [csrf]);

  const view = buildIndexingView(chunking, status, err, loading);

  const onReindex = async () => {
    if (!csrf) return;
    setBusy(true);
    setNotice("");
    try {
      const before = {
        chunks: view.indexChunks,
        points: view.points,
        fingerprint: view.fingerprint,
      };
      const result = await rebuildIndex(csrf);
      setNotice(reindexNotice(before, result));
      await load();
    } catch (e) {
      setNotice("重建失败：" + (e instanceof ApiError ? e.message : String(e)));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="panel">
      <h3>索引与切块</h3>
      {loading ? <p className="muted">加载索引与切块状态…</p> : null}
      {err ? (
        <p className="note" role="alert">
          {normalizeAdminError(err).message}
        </p>
      ) : null}
      {view.kind === "forbidden" || view.kind === "empty" ? (
        <div className="state-empty">{view.notice}</div>
      ) : view.kind === "ready" ? (
        <>
          <table>
            <thead>
              <tr>
                <th>切片策略</th>
                <th>长度</th>
                <th>overlap</th>
                <th>heading_path</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>{view.strategy}</td>
                <td>{view.length}</td>
                <td>{view.overlap}</td>
                <td>{view.headingPath}</td>
              </tr>
            </tbody>
          </table>
          <table style={{ marginTop: 12 }}>
            <thead>
              <tr>
                <th>chunks 数</th>
                <th>平均长度</th>
                <th>过长块</th>
                <th>长度上限</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>{view.chunksMetric}</td>
                <td>{view.avgChars}</td>
                <td>{view.overlongChunks}</td>
                <td>{view.maxChars}</td>
              </tr>
            </tbody>
          </table>
          <table style={{ marginTop: 12 }}>
            <thead>
              <tr>
                <th>索引指纹</th>
                <th>一致性</th>
                <th>chunks</th>
                <th>points</th>
                <th>最近构建</th>
                <th>最近错误</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>
                  <code style={{ fontSize: 11 }}>{view.fingerprint}</code>
                </td>
                <td>
                  <span className={`badge badge-${view.consistencyTone}`}>
                    {view.consistencyText}
                  </span>
                </td>
                <td>{view.indexChunks}</td>
                <td>{view.points}</td>
                <td>{view.lastBuiltAt}</td>
                <td>{view.lastError}</td>
              </tr>
            </tbody>
          </table>
          <div className="form-row" style={{ marginTop: 12 }}>
            <button
              type="button"
              className="btn-ghost"
              onClick={() => void onReindex()}
              disabled={busy || !csrf || loading}
            >
              {busy ? "重建中…" : "重建索引"}
            </button>
            {notice ? (
              <span role="status" className="hint">
                {notice}
              </span>
            ) : null}
          </div>
        </>
      ) : null}
      <p className="note note-info" style={{ marginTop: 12 }}>
        过滤或top-k变化不一律重嵌入；embedding模型或切块变化需兼容索引。
      </p>
      {/* M2 O03：检索/打包/生成分段诊断（不做单一总分） */}
      <StageDiagnosticsView diag={null} />
    </div>
  );
}

export function DocumentsMetricsPage() {
  // K1：后台 API 必须带真实 CSRF（空 csrf 头会被服务端 CSRF_FAILED 403）
  const { me, ready } = useAuth();
  // null（未就绪/空）→ ""，各请求点以 !csrf 守卫不发请求
  const csrf = adminRequestCsrf(ready, me?.csrf_token) ?? "";
  const [tab, setTab] = useState<TabId>("documents");
  // L2：制度文档真数据（分类/文档/详情全部来自服务端契约）
  const [docsPayload, setDocsPayload] = useState<unknown>(null);
  const [docsErr, setDocsErr] = useState<AdminErrorLike>(null);
  const [docsLoading, setDocsLoading] = useState(false);
  const [category, setCategory] = useState("");
  const [selectedDoc, setSelectedDoc] = useState("");
  // 版本表工具条：状态筛选（选项来自真实数据）+ 名称搜索
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  // M1 V01：语义模型真实数据（GET 只读，凭会话 Cookie 鉴权）
  const [models, setModels] = useState<SemanticModelEntry[] | null>(null);
  const [modelErr, setModelErr] = useState("");
  const [modelLoading, setModelLoading] = useState(false);
  const [detail, setDetail] = useState<ModelDetailView | null>(null);
  const [detailErr, setDetailErr] = useState("");
  // 授权预览按需加载（默认不渲染数据行）
  const [previewOpen, setPreviewOpen] = useState(false);
  // P6-B：主题与指标（GET /api/admin/enterprise/subjects + sample）
  const [subjects, setSubjects] = useState<EnterpriseSubjectView[] | null>(null);
  const [subjectsErr, setSubjectsErr] = useState<AdminErrorLike>(null);
  const [subjectsLoading, setSubjectsLoading] = useState(false);
  const [activeSubject, setActiveSubject] = useState("");
  const [sampleRows, setSampleRows] = useState<Record<string, unknown>[] | null>(null);
  const [sampleErr, setSampleErr] = useState("");
  const [sampleLoading, setSampleLoading] = useState(false);

  useEffect(() => {
    if (tab !== "metrics" || !csrf) return; // K1：无 CSRF 不发请求
    let alive = true;
    setModelLoading(true);
    setModelErr("");
    fetchSemanticModels(csrf)
      .then((body) => {
        if (alive) setModels(body.models);
      })
      .catch((e) => {
        if (alive) {
          setModels(null);
          setModelErr(e instanceof ApiError ? e.message : String(e));
        }
      })
      .finally(() => {
        if (alive) setModelLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [tab, csrf]);

  const modelView = buildModelView(models, modelErr, modelLoading);

  const firstModelId = modelView.rows[0]?.model_id || "";
  useEffect(() => {
    if (tab !== "metrics" || !firstModelId || !csrf) {
      return;
    }
    let alive = true;
    setDetailErr("");
    fetchSemanticModel(firstModelId, csrf)
      .then((body) => {
        if (alive) setDetail(body);
      })
      .catch((e) => {
        if (alive) {
          setDetail(null);
          setDetailErr(e instanceof ApiError ? e.message : String(e));
        }
      });
    return () => {
      alive = false;
    };
  }, [tab, firstModelId, csrf]);

  // P6-B：主题列表（tab 打开时只读拉取；cookie 鉴权）
  useEffect(() => {
    if (tab !== "subjects" || !csrf) return; // K1：无 CSRF 不发请求
    let alive = true;
    setSubjectsLoading(true);
    setSubjectsErr(null);
    fetchEnterpriseSubjects(csrf)
      .then((body) => {
        if (alive) setSubjects(Array.isArray(body.subjects) ? body.subjects : []);
      })
      .catch((e) => {
        if (alive) {
          setSubjects(null);
          setSubjectsErr(
            e instanceof ApiError
              ? { status: e.status, message: e.message }
              : { status: null, message: String(e) }
          );
        }
      })
      .finally(() => {
        if (alive) setSubjectsLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [tab, csrf]);

  const subjectsView = buildSubjectsView(subjects, subjectsErr, subjectsLoading);
  const currentSubject =
    subjectsView.subjects.find((s) => s.subject === activeSubject) ||
    subjectsView.subjects[0] ||
    null;
  const sampleView = buildSampleView(sampleRows);

  // P6-B：选中主题 → 拉 sample 5 行（脱敏展示）
  useEffect(() => {
    if (tab !== "subjects" || !csrf) return;
    const list = subjects || [];
    const picked = list.find((x) => x.subject === activeSubject) || list[0];
    if (!picked) return;
    let alive = true;
    setSampleLoading(true);
    setSampleErr("");
    setSampleRows(null);
    fetchEnterpriseSubjectSample(picked.subject, csrf, 5)
      .then((body) => {
        if (alive) setSampleRows(Array.isArray(body.rows) ? body.rows : []);
      })
      .catch((e) => {
        if (alive) {
          setSampleRows(null);
          setSampleErr(e instanceof ApiError ? e.message : String(e));
        }
      })
      .finally(() => {
        if (alive) setSampleLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [tab, subjects, activeSubject, csrf]);

  // L2：制度文档真数据（K1 CSRF 门禁：未就绪/空 csrf 不发请求）
  useEffect(() => {
    if (tab !== "documents" || !csrf) return;
    let alive = true;
    setDocsLoading(true);
    setDocsErr(null);
    fetchKnowledgeDocuments(csrf)
      .then((body) => {
        if (alive) setDocsPayload(body);
      })
      .catch((e) => {
        if (alive) {
          setDocsPayload(null);
          setDocsErr(
            e instanceof ApiError
              ? { status: e.status, message: e.message }
              : { status: null, message: String(e) }
          );
        }
      })
      .finally(() => {
        if (alive) setDocsLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [tab, csrf]);

  // L2：真数据视图（纯函数构建）
  const docsView = buildDocumentsView(docsPayload, docsErr, docsLoading);
  const activeCategory =
    docsView.categories.find((c) => c.id === category)?.id ||
    docsView.categories[0]?.id ||
    "";
  const categoryDocs = docsOfCategory(docsPayload, activeCategory);
  const rows = categoryDocs
    .filter((d) => (statusFilter === "all" ? true : d.status === statusFilter))
    .filter((d) => (search.trim() ? d.title.includes(search.trim()) : true));
  const doc = rows.find((d) => d.doc_id === selectedDoc) || rows[0] || null;

  return (
    <div>
      <div className="page-head">
        <h2>资料与口径</h2>
        <p className="page-sub">指标、制度与索引资产按版本核验</p>
      </div>

      <div className="tabs">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            className={`tab${tab === t.id ? " tab-active" : ""}`}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "retrieval" ? <RetrievalConfigTab /> : null}

      {tab === "documents" ? (
        docsView.kind === "ready" ? (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "220px minmax(0, 1fr) 360px",
            gap: 16,
            alignItems: "start",
          }}
        >
          <div className="panel" style={{ marginBottom: 0 }}>
            <h3>制度分类</h3>
            <ul className="tree">
              {docsView.categories.map((c) => (
                <li
                  key={c.id}
                  className={activeCategory === c.id ? "tree-active" : ""}
                  onClick={() => {
                    setCategory(c.id);
                    setSelectedDoc("");
                  }}
                >
                  <span>{c.name}</span>
                  <span className="tree-count">{c.count}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="panel" style={{ marginBottom: 0 }}>
            <h3>版本表</h3>
            <div className="form-row">
              <select
                aria-label="状态筛选"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="all">全部状态</option>
                {docsView.statusOptions.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
              <input
                placeholder="搜索制度名称"
                aria-label="搜索制度名称"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <button
                type="button"
                className="btn-secondary"
                disabled
                title="新建制度在编辑后生成候选版本"
              >
                新建制度
              </button>
            </div>
            <table>
              <thead>
                <tr>
                  <th>文档</th>
                  <th>版本</th>
                  <th>状态</th>
                  <th>归口部门</th>
                  <th>有效期</th>
                  <th>类型</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((d) => (
                  <tr
                    key={d.doc_id}
                    onClick={() => setSelectedDoc(d.doc_id)}
                    style={{ cursor: "pointer" }}
                    className={doc?.doc_id === d.doc_id ? "fb-row-active" : ""}
                  >
                    <td>{d.title}</td>
                    <td>{d.version}</td>
                    <td>
                      <span className={`badge badge-${d.statusTone}`}>{d.status}</span>
                    </td>
                    <td>{d.owner_dept}</td>
                    <td>{d.effective_range}</td>
                    <td>{d.doc_type}</td>
                  </tr>
                ))}
                {rows.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="muted">
                      {EMPTY_CATEGORY_TEXT}
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
            <p className="hint" style={{ marginTop: 10 }}>
              点击行查看右侧详情；分类与文档来自知识包登记（知识包：
              {docsView.pack}，共 {docsView.docCount} 篇）。
            </p>
          </div>

          <div className="panel" style={{ marginBottom: 0 }}>
            {doc ? (
              <>
                <h3>
                  {doc.title} {doc.version}{" "}
                  <span className={`badge badge-${doc.statusTone}`}>{doc.status}</span>
                </h3>
                {/* L2：真实详情（服务端字段原样投影）；原文摘录待文档正文接口，不编造 */}
                <dl className="kv">
                  {docDetailRows(doc).map(([k, v]) => (
                    <React.Fragment key={k}>
                      <dt>{k}</dt>
                      <dd>{v}</dd>
                    </React.Fragment>
                  ))}
                </dl>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 14 }}>
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled
                    title="编辑后生成候选版本"
                  >
                    编辑候选
                  </button>
                  <button type="button" className="btn-ghost" disabled>
                    预览切块
                  </button>
                  <button type="button" className="btn-ghost" disabled>
                    相关回归
                  </button>
                </div>
              </>
            ) : (
              <p className="muted">选择左侧文档查看详情。</p>
            )}
            <p className="note" style={{ marginTop: 14 }}>
              修改后需重新核验，不直接覆盖生效版本。
            </p>
          </div>
        </div>
        ) : docsView.kind === "loading" ? (
          <p className="muted">加载制度文档清单…</p>
        ) : (
          <div className="panel">
            <p className="note" role="alert">
              {docsView.notice}
            </p>
          </div>
        )
      ) : null}

      {tab === "subjects" ? (
        subjectsView.kind === "forbidden" ? (
          <div className="panel">
            <p className="note" role="alert">
              {subjectsView.notice}
            </p>
          </div>
        ) : (
        <div className="cols-list-detail">
          <div>
            <ul className="pick-list">
              {subjectsView.subjects.map((s) => (
                <li key={s.subject}>
                  <button
                    type="button"
                    className={
                      "pick-item" +
                      (currentSubject?.subject === s.subject ? " pick-active" : "")
                    }
                    onClick={() => setActiveSubject(s.subject)}
                  >
                    <span className="pick-title">{s.name}</span>
                    <span
                      className={
                        "badge " +
                        (s.maturityTone === "hit" ? "badge-hit" : "badge-warn")
                      }
                    >
                      {s.maturityText}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            {subjectsView.kind === "loading" ? (
              <p className="muted">加载主题列表…</p>
            ) : null}
            {subjectsView.kind === "error" ? (
              <p className="note" role="alert">
                {subjectsView.notice}
              </p>
            ) : null}
            {subjectsView.kind === "empty" ? (
              <p className="muted">{subjectsView.notice}</p>
            ) : null}
          </div>
          <div style={{ minWidth: 0 }}>
            {currentSubject ? (
              <>
                <h3>
                  {currentSubject.name}
                  <span
                    className="badge badge-neutral"
                    style={{ marginLeft: 8, verticalAlign: "middle" }}
                  >
                    {currentSubject.grain}
                  </span>
                </h3>
                {currentSubject.limitations.length ? (
                  <p className="hint" style={{ margin: "2px 0 8px" }}>
                    限制：{currentSubject.limitations.join("；")}
                  </p>
                ) : null}
                <table>
                  <thead>
                    <tr>
                      <th>指标</th>
                      <th>单位</th>
                      <th>时间字段</th>
                      <th>聚合</th>
                      <th>口径</th>
                      <th>来源权威</th>
                    </tr>
                  </thead>
                  <tbody>
                    {currentSubject.metrics.map((m) => (
                      <tr key={m.id}>
                        <td>{m.label}</td>
                        <td>{m.unit}</td>
                        <td>{m.timeField}</td>
                        <td>{m.agg}</td>
                        <td>{m.derivedText}</td>
                        <td>
                          {m.warnBadge ? (
                            <span className="badge badge-warn">{m.warnBadge}</span>
                          ) : (
                            <span className="badge badge-hit">权威</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <h4 style={{ marginTop: 14 }}>样例数据（5 行，脱敏）</h4>
                <p className="hint" style={{ margin: "2px 0" }}>
                  {SAMPLE_UNIT_NOTE}
                </p>
                {sampleLoading ? (
                  <p className="muted">加载样例行…</p>
                ) : sampleErr ? (
                  <p className="note" role="alert">
                    {sampleErr}
                  </p>
                ) : sampleView.kind === "ready" ? (
                  <table>
                    <thead>
                      <tr>
                        {sampleView.columns.map((c) => (
                          <th key={c}>{sampleColumnHeader(c)}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {sampleView.cells.map((row, i) => (
                        <tr key={i}>
                          {row.map((cell, j) => (
                            <td key={j}>{cell}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <p className="muted">无样例行。</p>
                )}
              </>
            ) : (
              <p className="muted">选择左侧主题查看指标与样例。</p>
            )}
          </div>
        </div>
        )
      ) : null}

      {tab === "metrics" ? (
        <div style={{ display: "grid", gap: 16 }}>
          <div className="panel">
            <h3>语义模型资产</h3>
            {modelView.kind === "loading" ? (
              <div className="state-loading">
                <span className="dot" />
                正在加载语义模型…
              </div>
            ) : null}
            {modelView.kind === "error" ? (
              <p className="note" role="alert">
                加载失败：{modelErr}
              </p>
            ) : null}
            {modelView.kind === "empty" ? (
              <div className="state-empty">暂无已登记的语义模型。</div>
            ) : null}
            {modelView.kind === "ready" ? (
              <table>
                <thead>
                  <tr>
                    <th>业务模型</th>
                    <th>版本</th>
                    <th>状态</th>
                    <th>数据水位</th>
                  </tr>
                </thead>
                <tbody>
                  {modelView.rows.map((m) => (
                    <tr key={m.model_id}>
                      <td>{m.business_name}</td>
                      <td>
                        <code>{m.version}</code>
                      </td>
                      <td>
                        <span
                          className={`badge badge-${
                            m.status === "published"
                              ? "hit"
                              : m.status === "failed"
                                ? "danger"
                                : "warn"
                          }`}
                        >
                          {m.status_text}
                        </span>
                      </td>
                      <td>{m.watermark}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
            <p className="hint">数据来自语义模型注册与发布链（真实状态）。</p>
          </div>

          {detailErr ? (
            <p className="note" role="alert">
              详情加载失败：{detailErr}
            </p>
          ) : null}
          {detail ? (
            (() => {
              // 详情四组：指标 id 只在「指标维度」表里出现一次（业务模型视图
              // 不重复散布 id，避免同一标识多处渲染）；其余组显示业务名。
              const md = ((detail.groups || {})["指标维度"] || {}) as {
                metric_rows?: {
                  metric_id: string;
                  name: string;
                  unit: string;
                  caliber_version: string;
                }[];
                dimensions?: string[];
              };
              const metricRows = md.metric_rows || [];
              const nameOf = (mid: string): string =>
                metricRows.find((r) => r.metric_id === mid)?.name || mid;
              const skip = new Set([
                "metrics",
                "dimensions",
                "metric_rows",
                "caliber_versions",
                "affected_metrics",
              ]);
              const caliberVersions = ((
                (detail.groups || {})["质量来源"] || {}
              ).caliber_versions || {}) as Record<string, string>;
              const affected = ((
                (detail.groups || {})["验证发布"] || {}
              ).affected_metrics || []) as string[];
              return (
                <div className="panel">
                  <h3>模型详情</h3>
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "1fr 1fr",
                      gap: 12,
                    }}
                  >
                    {buildModelGroups(detail)
                      .filter((g) => g.title !== "指标维度")
                      .map((g) => (
                        <div key={g.title}>
                          <h5 style={{ marginTop: 0 }}>{g.title}</h5>
                          <dl className="kv">
                            {g.fields
                              .filter(([k]) => !skip.has(k))
                              .map(([k, v]) => (
                                <React.Fragment key={k}>
                                  <dt>{k}</dt>
                                  <dd>{v}</dd>
                                </React.Fragment>
                              ))}
                            {g.title === "质量来源" ? (
                              <>
                                <dt>caliber_versions</dt>
                                <dd>
                                  {Object.entries(caliberVersions)
                                    .map(([mid, v]) => `${nameOf(mid)} ${v}`)
                                    .join("；") || "unknown"}
                                </dd>
                              </>
                            ) : null}
                            {g.title === "验证发布" ? (
                              <>
                                <dt>affected_metrics</dt>
                                <dd>{affected.map(nameOf).join("、") || "unknown"}</dd>
                              </>
                            ) : null}
                          </dl>
                        </div>
                      ))}
                    <div>
                      <h5 style={{ marginTop: 0 }}>指标维度</h5>
                      <table>
                        <thead>
                          <tr>
                            <th>指标</th>
                            <th>名称</th>
                            <th>单位</th>
                            <th>口径版本</th>
                          </tr>
                        </thead>
                        <tbody>
                          {metricRows.map((r) => (
                            <tr key={r.metric_id}>
                              <td>
                                <code>{r.metric_id}</code>
                              </td>
                              <td>{r.name}</td>
                              <td>{r.unit}</td>
                              <td>{r.caliber_version}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      <p className="hint" style={{ margin: "6px 0 0" }}>
                        维度：{(md.dimensions || []).join("、") || "unknown"}
                      </p>
                    </div>
                  </div>
                  <h5 style={{ marginTop: 12 }}>授权只读预览（≤20 行）</h5>
                  {!detail.preview.available ? (
                    <p className="muted">预览不可用：{detail.preview.reason || "无权限"}</p>
                  ) : previewOpen ? (
                    <>
                      <table>
                        <thead>
                          <tr>
                            {(detail.preview.rows?.[0]
                              ? Object.keys(detail.preview.rows[0])
                              : []
                            ).map((c) => (
                              <th key={c}>{c}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {(detail.preview.rows || []).map((row, i) => (
                            <tr key={i}>
                              {Object.keys(detail.preview.rows?.[0] || {}).map((c) => (
                                <td key={c}>
                                  {String((row as Record<string, unknown>)[c])}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      <p className="hint">
                        源：{detail.preview.source_view}（上限 {detail.preview.row_limit} 行
                        {detail.preview.truncated ? "，已截断" : ""}；按数据范围过滤）
                      </p>
                    </>
                  ) : (
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => setPreviewOpen(true)}
                    >
                      加载授权预览
                    </button>
                  )}
                </div>
              );
            })()
          ) : null}
        </div>
      ) : null}

      {tab === "indexing" ? <IndexingTab /> : null}
    </div>
  );
}
