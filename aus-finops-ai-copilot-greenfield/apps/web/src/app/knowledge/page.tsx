"use client";

import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { useAppSession } from "@/components/layout/AppShell";
import { ApiClientError, CaseApiClient } from "@/lib/api/client";
import type { TenantPolicyMetadata } from "@/types/api";

export default function KnowledgePage() {
  const { session, state: sessionState } = useAppSession();
  const [policies, setPolicies] = useState<readonly TenantPolicyMetadata[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [productArea, setProductArea] = useState("");
  const [jurisdiction, setJurisdiction] = useState("AU");
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [effectiveTo, setEffectiveTo] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (sessionState !== "ready" || session === null || !session.capabilities.includes("policy.read")) return;
    new CaseApiClient({}).listPolicies().then((result) => setPolicies(result.policies)).catch((reason: unknown) => {
      setError(reason instanceof ApiClientError ? reason.code : "policy_metadata_unavailable");
    });
  }, [session, sessionState]);

  if (sessionState === "unavailable") {
    return <section className="workspace-problem" aria-live="polite"><h1>知识治理暂不可用</h1><p>安全代码: web_session_bridge_not_configured</p></section>;
  }

  // 1. 输入：调用方传入的 uploadPolicy 函数参数。
  // 2. 逻辑：执行 uploadPolicy 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  async function uploadPolicy(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const input = event.currentTarget.elements.namedItem("policy-file");
    const file = input instanceof HTMLInputElement ? input.files?.[0] : undefined;
    if (file === undefined) {
      setError("policy_file_required");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await new CaseApiClient({}).uploadPolicy(file, {
        title,
        productArea,
        jurisdiction,
        effectiveFrom,
        ...(effectiveTo.length === 0 ? {} : { effectiveTo }),
      });
      const result = await new CaseApiClient({}).listPolicies();
      setPolicies(result.policies);
      setTitle("");
      setProductArea("");
      setEffectiveFrom("");
      setEffectiveTo("");
      event.currentTarget.reset();
    } catch (reason: unknown) {
      setError(reason instanceof ApiClientError ? reason.code : "policy_upload_failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="knowledge-heading">
      <div className="page-heading"><div><p className="eyebrow">Knowledge</p><h1 id="knowledge-heading">知识治理</h1><p className="page-subtitle">只显示政策身份和生命周期元数据，不显示政策正文。</p></div><span className="status-badge">{policies.length} 项</span></div>
      {session?.capabilities.includes("policy.upload") ? (
        <form className="command-form command-form--wide" onSubmit={(event) => void uploadPolicy(event)}>
          <h2>上传政策版本</h2>
          <label>标题<input value={title} onChange={(event) => setTitle(event.target.value)} required maxLength={256} /></label>
          <label>产品范围<input value={productArea} onChange={(event) => setProductArea(event.target.value)} required /></label>
          <label>司法辖区<input value={jurisdiction} onChange={(event) => setJurisdiction(event.target.value)} required /></label>
          <label>生效日期<input type="date" value={effectiveFrom} onChange={(event) => setEffectiveFrom(event.target.value)} required /></label>
          <label>结束日期<input type="date" value={effectiveTo} onChange={(event) => setEffectiveTo(event.target.value)} /></label>
          <label>文件<input id="policy-file" name="policy-file" type="file" required /></label>
          <button type="submit" disabled={busy}>{busy ? "提交中" : "提交审核"}</button>
        </form>
      ) : null}
      {error ? <div className="workspace-problem" role="alert"><h2>政策元数据暂不可用</h2><p>安全代码: {error}</p></div> : null}
      {!session?.capabilities.includes("policy.read") && sessionState === "ready" ? <p className="empty-state">当前身份没有政策元数据权限。</p> : null}
      {!error && policies.length === 0 ? <p className="empty-state">当前租户没有可显示的政策元数据。</p> : null}
      <ul className="case-list">
        {policies.map((policy) => <li key={policy.policy_id} className="case-card"><div><h2>{policy.title}</h2><p>{policy.product_area} · {policy.jurisdiction} · 版本 {policy.version}</p></div><span className="status-badge">{policy.lifecycle_status}</span></li>)}
      </ul>
    </section>
  );
}
