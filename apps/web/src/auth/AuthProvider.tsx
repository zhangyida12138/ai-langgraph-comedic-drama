import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

import { authApi, refreshOnce } from "../api/auth";
import type { TokenResponse, User } from "../api/types";

export type AuthStatus = "loading" | "authenticated" | "anonymous";

interface AuthContextValue {
  user: User | null;
  status: AuthStatus;
  login(email: string, password: string): Promise<void>;
  logout(): Promise<void>;
  getAccessToken(): string | null;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/**
 * 认证状态。
 *
 * 安全取舍：access token 只放在内存（ref），不写 localStorage / sessionStorage。
 * 页面刷新后靠 HttpOnly + SameSite=Lax 的 refresh cookie 换新 access token，
 * 这样即使页面存在 XSS，攻击者也拿不到可长期复用的凭据。
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [status, setStatus] = useState<AuthStatus>("loading");
  const accessToken = useRef<string | null>(null);

  const applySession = useCallback((session: TokenResponse) => {
    accessToken.current = session.access_token;
    setUser(session.user);
    setStatus("authenticated");
  }, []);

  const clearSession = useCallback(() => {
    accessToken.current = null;
    setUser(null);
    setStatus("anonymous");
  }, []);

  useEffect(() => {
    let cancelled = false;

    void (async () => {
      try {
        const session = await refreshOnce();
        if (!cancelled) {
          applySession(session);
        }
      } catch {
        // 没有有效 cookie 是常态（首次访问），不弹错
        if (!cancelled) {
          clearSession();
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [applySession, clearSession]);

  const login = useCallback(
    async (email: string, password: string) => {
      applySession(await authApi.login(email, password));
    },
    [applySession],
  );

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } catch {
      // 服务端已失效也没关系：本地状态必须清干净
    } finally {
      clearSession();
    }
  }, [clearSession]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      status,
      login,
      logout,
      getAccessToken: () => accessToken.current,
    }),
    [user, status, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (context === null) {
    throw new Error("useAuth 必须在 <AuthProvider> 内使用");
  }
  return context;
}
