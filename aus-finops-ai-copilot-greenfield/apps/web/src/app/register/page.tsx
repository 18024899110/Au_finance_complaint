"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";

export default function RegisterPage() {
  const [form, setForm] = useState({ email: "", display_name: "", password: "", invitation_code: "" });
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // 1. 输入：调用方传入的 submit 函数参数。
  // 2. 逻辑：执行 submit 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    const response = await fetch("/api/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(form),
      credentials: "include",
    });
    if (!response.ok) {
      setError("注册不可用，请检查邀请码和填写内容。");
      setBusy(false);
      return;
    }
    setMessage("注册成功，请返回登录页面。");
    setBusy(false);
  }

  return (
    <main className="auth-shell">
      <section className="auth-panel" aria-labelledby="register-title">
        <p className="eyebrow">AUS FinOps AI Copilot</p>
        <h1 id="register-title">注册账户</h1>
        <p className="auth-description">注册后默认获得 Case Handler 权限，其他角色需要单独申请并审批。</p>
        <form className="command-form" onSubmit={submit}>
          <label htmlFor="display_name">显示名称<input id="display_name" value={form.display_name} onChange={(event) => setForm({ ...form, display_name: event.target.value })} required /></label>
          <label htmlFor="register-email">邮箱<input id="register-email" type="email" autoComplete="username" value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} required /></label>
          <label htmlFor="register-password">密码<input id="register-password" type="password" autoComplete="new-password" minLength={12} value={form.password} onChange={(event) => setForm({ ...form, password: event.target.value })} required /></label>
          <label htmlFor="invitation_code">租户邀请码<input id="invitation_code" autoComplete="off" value={form.invitation_code} onChange={(event) => setForm({ ...form, invitation_code: event.target.value })} required /></label>
          {error ? <p className="mutation-error" role="alert">{error}</p> : null}
          {message ? <p className="auth-success" role="status">{message}</p> : null}
          <button type="submit" disabled={busy}>{busy ? "提交中…" : "注册"}</button>
        </form>
        <p className="auth-switch">已有账户？<Link href="/login">返回登录</Link></p>
      </section>
    </main>
  );
}
