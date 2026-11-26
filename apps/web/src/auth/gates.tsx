import type { ReactNode } from "react";
import { Navigate } from "react-router-dom";

import { useAuth } from "./AuthProvider";

export function Splash({ label = "加载中…" }: { label?: string }) {
  return (
    <main className="auth">
      <p className="splash" role="status">
        {label}
      </p>
    </main>
  );
}

/** 已登录用户不该再看到登录/注册页，直接送回首页。 */
export function GuestOnly({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  if (status === "loading") {
    return <Splash />;
  }
  if (status === "authenticated") {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
}
