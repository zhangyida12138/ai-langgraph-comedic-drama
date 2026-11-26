import { useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../auth/AuthProvider";

export function HomePage() {
  const { user, status, logout } = useAuth();
  const [pending, setPending] = useState(false);

  async function handleLogout() {
    setPending(true);
    try {
      await logout();
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="page">
      <header className="page__header">
        <span className="page__brand">漫剧生成平台</span>
        {status === "authenticated" && user ? (
          <div className="page__account">
            <span className="page__email" title={user.email}>
              {user.email}
            </span>
            <button className="button button--ghost" onClick={handleLogout} disabled={pending}>
              {pending ? "退出中…" : "退出登录"}
            </button>
          </div>
        ) : null}
      </header>

      <section className="page__body">
        {status === "loading" ? (
          <p className="page__muted">正在恢复登录状态…</p>
        ) : status === "authenticated" && user ? (
          <>
            <h1 className="page__title">欢迎回来</h1>
            <p className="page__muted">
              账号 {user.email} 已登录
              {user.email_verified ? "（邮箱已验证）" : "（邮箱待验证）"}。
            </p>
            <p className="page__muted">剧本、分镜与角色工作台将在后续迭代接入，这里先打通认证闭环。</p>
          </>
        ) : (
          <>
            <h1 className="page__title">开始你的漫剧创作</h1>
            <p className="page__muted">登录后即可保存剧本、角色与分镜进度。</p>
            <div className="page__actions">
              <Link className="button" to="/login">
                登录
              </Link>
              <Link className="button button--ghost" to="/register">
                注册新账号
              </Link>
            </div>
          </>
        )}
      </section>
    </main>
  );
}
