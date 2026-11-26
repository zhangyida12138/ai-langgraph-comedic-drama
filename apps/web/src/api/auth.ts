import { apiRequest } from "./http";
import type { MessageResponse, TokenResponse, User } from "./types";

export const authApi = {
  register(email: string, password: string): Promise<MessageResponse> {
    return apiRequest<MessageResponse>("/auth/register", {
      method: "POST",
      body: { email, password },
    });
  },

  login(email: string, password: string): Promise<TokenResponse> {
    return apiRequest<TokenResponse>("/auth/login", {
      method: "POST",
      body: { email, password },
    });
  },

  refresh(): Promise<TokenResponse> {
    return apiRequest<TokenResponse>("/auth/refresh", { method: "POST" });
  },

  logout(): Promise<void> {
    return apiRequest<void>("/auth/logout", { method: "POST" });
  },

  forgotPassword(email: string): Promise<MessageResponse> {
    return apiRequest<MessageResponse>("/auth/forgot-password", {
      method: "POST",
      body: { email },
    });
  },

  resetPassword(token: string, newPassword: string): Promise<void> {
    return apiRequest<void>("/auth/reset-password", {
      method: "POST",
      body: { token, new_password: newPassword },
    });
  },

  me(accessToken: string): Promise<User> {
    return apiRequest<User>("/auth/me", { accessToken });
  },
};

/**
 * 并发去重的 refresh。
 *
 * 后端 refresh 是一次性轮换：同一 cookie 并发两次，第二次必然 401。
 * React StrictMode 下挂载副作用会执行两遍，若不去重就会出现
 * 「一次成功一次失败」，失败那次的 401 会把已登录状态覆盖成未登录。
 */
let inFlightRefresh: Promise<TokenResponse> | null = null;

export function refreshOnce(): Promise<TokenResponse> {
  inFlightRefresh ??= authApi.refresh().finally(() => {
    inFlightRefresh = null;
  });
  return inFlightRefresh;
}
