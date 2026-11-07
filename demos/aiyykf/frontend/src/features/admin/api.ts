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
