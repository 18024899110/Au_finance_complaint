"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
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
    const response = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ email, password }),
      credentials: "include",
    });
    if (!response.ok) {
      setError("登录失败，请检查账号和密码。");
      setBusy(false);
      return;
    }
    const sessionResponse = await fetch("/api/backend/api/v1/session", {
      credentials: "include",
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
    if (!sessionResponse.ok) {
      setError("登录成功，但浏览器会话未建立。请使用同一个地址重新打开登录页。");
      setBusy(false);
      return;
    }
    window.location.replace("/cases");
  }

  return (
    <main className="auth-shell">
      <section className="auth-panel" aria-labelledby="login-title">
        <p className="eyebrow">AUS FinOps AI Copilot</p>
        <h1 id="login-title">登录</h1>
        <p className="auth-description">使用你的开发环境账户进入受控工作台。</p>
        <form className="command-form" onSubmit={submit}>
          <label htmlFor="email">邮箱<input id="email" type="email" autoComplete="username" value={email} onChange={(event) => setEmail(event.target.value)} required /></label>
          <label htmlFor="password">密码<input id="password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required /></label>
          {error ? <p className="mutation-error" role="alert">{error}</p> : null}
          <button type="submit" disabled={busy}>{busy ? "登录中…" : "登录"}</button>
        </form>
        <p className="auth-switch">还没有账户？<Link href="/register">使用租户邀请码注册</Link></p>
      </section>
    </main>
  );
}
