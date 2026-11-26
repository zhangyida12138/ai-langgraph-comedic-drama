import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";

import { authApi } from "../api/auth";
import { Alert } from "../components/Alert";
import { AuthLayout } from "../components/AuthLayout";
import { Field } from "../components/Field";
import { SubmitButton } from "../components/SubmitButton";
import { describeAuthError } from "../lib/errors";

/** 无论邮箱是否存在都返回同一句：避免通过提示差异枚举账号。 */
const NEUTRAL_MESSAGE = "如果该邮箱已注册，我们会发送重置链接，请查收邮件（30 分钟内有效）。";

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [emailError, setEmailError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);
  const [pending, setPending] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);

    const trimmed = email.trim();
    if (trimmed === "") {
      setEmailError("请输入邮箱");
      return;
    }
    setEmailError(null);
    setPending(true);
    try {
      await authApi.forgotPassword(trimmed);
      setSubmitted(true);
    } catch (error) {
      // 只有限流 / 网络这类「与账号是否存在无关」的错误才需要区别提示
      const description = describeAuthError(error, "提交失败，请稍后重试");
      const isRateLimited = description.includes("频繁");
      if (isRateLimited) {
        setFormError(description);
      } else {
        setSubmitted(true);
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <AuthLayout
      title="忘记密码"
      subtitle="输入注册邮箱，我们会发送重置链接"
      footer={
        <>
          想起来了？<Link to="/login">返回登录</Link>
        </>
      }
    >
      {submitted ? (
        <div className="form">
          <Alert variant="success">{NEUTRAL_MESSAGE}</Alert>
          <p className="form__aside">
            没收到？请检查垃圾邮件，或 <Link to="/forgot-password">换个邮箱再试</Link>
          </p>
        </div>
      ) : (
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
            error={emailError}
            required
          />

          <SubmitButton pending={pending} pendingLabel="发送中…">
            发送重置链接
          </SubmitButton>
        </form>
      )}
    </AuthLayout>
  );
}
