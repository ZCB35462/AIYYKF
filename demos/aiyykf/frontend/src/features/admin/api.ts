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
