"use client";

import Link from "next/link";
import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { usePathname } from "next/navigation";

import { RoleNavigation } from "@/components/layout/RoleNavigation";
import { CaseApiClient } from "@/lib/api/client";
import type { SessionView } from "@/types/session";

interface AppShellProps {
  readonly children: ReactNode;
}

interface AppSessionContextValue {
  readonly session: SessionView | null;
  readonly state: "loading" | "ready" | "unavailable";
}

const AppSessionContext = createContext<AppSessionContextValue>({
  session: null,
  state: "loading",
});

// 1. 输入：调用方传入的 useAppSession 函数参数。
// 2. 逻辑：执行 useAppSession 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function useAppSession(): AppSessionContextValue {
  return useContext(AppSessionContext);
}

// 1. 输入：调用方传入的 AppShell 函数参数。
// 2. 逻辑：执行 AppShell 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const [session, setSession] = useState<SessionView | null>(null);
  const [sessionState, setSessionState] = useState<"loading" | "ready" | "unavailable">("loading");

  useEffect(() => {
    if (pathname === "/login" || pathname === "/register") return;
    let active = true;
    setSessionState("loading");
    new CaseApiClient({})
      .loadSession()
      .then((value) => {
        if (active) {
          setSession(value);
          setSessionState("ready");
        }
      })
      .catch(() => {
        if (active) {
          setSessionState("unavailable");
          window.location.replace("/login");
        }
      });
    return () => {
      active = false;
    };
  }, [pathname]);

  if (pathname === "/login" || pathname === "/register") return <>{children}</>;

  // 1. 输入：调用方传入的 signOut 函数参数。
  // 2. 逻辑：执行 signOut 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  async function signOut() {
    await fetch("/api/auth/local", { method: "DELETE", credentials: "include" });
    setSession(null);
    setSessionState("unavailable");
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div>
          <Link href="/" className="app-brand">AUS FinOps AI Copilot</Link>
          <p className="app-environment">受控开发环境</p>
        </div>
        <div className="app-session" aria-live="polite">
          {sessionState === "loading" ? <span>正在读取会话…</span> : null}
          {session ? (
            <>
              <span>{session.displayName}</span>
              <button type="button" onClick={signOut}>退出会话</button>
            </>
          ) : <span>未建立受控会话</span>}
        </div>
      </header>
      <AppSessionContext.Provider value={{ session, state: sessionState }}>
        <div className="app-body">
          <aside className="app-sidebar">
            <RoleNavigation session={session} />
            {sessionState === "unavailable" ? (
              <p className="navigation-hint">会话不可用；受保护数据请求已停止。</p>
            ) : null}
          </aside>
          <main className="app-main">{children}</main>
        </div>
      </AppSessionContext.Provider>
    </div>
  );
}
