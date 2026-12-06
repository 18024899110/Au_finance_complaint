"use client";

import { useEffect, useState } from "react";

import { useAppSession } from "@/components/layout/AppShell";
import { ApiClientError, CaseApiClient } from "@/lib/api/client";
import type { AuditEventProjection } from "@/types/api";

export default function AuditPage() {
  const { session, state: sessionState } = useAppSession();
  const [events, setEvents] = useState<readonly AuditEventProjection[]>([]);
  const [error, setError] = useState<string | null>(null);
  const canReadAudit = session?.capabilities.some((value) => ["audit.read", "audit.read_operational", "audit.read_case"].includes(value)) ?? false;

  useEffect(() => {
    if (sessionState !== "ready" || session === null || !canReadAudit) return;
    new CaseApiClient({}).listAuditEvents().then((result) => setEvents(result.events)).catch((reason: unknown) => {
      setError(reason instanceof ApiClientError ? reason.code : "audit_unavailable");
    });
  }, [canReadAudit, session, sessionState]);

  if (sessionState === "unavailable") {
    return <section className="workspace-problem" aria-live="polite"><h1>审计与风险暂不可用</h1><p>安全代码: web_session_bridge_not_configured</p></section>;
  }

  return (
    <section aria-labelledby="audit-heading">
      <div className="page-heading"><div><p className="eyebrow">Audit</p><h1 id="audit-heading">审计与风险</h1><p className="page-subtitle">只显示已授权的操作元数据，不显示正文、摘要或隐藏推理。</p></div><span className="status-badge">{events.length} 条</span></div>
      {!canReadAudit && sessionState === "ready" ? <p className="empty-state">当前身份没有审计读取权限。</p> : null}
      {error ? <div className="workspace-problem" role="alert"><h2>审计记录暂不可用</h2><p>安全代码: {error}</p></div> : null}
      {!error && canReadAudit && events.length === 0 ? <p className="empty-state">当前范围没有可显示的审计记录。</p> : null}
      <ul className="event-list audit-list">{events.map((event) => <li key={event.audit_id}><span>{event.action} · {event.object_type} {event.object_id.slice(0, 8)}</span><small>{formatDate(event.created_at)}</small></li>)}</ul>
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
