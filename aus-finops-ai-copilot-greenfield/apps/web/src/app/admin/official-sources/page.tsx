"use client";

import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { useAppSession } from "@/components/layout/AppShell";
import { ApiClientError, CaseApiClient } from "@/lib/api/client";
import type { OfficialSourceMetadata } from "@/types/api";

export default function OfficialSourcesPage() {
  const { session, state: sessionState } = useAppSession();
  const [sources, setSources] = useState<readonly OfficialSourceMetadata[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [authority, setAuthority] = useState("");
  const [jurisdiction, setJurisdiction] = useState("");
  const [origin, setOrigin] = useState("");
  const [entrypoint, setEntrypoint] = useState("");
  const [paths, setPaths] = useState("/");

  useEffect(() => {
    if (sessionState !== "ready" || session === null || !session.capabilities.includes("official_source.read_metadata")) return;
    new CaseApiClient({}).listOfficialSources().then(setSources).catch((reason: unknown) => {
      setError(reason instanceof ApiClientError ? reason.code : "official_source_metadata_unavailable");
    });
  }, [session, sessionState]);

  if (sessionState === "unavailable") {
    return <section className="workspace-problem" aria-live="polite"><h1>官方来源管理暂不可用</h1><p>安全代码: web_session_bridge_not_configured</p></section>;
  }

  // 1. 输入：调用方传入的 propose 函数参数。
  // 2. 逻辑：执行 propose 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  async function propose(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await new CaseApiClient({}).proposeOfficialSource({
        authority,
        jurisdiction,
        httpsOrigin: origin,
        pathPrefixes: paths.split(",").map((value) => value.trim()).filter(Boolean),
        entrypointUrl: entrypoint,
        expectedContentTypes: ["application/pdf", "text/html"],
        syncScheduleRef: "manual_only",
      });
      setSources(await new CaseApiClient({}).listOfficialSources());
      setAuthority("");
      setJurisdiction("");
      setOrigin("");
      setEntrypoint("");
      setPaths("/");
      event.currentTarget.reset();
    } catch (reason: unknown) {
      setError(reason instanceof ApiClientError ? reason.code : "official_source_proposal_failed");
    } finally {
      setBusy(false);
    }
  }

  // 1. 输入：调用方传入的 sourceAction 函数参数。
  // 2. 逻辑：执行 sourceAction 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  async function sourceAction(
    source: OfficialSourceMetadata,
    action: "approve" | "suspend" | "reenable",
  ): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const client = new CaseApiClient({});
      if (action === "approve") await client.decideOfficialSource(source.source_id, "approve", "通过来源治理审核", source.version);
      if (action === "suspend") await client.suspendOfficialSource(source.source_id, "安全暂停", source.version);
      if (action === "reenable") await client.reenableOfficialSource(source.source_id, source.version);
      setSources(await client.listOfficialSources());
    } catch (reason: unknown) {
      setError(reason instanceof ApiClientError ? reason.code : "official_source_action_failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="official-sources-heading">
      <div className="page-heading"><div><p className="eyebrow">Administration</p><h1 id="official-sources-heading">官方来源白名单</h1><p className="page-subtitle">仅展示来源治理元数据，不读取政策正文。</p></div><span className="status-badge">{sources.length} 项</span></div>
      {session?.capabilities.includes("official_source.manage") ? (
        <form className="command-form command-form--wide" onSubmit={(event) => void propose(event)}>
          <h2>提议来源</h2>
          <label>权威名称<input value={authority} onChange={(event) => setAuthority(event.target.value)} required /></label>
          <label>司法辖区<input value={jurisdiction} onChange={(event) => setJurisdiction(event.target.value)} required /></label>
          <label>HTTPS Origin<input value={origin} onChange={(event) => setOrigin(event.target.value)} placeholder="https://example.gov.au" required /></label>
          <label>入口 URL<input value={entrypoint} onChange={(event) => setEntrypoint(event.target.value)} required /></label>
          <label>路径前缀<input value={paths} onChange={(event) => setPaths(event.target.value)} required /></label>
          <button type="submit" disabled={busy}>{busy ? "提交中" : "提交双人审批"}</button>
        </form>
      ) : null}
      {error ? <div className="workspace-problem" role="alert"><h2>来源元数据暂不可用</h2><p>安全代码: {error}</p></div> : null}
      {!session?.capabilities.includes("official_source.read_metadata") && sessionState === "ready" ? <p className="empty-state">当前身份没有官方来源元数据权限。</p> : null}
      {!error && sources.length === 0 ? <p className="empty-state">当前没有可显示的官方来源。</p> : null}
      <ul className="case-list">
        {sources.map((source) => <li key={source.source_id} className="case-card"><div><h2>{source.authority}</h2><p>{source.jurisdiction} · {source.https_origin ?? "未配置"}</p></div><div className="case-card-actions"><span className="status-badge">{source.status}</span>{session?.capabilities.includes("official_source.manage") && source.status === "pending_approval" ? <button type="button" disabled={busy} onClick={() => void sourceAction(source, "approve")}>批准</button> : null}{session?.capabilities.includes("official_source.manage") && source.status === "active" ? <button type="button" disabled={busy} onClick={() => void sourceAction(source, "suspend")}>暂停</button> : null}{session?.capabilities.includes("official_source.manage") && source.status === "suspended" ? <button type="button" disabled={busy} onClick={() => void sourceAction(source, "reenable")}>申请重新启用</button> : null}</div></li>)}
      </ul>
    </section>
  );
}
