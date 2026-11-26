import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { authApi } from "../api/auth";
import { Alert } from "../components/Alert";
import { AuthLayout } from "../components/AuthLayout";
import { Field } from "../components/Field";
import { SubmitButton } from "../components/SubmitButton";
import { describeAuthError } from "../lib/errors";
import { passwordViolations } from "../lib/password";

export function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token") ?? "";

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<{ password?: string; confirm?: string }>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [pending, setPending] = useState(false);

  const violations = password === "" ? [] : passwordViolations(password);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);

    const nextErrors: { password?: string; confirm?: string } = {};
    if (password === "") {
      nextErrors.password = "请输入新密码";
    } else if (violations.length > 0) {
      nextErrors.password = violations.join("；");
    }
    if (confirm !== password) {
      nextErrors.confirm = "两次输入的密码不一致";
    }
    setErrors(nextErrors);
    if (nextErrors.password || nextErrors.confirm) {
      return;
    }

    setPending(true);
    try {
      await authApi.resetPassword(token, password);
      setDone(true);
      setPassword("");
      setConfirm("");
    } catch (error) {
      setFormError(describeAuthError(error, "重置失败，请稍后重试"));
    } finally {
      setPending(false);
    }
  }

  // 边界态：链接被截断 / 手动访问
  if (token === "") {
    return (
      <AuthLayout title="重置密码" subtitle="链接不完整">
        <div className="form">
          <Alert variant="error">重置链接缺少必要参数，请重新申请一封重置邮件。</Alert>
          <p className="form__aside">
            <Link to="/forgot-password">重新申请重置链接</Link>
          </p>
        </div>
      </AuthLayout>
    );
  }

  if (done) {
    return (
      <AuthLayout title="密码已重置" subtitle="请使用新密码登录">
        <div className="form">
          <Alert variant="success">密码修改成功。为安全起见，其他设备上的登录状态已全部失效。</Alert>
          <p className="form__aside">
            <Link to="/login">去登录</Link>
          </p>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="设置新密码"
      subtitle="链接 30 分钟内有效，且只能使用一次"
      footer={
        <>
          链接失效了？<Link to="/forgot-password">重新申请</Link>
        </>
      }
    >
      <form className="form" onSubmit={handleSubmit} noValidate>
        {formError ? <Alert variant="error">{formError}</Alert> : null}

        <Field
          label="新密码"
          type="password"
          name="new-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          autoComplete="new-password"
          hint="至少 10 位；不要包含邮箱前缀；不能是常见弱口令"
          error={errors.password}
          required
        />

        {violations.length > 0 && errors.password === undefined ? (
          <ul className="rules" aria-label="密码要求">
            {violations.map((item) => (
              <li key={item} className="rules__item">
                {item}
              </li>
            ))}
          </ul>
        ) : null}

        <Field
          label="确认新密码"
          type="password"
          name="confirm-password"
          value={confirm}
          onChange={(event) => setConfirm(event.target.value)}
          autoComplete="new-password"
          error={errors.confirm}
          required
        />

        <SubmitButton pending={pending} pendingLabel="提交中…">
          重置密码
        </SubmitButton>
      </form>
    </AuthLayout>
  );
}
