import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";

import { authApi } from "../api/auth";
import { Alert } from "../components/Alert";
import { AuthLayout } from "../components/AuthLayout";
import { Field } from "../components/Field";
import { SubmitButton } from "../components/SubmitButton";
import { describeAuthError } from "../lib/errors";
import { PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, passwordViolations } from "../lib/password";

interface Errors {
  email?: string;
  password?: string;
  confirm?: string;
}

export function RegisterPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [submitted, setSubmitted] = useState<string | null>(null);

  const violations = password === "" ? [] : passwordViolations(password, email);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);

    const nextErrors: Errors = {};
    const trimmedEmail = email.trim();
    if (trimmedEmail === "") {
      nextErrors.email = "请输入邮箱";
    } else if (!trimmedEmail.includes("@")) {
      nextErrors.email = "邮箱格式不正确";
    }
    if (password === "") {
      nextErrors.password = "请输入密码";
    } else if (passwordViolations(password, trimmedEmail).length > 0) {
      nextErrors.password = "密码不符合要求，请按下方提示调整";
    }
    if (confirm === "") {
      nextErrors.confirm = "请再次输入密码";
    } else if (confirm !== password) {
      nextErrors.confirm = "两次输入的密码不一致";
    }

    setErrors(nextErrors);
    if (nextErrors.email || nextErrors.password || nextErrors.confirm) {
      return;
    }

    setPending(true);
    try {
      const result = await authApi.register(trimmedEmail, password);
      setSubmitted(result.message);
    } catch (error) {
      setFormError(describeAuthError(error, "注册失败，请稍后重试"));
    } finally {
      setPending(false);
    }
  }

  if (submitted !== null) {
    return (
      <AuthLayout
        title="请查收邮件"
        subtitle="账号已创建"
        footer={
          <>
            已确认邮箱？<Link to="/login">去登录</Link>
          </>
        }
      >
        <Alert variant="success">{submitted}</Alert>
        <p className="form__aside">
          没收到邮件？请检查垃圾邮件目录，或在 10 分钟后重试。
        </p>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="注册"
      subtitle="创建账号，开始写你的第一部漫剧"
      footer={
        <>
          已有账号？<Link to="/login">直接登录</Link>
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
          autoComplete="new-password"
          error={errors.password}
          hint={`至少 ${PASSWORD_MIN_LENGTH} 位，最多 ${PASSWORD_MAX_LENGTH} 位`}
          required
        />

        {violations.length > 0 ? (
          <ul className="hint-list" aria-live="polite">
            {violations.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        ) : null}

        <Field
          label="确认密码"
          type="password"
          name="confirm"
          value={confirm}
          onChange={(event) => setConfirm(event.target.value)}
          autoComplete="new-password"
          error={errors.confirm}
          required
        />

        <SubmitButton pending={pending} pendingLabel="创建中…">
          创建账号
        </SubmitButton>
      </form>
    </AuthLayout>
  );
}
