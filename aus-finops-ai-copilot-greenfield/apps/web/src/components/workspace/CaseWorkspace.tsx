"use client";

import { useEffect, useState } from "react";

import { AttachmentPanel } from "@/components/workspace/AttachmentPanel";
import { RunEventsPanel } from "@/components/workspace/RunEventsPanel";
import { useAppSession } from "@/components/layout/AppShell";
import { DraftPanel } from "@/components/workspace/DraftPanel";
import { EvidencePanel } from "@/components/workspace/EvidencePanel";
import { ApiClientError, CaseApiClient } from "@/lib/api/client";
import type { CaseWorkspaceData } from "@/types/workspace";
import { useRunEvents } from "@/hooks/use-run-events";

interface CaseWorkspaceProps {
  readonly caseId: string;
}

// 1. 输入：调用方传入的 CaseWorkspace 函数参数。
// 2. 逻辑：执行 CaseWorkspace 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function CaseWorkspace({ caseId }: CaseWorkspaceProps) {
  const { session, state: sessionState } = useAppSession();
  const [data, setData] = useState<CaseWorkspaceData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mutationError, setMutationError] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [mutationBusy, setMutationBusy] = useState(false);
  const runEvents = useRunEvents(data?.conversation?.active_run_id ?? null);

  // 1. 输入：调用方传入的 refreshWorkspace 函数参数。
  // 2. 逻辑：执行 refreshWorkspace 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  async function refreshWorkspace(): Promise<void> {
    const client = new CaseApiClient({});
    setData(await client.loadWorkspace(caseId));
  }

  // 1. 输入：调用方传入的 mutate 函数参数。
  // 2. 逻辑：执行 mutate 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  async function mutate(operation: (client: CaseApiClient) => Promise<unknown>): Promise<void> {
    setMutationBusy(true);
    setMutationError(null);
    try {
      await operation(new CaseApiClient({}));
      await refreshWorkspace();
    } catch (mutation: unknown) {
      setMutationError(mutation instanceof ApiClientError ? mutation.code : "mutation_failed");
    } finally {
      setMutationBusy(false);
    }
  }

  useEffect(() => {
    if (sessionState !== "ready" || session === null) {
      if (sessionState === "unavailable") setError("web_session_bridge_not_configured");
      return;
    }
    const controller = new AbortController();
    const client = new CaseApiClient({
      fetcher: (input, init) => fetch(input, { ...init, signal: controller.signal }),
    });
    client.loadWorkspace(caseId).then(setData).catch((loadError: unknown) => {
      if (loadError instanceof DOMException && loadError.name === "AbortError") {
        return;
      }
      setError(loadError instanceof ApiClientError ? loadError.code : "workspace_unavailable");
    });
    return () => controller.abort();
  }, [caseId, session, sessionState]);

  if (error) {
    return (
      <section className="workspace-problem" aria-live="polite">
        <h2>工作台暂不可用</h2>
        <p>安全代码: {error}</p>
        <p>此页面不会存储或请求浏览器 Bearer Token。请使用已批准的本地开发会话桥接。</p>
      </section>
    );
  }

  if (!data) {
    return <p className="workspace-loading" aria-live="polite">正在读取后端授权投影…</p>;
  }
  if (session === null) {
    return <p className="workspace-problem" role="alert">安全会话不可用。</p>;
  }

  const activeAttachments = data.attachments.filter((attachment) => attachment.lifecycle_status === "active");
  const attachmentsReady = activeAttachments.every((attachment) =>
    attachment.processing_status === "ready" || attachment.processing_status === "ready_with_warning",
  );
  const mutationMessage = mutationError === "attachment_preconditions_failed"
    ? "附件仍在安全扫描、解析或索引处理中，完成后才能提交 Turn。"
    : mutationError === "runtime_not_enabled"
      ? "Agent 运行时尚未在当前开发环境启用。"
      : mutationError;

  return (
    <div className="workspace-grid">
      <aside className="workspace-pane" aria-label="案件资料">
        <header>
          <p className="eyebrow">Case</p>
          <h1>案件工作台</h1>
          <p className="case-reference">受控案件视图</p>
        </header>
        <AttachmentPanel
          attachments={data.attachments}
          canUpload={session.capabilities.includes("attachment.upload")}
          canReprocess={session.capabilities.includes("attachment.reprocess")}
          mutationError={mutationMessage}
          onUpload={(file) => mutate((client) => client.uploadAttachment(caseId, file))}
          onReprocess={(attachmentId) => mutate((client) => client.reprocessAttachment(caseId, attachmentId))}
        />
      </aside>
      <main className="workspace-pane workspace-pane--main">
        <section aria-labelledby="conversation-heading">
          <div className="panel-heading">
            <h2 id="conversation-heading">Conversation</h2>
            <span>{data.conversation?.status ?? "not_started"}</span>
          </div>
          <p className="empty-state">
            {data.conversation?.active_turn_id
              ? "当前存在活动 Turn；所有查看者均由后端锁定。"
              : "没有活动 Turn。运行入口由后端就绪门禁与权限决定。"}
          </p>
          {session.capabilities.includes("conversation.turn.create") ? (
            <form
              className="command-form"
              onSubmit={(event) => {
                event.preventDefault();
                if (message.trim().length === 0 || mutationBusy) return;
                const operation = data.conversation === null
                  ? (client: CaseApiClient) => client.startConversation(caseId, message.trim())
                  : (client: CaseApiClient) => client.createTurn(data.conversation!.conversation_id, message.trim(), "case_question");
                void mutate(operation).then(() => setMessage(""));
              }}
            >
              <label htmlFor="case-message">消息</label>
              <textarea
                id="case-message"
                value={message}
                onChange={(event) => setMessage(event.target.value)}
                rows={3}
                maxLength={4000}
                required
              />
              <button type="submit" disabled={mutationBusy || message.trim().length === 0 || !attachmentsReady}>
                {data.conversation === null ? "启动分析" : "提交 Turn"}
              </button>
            </form>
          ) : null}
          <RunEventsPanel events={runEvents.events} connection={runEvents.connection} />
        </section>
        <EvidencePanel evidence={data.evidence} />
      </main>
      <aside className="workspace-pane" aria-label="草稿和合规">
        <DraftPanel
          draft={data.draft}
          compliance={data.compliance}
        />
      </aside>
    </div>
  );
}
