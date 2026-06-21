"use client";

import { ClipboardCheck, AlertTriangle, Clock, ChevronRight, User, Loader2, CheckCircle2, Zap, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useReviewQueue, useSubmitReviewAction } from "@/lib/api";
import type { ReviewTask } from "@/lib/api";

const PRIORITY_BADGE: Record<string, string> = {
  low: "badge-pending", medium: "badge-open", high: "badge-high", critical: "badge-critical",
};

function formatWaiting(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60_000);
  if (mins < 60) return `${mins} min`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs} hr ${mins % 60} min`;
  return `${Math.floor(hrs / 24)} day ${hrs % 24} hr`;
}

function ReviewActionPanel({ task }: { task: ReviewTask }) {
  const [comment, setComment] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const submitAction = useSubmitReviewAction(task.task_id);

  const handleAction = (action: string) => {
    submitAction.mutate(
      { action, comment: comment || undefined },
      {
        onSuccess: () => setSubmitted(true),
      }
    );
  };

  if (submitted || task.status === "completed" || task.status === "escalated") {
    return (
      <div className="mt-3 px-3 py-2 rounded-md text-xs text-center"
           style={{ background: "rgba(16,185,129,0.08)", color: "var(--status-resolved)" }}>
        <CheckCircle2 size={12} className="inline mr-1" />
        Action recorded — {task.action ?? "submitted"}
      </div>
    );
  }

  return (
    <div className="mt-3 space-y-2 border-t pt-3" style={{ borderColor: "var(--border)" }}>
      <textarea
        rows={2}
        placeholder="Review notes (optional)…"
        className="input w-full text-xs resize-none"
        value={comment}
        onChange={(e) => setComment(e.target.value)}
      />
      <div className="grid grid-cols-2 gap-1.5">
        <button
          onClick={() => handleAction("approve")}
          disabled={submitAction.isPending}
          className="btn-primary text-xs h-8 justify-center"
        >
          {submitAction.isPending ? <Loader2 size={11} className="animate-spin" /> : <CheckCircle2 size={11} />}
          Approve
        </button>
        <button
          onClick={() => handleAction("reject")}
          disabled={submitAction.isPending}
          className="btn-secondary text-xs h-8 justify-center border-red-500/30 text-red-400 hover:bg-red-500/10"
        >
          Reject
        </button>
        <button
          onClick={() => handleAction("request_redraft")}
          disabled={submitAction.isPending}
          className="btn-secondary text-xs h-8 justify-center col-span-2"
        >
          <Zap size={11} /> Request Redraft
        </button>
        <button
          onClick={() => handleAction("escalate")}
          disabled={submitAction.isPending}
          className="btn-secondary text-xs h-8 justify-center col-span-2 border-purple-500/30 text-purple-400"
        >
          <ExternalLink size={11} /> Escalate to Specialist
        </button>
      </div>
      {submitAction.isError && (
        <p className="text-xs" style={{ color: "var(--status-high)" }}>
          {submitAction.error?.message}
        </p>
      )}
    </div>
  );
}

export default function ReviewPage() {
  const [expanded, setExpanded] = useState<string | null>(null);
  const { data, isLoading, isError } = useReviewQueue();
  const tasks = data?.items ?? [];
  const criticalCount = tasks.filter((t: ReviewTask) => t.risk_flags.includes("hardship") || t.risk_flags.includes("vulnerable_customer")).length;

  return (
    <div className="space-y-5 animate-fade-in">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-display text-3xl font-light">Review Queue</h1>
          <p className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>
            {isLoading ? "Loading…" : `${data?.total ?? 0} cases awaiting reviewer action`}
          </p>
        </div>
        {criticalCount > 0 && (
          <div className="rounded-md px-3 py-1.5 flex items-center gap-2"
               style={{ background: "rgba(239,68,68,0.1)", border: "1px solid rgba(239,68,68,0.2)" }}>
            <AlertTriangle size={13} style={{ color: "#f87171" }} />
            <span className="text-xs font-medium" style={{ color: "#f87171" }}>
              {criticalCount} high risk pending
            </span>
          </div>
        )}
      </div>

      {isLoading ? (
        <div className="flex items-center justify-center py-16">
          <Loader2 size={22} className="animate-spin" style={{ color: "var(--text-muted)" }} />
        </div>
      ) : isError ? (
        <div className="card px-5 py-10 text-center text-sm" style={{ color: "var(--status-high)" }}>
          Failed to load review queue — check API connection
        </div>
      ) : tasks.length === 0 ? (
        <div className="card px-5 py-12 text-center">
          <ClipboardCheck size={32} className="mx-auto mb-3" style={{ color: "var(--text-muted)" }} />
          <p className="text-sm font-medium" style={{ color: "var(--text-secondary)" }}>All caught up</p>
          <p className="text-xs mt-1" style={{ color: "var(--text-muted)" }}>No cases pending review</p>
        </div>
      ) : (
        <div className="space-y-3">
          {tasks.map((task: ReviewTask) => {
            const isOpen = expanded === task.task_id;
            return (
              <div key={task.task_id} className="card px-5 py-4">
                <div className="flex items-start justify-between gap-4">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2.5 flex-wrap mb-2">
                      <Link
                        href={`/cases/${task.case_id}`}
                        className="font-mono text-xs font-medium transition-colors hover:text-[var(--gold)]"
                        style={{ color: "var(--status-open)" }}
                      >
                        {task.case_id.slice(0, 8)}…
                      </Link>
                      <span className="badge badge-review" style={{ fontSize: "10px" }}>{task.status}</span>
                      {task.risk_flags.map((f) => (
                        <span key={f} className="risk-flag">
                          <AlertTriangle size={9} />{f.replace(/_/g, " ")}
                        </span>
                      ))}
                    </div>
                    <div className="flex items-center gap-4 mt-2">
                      <div className="flex items-center gap-1.5">
                        <Clock size={11} style={{ color: "var(--text-muted)" }} />
                        <span className="font-mono text-xs" style={{ color: "var(--text-muted)" }}>
                          waiting {formatWaiting(task.created_at)}
                        </span>
                      </div>
                      <span className="font-mono text-xs" style={{ color: "var(--text-muted)", fontSize: "10px" }}>
                        run {task.run_id.slice(0, 8)}…
                      </span>
                      {task.reviewer_id && (
                        <div className="flex items-center gap-1.5">
                          <User size={11} style={{ color: "var(--text-muted)" }} />
                          <span className="text-xs" style={{ color: "var(--text-secondary)" }}>
                            {task.reviewer_id.slice(0, 8)}…
                          </span>
                        </div>
                      )}
                    </div>
                    {isOpen && <ReviewActionPanel task={task} />}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => setExpanded(isOpen ? null : task.task_id)}
                      className="btn-primary text-xs h-8 px-3 flex items-center gap-1.5"
                    >
                      <ClipboardCheck size={12} />
                      {isOpen ? "Collapse" : "Review"}
                    </button>
                    <Link
                      href={`/cases/${task.case_id}`}
                      className="flex items-center justify-center w-8 h-8 rounded-md transition-colors hover:bg-[var(--bg-card-hover)]"
                      style={{ border: "1px solid var(--border)" }}
                    >
                      <ChevronRight size={14} style={{ color: "var(--text-muted)" }} />
                    </Link>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
