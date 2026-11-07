// 计划 T14 共享 api<T>：统一 ErrorBody→中文、401 清理会话（回调由 session 注入）。
// 认证失效跳登录由 AuthProvider 的清理回调完成，这里不缓存口令。

export class ApiError extends Error {
  status: number;
  code: string;
  traceId?: string;

  constructor(status: number, code: string, message: string, traceId?: string) {
    super(message);
    this.status = status;
    this.code = code;
    this.traceId = traceId;
  }
}

let unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(fn: (() => void) | null): void {
  unauthorizedHandler = fn;
}

interface ErrorBody {
  error?: { code?: string; message?: string; trace_id?: string };
}

function zhMessage(status: number, body: ErrorBody): string {
  if (status === 401) return "登录已失效，请重新登录";
  if (status === 403) return body.error?.message || "无权访问";
  return body.error?.message || `请求失败 (${status})`;
}

export async function api<T>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    csrf?: string;
    credentials?: RequestCredentials;
  } = {}
): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, {
      method: options.method || "GET",
      headers: {
        ...(options.body !== undefined
          ? { "Content-Type": "application/json" }
          : {}),
        ...(options.csrf ? { "X-CSRF-Token": options.csrf } : {}),
      },
      credentials: options.credentials ?? "include",
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "网络异常：无法连接服务，请稍后重试");
  }

  if (!r.ok) {
    const body = (await r.json().catch(() => ({}))) as ErrorBody;
    if (r.status === 401 && unauthorizedHandler) {
      unauthorizedHandler();
    }
    throw new ApiError(
      r.status,
      body.error?.code || "ERROR",
      zhMessage(r.status, body),
      body.error?.trace_id
    );
  }
  return (await r.json()) as T;
}
