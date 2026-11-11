// Shared admin API helpers: CSRF login + typed fetch with 403 → 无权访问.

const API = "";

export type MeView = {
  csrf_token: string;
  user_id: string;
  capabilities: string[];
};

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function login(username: string, password: string): Promise<MeView> {
  const r = await fetch(`${API}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ username, password }),
  });
  if (!r.ok) throw new Error("登录失败");
  return (await r.json()) as MeView;
}

export async function apiGet<T>(path: string, csrf: string): Promise<T> {
  const r = await fetch(`${API}${path}`, {
    method: "GET",
    headers: { "X-CSRF-Token": csrf },
    credentials: "include",
  });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const msg = r.status === 403 ? "无权访问" : body?.error?.message || `请求失败 (${r.status})`;
    throw new ApiError(r.status, body?.error?.code || "ERROR", msg);
  }
  return body as T;
}

export async function apiPost<T>(path: string, csrf: string, payload: unknown): Promise<T> {
  return apiSend<T>("POST", path, csrf, payload);
}

export async function apiPut<T>(path: string, csrf: string, payload: unknown): Promise<T> {
  return apiSend<T>("PUT", path, csrf, payload);
}

async function apiSend<T>(method: string, path: string, csrf: string, payload: unknown): Promise<T> {
  const r = await fetch(`${API}${path}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const msg = r.status === 403 ? "无权访问" : body?.error?.message || `请求失败 (${r.status})`;
    throw new ApiError(r.status, body?.error?.code || "ERROR", msg);
  }
  return body as T;
}

export async function apiPatch<T>(path: string, csrf: string, payload: unknown): Promise<T> {
  return apiSend<T>("PATCH", path, csrf, payload);
}

// --- M1 V01/V02：语义模型资产与发布闭环 ---

export type ModelValidation = { state: string; blocking_reasons: string[] };

export type SemanticModelEntry = {
  model_id: string;
  business_name: string;
  version: string;
  status: "published" | "candidate" | "failed";
  owner: string;
  metrics: string[];
  dimensions: string[];
  dm_source_summary: string;
  dm_views?: string[];
  watermark: string;
  candidate_hash: string;
  active_hash: string;
  affected_metrics: string[];
  consumers: string[];
  validation: ModelValidation;
};

export type ModelPreview = {
  available: boolean;
  reason?: string;
  source_view?: string;
  rows?: Record<string, unknown>[];
  truncated?: boolean;
  row_limit?: number;
};

export type ModelDetailView = {
  model_id: string;
  groups: Record<string, Record<string, unknown>>;
  preview: ModelPreview;
};

export type CandidateSaveResult = {
  candidate_hash: string;
  revision: number;
  effective: boolean;
  note?: string;
};

export type ValidateVerdict = {
  ok: boolean;
  candidate_hash: string;
  blocking_reasons: string[];
  affected_metrics: string[];
  consumers: string[];
  validation: ModelValidation;
};

export async function fetchSemanticModels(
  csrf: string
): Promise<{ models: SemanticModelEntry[] }> {
  return apiGet<{ models: SemanticModelEntry[] }>(
    "/api/admin/config/semantic-models",
    csrf
  );
}

export async function fetchSemanticModel(
  modelId: string,
  csrf: string
): Promise<ModelDetailView> {
  return apiGet<ModelDetailView>(
    `/api/admin/config/semantic-models/${encodeURIComponent(modelId)}`,
    csrf
  );
}

export async function saveModelCandidate(
  modelId: string,
  csrf: string,
  payload: { expected_revision: number; changes: Record<string, unknown> }
): Promise<CandidateSaveResult> {
  return apiPatch<CandidateSaveResult>(
    `/api/admin/config/semantic-models/${encodeURIComponent(modelId)}/candidate`,
    csrf,
    payload
  );
}

export async function validateModelCandidate(
  modelId: string,
  csrf: string,
  candidateHash: string
): Promise<ValidateVerdict> {
  return apiPost<ValidateVerdict>(
    `/api/admin/config/semantic-models/${encodeURIComponent(modelId)}/validate`,
    csrf,
    { candidate_hash: candidateHash }
  );
}

export async function rollbackSemanticModel(
  csrf: string,
  expectedBaseRevision: number
): Promise<{ ok: boolean; release: ReleaseViewLike | null; recheck: { ok: boolean; blocking_reasons: string[] } }> {
  return apiPost(`/api/admin/config/semantic-model/rollback`, csrf, {
    expected_base_revision: expectedBaseRevision,
  });
}

type ReleaseViewLike = { release_id: string; candidate_hash: string; revision: number };

export async function fetchHealthLive(): Promise<{ status: string }> {
  const r = await fetch(`${API}/health/live`, { credentials: "include" });
  return (await r.json()) as { status: string };
}

export async function fetchHealthReady(): Promise<{
  status: string;
  missing: string[];
  dependencies: Record<string, boolean>;
}> {
  const r = await fetch(`${API}/health/ready`, { credentials: "include" });
  return (await r.json()) as {
    status: string;
    missing: string[];
    dependencies: Record<string, boolean>;
  };
}
// --- P6-B：模型用途与企业主题（后台前端契约） ----------------------------

// 模型用途（chat/embedding/rerank/judge）配置视图。
// api_key_set 是唯一密钥状态信号 —— 密钥明文/掩码一律不进前端视图。
export type PurposeConfigView = {
  configured: boolean;
  status: string;
  model: string;
  base_url: string;
  api_key_set: boolean;
  fingerprint: string;
};

export type SettingsWithPurposes = {
  purposes?: Record<string, PurposeConfigView>;
  [key: string]: unknown;
};

export type PurposeSaveResult = {
  warnings?: string[];
  [key: string]: unknown;
};

export type EnterpriseMetricView = {
  id: string;
  label: string;
  unit: string;
  time_field: string;
  agg: string;
  derived: boolean;
  source_table: string;
  authoritative: boolean;
};

export type EnterpriseSubjectView = {
  subject: string;
  name: string;
  grain: string;
  publishable: boolean;
  limitations: string[];
  metrics: EnterpriseMetricView[];
  dimensions: unknown[];
};

export async function fetchEnterpriseSubjects(
  csrf: string
): Promise<{ subjects: EnterpriseSubjectView[] }> {
  return apiGet("/api/admin/enterprise/subjects", csrf);
}

export async function fetchEnterpriseSubjectSample(
  subject: string,
  csrf: string,
  limit = 5
): Promise<{ rows: Record<string, unknown>[] }> {
  return apiGet(
    "/api/admin/enterprise/subjects/" + encodeURIComponent(subject) + "/sample?limit=" + String(limit),
    csrf
  );
}
// --- P7-B：检索/切片/上下文配置（/api/admin/settings/knowledge） --------

export type KnowledgeRetrievalSettings = {
  active_profile: string;
  fingerprint: string;
  candidate_k?: number;
  packed_k?: number;
  rerank?: boolean;
  candidate?: Record<string, unknown> | null;
  [key: string]: unknown;
};

export type ChunkingSettings = {
  active?: Record<string, unknown> | null;
  candidate?: Record<string, unknown> | null;
  strategies_available?: string[];
  metrics?: Record<string, unknown> | null;
};

export type ContextSettings = {
  active?: Record<string, unknown> | null;
  candidate?: Record<string, unknown> | null;
  layers?: unknown[];
  token_budget?: number;
  dedupe?: boolean;
  per_doc_cap?: number;
};

export type KnowledgeSettings = {
  chunking?: ChunkingSettings;
  context?: ContextSettings;
  retrieval?: KnowledgeRetrievalSettings;
};

export type ConfigSaveResult = {
  warnings?: string[];
  [key: string]: unknown;
};

// --- L2：制度文档真实资产清单（GET /api/admin/knowledge/documents） -----

export type KnowledgeDocument = {
  doc_id: string;
  title: string;
  version: string;
  status: string;
  owner_dept: string;
  effective_range: string;
  doc_type: string;
  read_scopes: string[];
};

export type KnowledgeDocumentsPayload = {
  pack?: string;
  doc_count?: number;
  categories?: Array<{
    category: string;
    count: number;
    docs: KnowledgeDocument[];
  }>;
};

export async function fetchKnowledgeDocuments(
  csrf: string
): Promise<KnowledgeDocumentsPayload> {
  return apiGet("/api/admin/knowledge/documents", csrf);
}

// --- L4：索引状态与重建（GET index-status / POST reindex） ---------------

export type IndexStatusPayload = {
  fingerprint?: string | null;
  stored_fingerprint?: string | null;
  consistent?: boolean;
  chunks?: number | null;
  points?: number | null;
  last_error?: string | null;
  last_built_at?: string | null;
};

export type ReindexResult = {
  chunks?: number | null;
  points?: number | null;
  fingerprint?: string | null;
  duration_ms?: number | null;
};

export async function fetchIndexStatus(
  csrf: string
): Promise<IndexStatusPayload> {
  return apiGet("/api/admin/knowledge/index-status", csrf);
}

export async function rebuildIndex(csrf: string): Promise<ReindexResult> {
  return apiPost("/api/admin/knowledge/reindex", csrf, {});
}

export async function fetchKnowledgeSettings(csrf: string): Promise<KnowledgeSettings> {
  return apiGet("/api/admin/settings/knowledge", csrf);
}

export async function saveChunkingCandidate(
  csrf: string,
  payload: Record<string, unknown>
): Promise<ConfigSaveResult> {
  return apiPut("/api/admin/settings/knowledge/chunking", csrf, payload);
}

export async function publishChunking(csrf: string): Promise<ConfigSaveResult> {
  return apiPost("/api/admin/settings/knowledge/chunking/publish", csrf, {});
}

export async function rollbackChunking(csrf: string): Promise<ConfigSaveResult> {
  return apiPost("/api/admin/settings/knowledge/chunking/rollback", csrf, {});
}

export async function saveContextCandidate(
  csrf: string,
  payload: Record<string, unknown>
): Promise<ConfigSaveResult> {
  return apiPut("/api/admin/settings/knowledge/context", csrf, payload);
}

export async function publishContext(csrf: string): Promise<ConfigSaveResult> {
  return apiPost("/api/admin/settings/knowledge/context/publish", csrf, {});
}

export async function rollbackContext(csrf: string): Promise<ConfigSaveResult> {
  return apiPost("/api/admin/settings/knowledge/context/rollback", csrf, {});
}

// 保存候选 = 切换 profile/参数（进入候选态，需发布才生效）
export async function switchRetrievalProfile(
  csrf: string,
  payload: Record<string, unknown>
): Promise<ConfigSaveResult> {
  return apiPost("/api/admin/settings/retrieval/switch", csrf, payload);
}

export async function publishRetrieval(csrf: string): Promise<ConfigSaveResult> {
  return apiPost("/api/admin/settings/retrieval/publish", csrf, {});
}

export async function rollbackRetrieval(csrf: string): Promise<ConfigSaveResult> {
  return apiPost("/api/admin/settings/retrieval/rollback", csrf, {});
}


