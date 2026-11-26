import type { ApiErrorPayload } from "./types";

/** 后端返回的业务错误：`code` 稳定可分支，`message` 只用于兜底展示。 */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: string[];
  readonly retryAfter?: number;

  constructor(status: number, payload: ApiErrorPayload, retryAfter?: number) {
    super(payload.message);
    this.name = "ApiError";
    this.status = status;
    this.code = payload.code;
    this.details = payload.details;
    this.retryAfter = retryAfter;
  }
}

export interface RequestOptions {
  method?: "GET" | "POST";
  body?: unknown;
  accessToken?: string;
  signal?: AbortSignal;
}

const API_BASE = "/api/v1";

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (options.accessToken) {
    headers.Authorization = `Bearer ${options.accessToken}`;
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method: options.method ?? "GET",
      // refresh token 在 HttpOnly cookie 里：必须带凭据才会被浏览器发出
      credentials: "include",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError(0, {
      code: "network_error",
      message: "无法连接服务器，请检查网络后重试",
      details: [],
    });
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  const payload: unknown = text ? safeJsonParse(text) : null;

  if (!response.ok) {
    const retryAfterHeader = response.headers.get("retry-after");
    const retryAfter =
      retryAfterHeader && /^\d+$/.test(retryAfterHeader) ? Number(retryAfterHeader) : undefined;
    throw new ApiError(response.status, normalizeErrorPayload(payload, response.status), retryAfter);
  }

  return payload as T;
}

function safeJsonParse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

/**
 * 把任意响应体收敛成统一错误结构。
 * FastAPI 自带的 `HTTPException` 返回 `{detail: "..."}`（如 403 来源校验），也要兜住，
 * 否则前端会因为拿不到 `code` 而退化成「未知错误」。
 */
export function normalizeErrorPayload(payload: unknown, status: number): ApiErrorPayload {
  if (isApiErrorPayload(payload)) {
    return payload;
  }
  if (status === 403) {
    return {
      code: "forbidden_origin",
      message: "请求来源校验失败，请刷新页面后重试",
      details: [],
    };
  }
  if (status === 429) {
    return { code: "too_many_attempts", message: "操作过于频繁，请稍后再试", details: [] };
  }
  if (status === 401) {
    return { code: "unauthenticated", message: "登录状态已失效，请重新登录", details: [] };
  }
  return { code: "unknown_error", message: "服务暂时不可用，请稍后重试", details: [] };
}

function isApiErrorPayload(value: unknown): value is ApiErrorPayload {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const candidate = value as { code?: unknown; message?: unknown; details?: unknown };
  return (
    typeof candidate.code === "string" &&
    typeof candidate.message === "string" &&
    Array.isArray(candidate.details)
  );
}
