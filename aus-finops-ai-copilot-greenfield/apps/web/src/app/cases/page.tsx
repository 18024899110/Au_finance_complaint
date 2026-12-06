"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { useAppSession } from "@/components/layout/AppShell";
import { ApiClientError, CaseApiClient } from "@/lib/api/client";
import type { CaseProjection } from "@/types/api";

export default function CasesPage() {
  const { session, state: sessionState } = useAppSession();
  const router = useRouter();
  const [cases, setCases] = useState<readonly CaseProjection[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    if (sessionState !== "ready" || session === null) {
      if (sessionState === "unavailable") {
        setState("error");
        setErrorCode("web_session_bridge_not_configured");
      }
      return;
    }
    new CaseApiClient({})
      .listCases()
      .then((response) => {
        setCases(response.cases);
        setState("ready");
      })
      .catch((error: unknown) => {
        setState("error");
        setErrorCode(error instanceof ApiClientError ? error.code : "case_list_unavailable");
      });
  }, [session, sessionState]);

  // 1. 输入：调用方传入的 createCase 函数参数。
  // 2. 逻辑：执行 createCase 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  async function createCase(): Promise<void> {
    setCreating(true);
    setErrorCode(null);
    try {
      const created = await new CaseApiClient({}).createCase();
      router.push(`/cases/${created.case_id}/workspace`);
    } catch (error: unknown) {
      setErrorCode(error instanceof ApiClientError ? error.code : "case_create_failed");
    } finally {
      setCreating(false);
    }
  }

  return (
    <section aria-labelledby="case-list-heading">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Cases</p>
          <h1 id="case-list-heading">案件工作台</h1>
          <p className="page-subtitle">仅显示后端授权的案件投影。</p>
        </div>
        <div className="case-card-actions">
          {session?.capabilities.includes("case.create") ? (
            <button type="button" onClick={() => void createCase()} disabled={creating}>
              {creating ? "正在创建" : "新建案件"}
            </button>
          ) : null}
          <span className="status-badge">{state === "ready" ? `${cases.length} 个案件` : state}</span>
        </div>
      </div>
      {state === "loading" ? <p className="workspace-loading">正在读取案件范围…</p> : null}
      {state === "error" ? (
        <div className="workspace-problem" role="alert">
          <h2>案件列表暂不可用</h2>
          <p>安全代码: {errorCode}</p>
        </div>
      ) : null}
      {state === "ready" && cases.length === 0 ? (
        <p className="empty-state">当前会话没有可查看的案件。</p>
      ) : null}
      {state === "ready" && cases.length > 0 ? (
        <ul className="case-list">
          {cases.map((item) => (
            <li key={item.case_id} className="case-card">
              <div>
                <h2>案件 {item.case_id.slice(0, 8)}</h2>
                <p>最后更新: {formatDate(item.updated_at)} · 版本 {item.version}</p>
              </div>
              <div className="case-card-actions">
                <span className="status-badge">{item.technical_state}</span>
                <Link className="primary-link" href={`/cases/${item.case_id}/workspace`}>打开</Link>
              </div>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

// 1. 输入：调用方传入的 formatDate 函数参数。
// 2. 逻辑：执行 formatDate 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "未知" : date.toLocaleString("zh-CN");
}
