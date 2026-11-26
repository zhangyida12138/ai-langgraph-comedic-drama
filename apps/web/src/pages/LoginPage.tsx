import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthProvider";
import { Alert } from "../components/Alert";
import { AuthLayout } from "../components/AuthLayout";
import { Field } from "../components/Field";
import { SubmitButton } from "../components/SubmitButton";
import { describeAuthError } from "../lib/errors";

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const redirectTo = (location.state as { from?: string } | null)?.from ?? "/";

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);

    const nextErrors: { email?: string; password?: string } = {};
    if (email.trim() === "") {
      nextErrors.email = "请输入邮箱";
    }
    if (password === "") {
      nextErrors.password = "请输入密码";
    }
    setErrors(nextErrors);
    if (nextErrors.email || nextErrors.password) {
      return;
    }

    setPending(true);
    try {
      await login(email.trim(), password);
      navigate(redirectTo, { replace: true });
    } catch (error) {
      setFormError(describeAuthError(error, "登录失败，请稍后重试"));
      setPassword("");
    } finally {
      setPending(false);
    }
  }

  return (
    <AuthLayout
      title="登录"
      subtitle="继续你的漫剧创作"
      footer={
        <>
          还没有账号？<Link to="/register">立即注册</Link>
        </>
      }
    >
      <form className="form" onSubmit={handleSubmit} noValidate>
        {formError ? <Alert variant="error">{formError}</Alert> : null}

        <Field
          label="邮箱"
          type="email"
          name="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          autoComplete="username"
          inputMode="email"
          placeholder="you@example.com"
          error={errors.email}
          required
        />

        <Field
          label="密码"
          type="password"
          name="password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          autoComplete="current-password"
          error={errors.password}
          required
        />

        <SubmitButton pending={pending} pendingLabel="登录中…">
          登录
        </SubmitButton>

        <p className="form__aside">
          <Link to="/forgot-password">忘记密码？</Link>
        </p>
      </form>
    </AuthLayout>
  );
}
