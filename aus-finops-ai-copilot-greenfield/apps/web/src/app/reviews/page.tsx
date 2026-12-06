"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { useAppSession } from "@/components/layout/AppShell";
import { ApiClientError, CaseApiClient } from "@/lib/api/client";
import type { ReviewTaskProjection } from "@/types/api";

export default function ReviewsPage() {
  const { session, state: sessionState } = useAppSession();
  const [tasks, setTasks] = useState<readonly ReviewTaskProjection[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyTask, setBusyTask] = useState<string | null>(null);
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (sessionState !== "ready" || session === null || !session.capabilities.includes("review.read")) return;
    new CaseApiClient({}).listReviewTasks().then((result) => setTasks(result.tasks)).catch((reason: unknown) => {
      setError(reason instanceof ApiClientError ? reason.code : "review_tasks_unavailable");
    });
  }, [session, sessionState]);

  if (sessionState === "unavailable") {
    return <section className="workspace-problem" aria-live="polite"><h1>合规复核暂不可用</h1><p>安全代码: web_session_bridge_not_configured</p></section>;
  }

  // 1. 输入：调用方传入的 claim 函数参数。
  // 2. 逻辑：执行 claim 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  async function claim(task: ReviewTaskProjection): Promise<void> {
    setBusyTask(task.task_id);
    setError(null);
    try {
      await new CaseApiClient({}).claimReviewTask(task.task_id, task.state_version);
      const result = await new CaseApiClient({}).listReviewTasks();
      setTasks(result.tasks);
    } catch (reasonValue: unknown) {
      setError(reasonValue instanceof ApiClientError ? reasonValue.code : "review_task_claim_failed");
    } finally {
      setBusyTask(null);
    }
  }

  // 1. 输入：调用方传入的 resolve 函数参数。
  // 2. 逻辑：执行 resolve 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  async function resolve(task: ReviewTaskProjection): Promise<void> {
    if (reason.trim().length === 0) {
      setError("review_reason_required");
      return;
    }
    setBusyTask(task.task_id);
    setError(null);
    try {
      await new CaseApiClient({}).resolveReviewTask(
        task.task_id,
        task.state_version,
        "request_revision",
        reason.trim(),
      );
      const result = await new CaseApiClient({}).listReviewTasks();
      setTasks(result.tasks);
      setReason("");
    } catch (reasonValue: unknown) {
      setError(reasonValue instanceof ApiClientError ? reasonValue.code : "review_task_resolution_failed");
    } finally {
      setBusyTask(null);
    }
  }

  return (
    <section aria-labelledby="reviews-heading">
      <div className="page-heading">
        <div><p className="eyebrow">Reviews</p><h1 id="reviews-heading">合规复核</h1><p className="page-subtitle">只显示当前身份有权查看的复核任务投影。</p></div>
        <span className="status-badge">{tasks.length} 项</span>
      </div>
      {!session?.capabilities.includes("review.read") && sessionState === "ready" ? <p className="empty-state">当前身份没有复核队列权限。</p> : null}
      {error ? <div className="workspace-problem" role="alert"><h2>复核队列暂不可用</h2><p>安全代码: {error}</p></div> : null}
      {!error && tasks.length === 0 ? <p className="empty-state">当前没有可分配或已领取的复核任务。</p> : null}
      <ul className="case-list">
        {tasks.map((task) => (
          <li key={task.task_id} className="case-card">
            <div><h2>{task.task_type}</h2><p>案件 {task.case_id.slice(0, 8)} · Draft {task.draft_version_id.slice(0, 8)}</p></div>
            <div className="case-card-actions">
              <span className="status-badge">{task.status}</span>
              <Link className="primary-link" href={`/cases/${task.case_id}/workspace`}>查看案件</Link>
              {task.status === "pending" ? (
                <button type="button" disabled={busyTask === task.task_id} onClick={() => void claim(task)}>领取</button>
              ) : null}
              {task.status === "assigned" && task.assigned_to !== null ? (
                <>
                  <input
                    aria-label="复核理由"
                    value={reason}
                    onChange={(event) => setReason(event.target.value)}
                    placeholder="结构化复核理由"
                  />
                  <button type="button" disabled={busyTask === task.task_id} onClick={() => void resolve(task)}>请求修订</button>
                </>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
