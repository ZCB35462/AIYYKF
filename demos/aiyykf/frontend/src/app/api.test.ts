import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, api, setUnauthorizedHandler } from "./api";

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn().mockResolvedValue(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    })
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
  setUnauthorizedHandler(null);
});

describe("api<T>（计划 T14：ErrorBody 转中文、401 清理会话）", () => {
  it("成功时返回解析后的 JSON", async () => {
    mockFetch(200, { ok: true, value: 3 });
    await expect(api<{ ok: boolean }>("/api/x")).resolves.toEqual({
      ok: true,
      value: 3,
    });
  });

  it("401 映射为中文并触发会话清理回调", async () => {
    mockFetch(401, { error: { code: "UNAUTHORIZED", message: "未登录" } });
    const cleared = vi.fn();
    setUnauthorizedHandler(cleared);
    const err = await api("/api/x").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(401);
    expect((err as ApiError).message).toContain("登录已失效");
    expect(cleared).toHaveBeenCalledTimes(1);
  });

  it("403 映射为 无权访问", async () => {
    mockFetch(403, { error: { code: "FORBIDDEN", message: "无权访问" } });
    const err = await api("/api/x").catch((e) => e);
    expect((err as ApiError).message).toBe("无权访问");
  });

  it("其他错误带出后端 message 与 code", async () => {
    mockFetch(409, {
      error: { code: "REVISION_CONFLICT", message: "已被他人更新" },
    });
    const err = await api("/api/x").catch((e) => e);
    expect((err as ApiError).code).toBe("REVISION_CONFLICT");
    expect((err as ApiError).message).toBe("已被他人更新");
  });

  it("网络失败给出中文提示", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network")));
    const err = await api("/api/x").catch((e) => e);
    expect((err as ApiError).message).toContain("网络");
  });
});
