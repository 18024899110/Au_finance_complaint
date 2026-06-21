"use client";

import {
  BarChart3, Activity, Shield, GitBranch,
  Loader2, ChevronLeft, ChevronRight, Clock, User,
} from "lucide-react";
import { useState } from "react";
import { useAuditLogs } from "@/lib/api";
import type { AuditLog } from "@/lib/api";

const ACTION_BADGE: Record<string, string> = {
  case_created:          "badge-open",
  case_updated:          "badge-review",
  case_closed:           "badge-resolved",
  review_approved:       "badge-resolved",
  review_rejected:       "badge-high",
  review_escalated:      "badge-escalated",
  review_redraft:        "badge-review",
  document_uploaded:     "badge-pending",
  document_indexed:      "badge-resolved",
  workflow_triggered:    "badge-open",
  workflow_completed:    "badge-resolved",
  workflow_failed:       "badge-high",
};

const OBJECT_TYPE_COLORS: Record<string, string> = {
  case:      "text-blue-400",
  review:    "text-amber-400",
  document:  "text-green-400",
  workflow:  "text-purple-400",
};

function formatOccurred(iso: string): string {
  return new Date(iso).toLocaleDateString("en-AU", {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

function formatAction(action: string): string {
  return action.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export default function AdminPage() {
  const [page, setPage] = useState(1);
  const PAGE_SIZE = 25;

  const { data, isLoading, isError } = useAuditLogs({ page, page_size: PAGE_SIZE });
  const logs = data?.items ?? [];
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="space-y-5 animate-fade-in">
      <div>
        <h1 className="font-display text-3xl font-light">Evaluation & Admin</h1>
        <p className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>
          LangSmith evaluation, audit logs, and system administration
        </p>
      </div>

      {/* Phase placeholder cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {[
          { icon: BarChart3, title: "Evaluation Dashboard", badge: "Phase 10", color: "var(--status-open)",
            desc: "Run and compare evaluation experiments across retrieval strategies, prompt versions, and model configurations." },
          { icon: Activity, title: "LangSmith Traces", badge: "Phase 8", color: "var(--status-review)",
            desc: "Inspect workflow run traces, tool call sequences, model outputs, and latency breakdowns." },
          { icon: GitBranch, title: "Workflow Config", badge: "Phase 9", color: "var(--status-escalated)",
            desc: "Configure LangGraph parameters, risk threshold rules, routing criteria, and PII redaction settings." },
        ].map((item) => {
          const Icon = item.icon;
          return (
            <div key={item.title} className="card px-4 py-4 flex items-start gap-3">
              <div className="w-9 h-9 rounded-md flex items-center justify-center shrink-0"
                   style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)" }}>
                <Icon size={16} style={{ color: item.color }} />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2 mb-1">
                  <p className="text-sm font-medium" style={{ color: "var(--text-primary)" }}>{item.title}</p>
                  <span className="badge badge-pending" style={{ fontSize: "10px" }}>{item.badge}</span>
                </div>
                <p className="text-xs leading-relaxed" style={{ color: "var(--text-muted)" }}>{item.desc}</p>
              </div>
            </div>
          );
        })}
      </div>

      {/* Audit Log */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <Shield size={15} style={{ color: "var(--status-resolved)" }} />
            <h2 className="font-display text-xl font-light">Audit Log</h2>
          </div>
          <p className="text-xs font-mono" style={{ color: "var(--text-muted)" }}>
            {isLoading ? "Loading…" : `${total.toLocaleString()} records`}
          </p>
        </div>

        {isLoading ? (
          <div className="card flex items-center justify-center py-16">
            <Loader2 size={22} className="animate-spin" style={{ color: "var(--text-muted)" }} />
          </div>
        ) : isError ? (
          <div className="card py-10 text-center text-sm" style={{ color: "var(--status-high)" }}>
            Failed to load audit log — check API connection
          </div>
        ) : (
          <div className="card overflow-hidden">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Occurred At</th>
                  <th>Action</th>
                  <th>Object Type</th>
                  <th>Object ID</th>
                  <th>Actor</th>
                  <th>Changes</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((log: AuditLog) => (
                  <tr key={log.log_id}>
                    <td>
                      <div className="flex items-center gap-1.5">
                        <Clock size={11} style={{ color: "var(--text-muted)" }} />
                        <span className="font-mono text-xs" style={{ color: "var(--text-muted)" }}>
                          {formatOccurred(log.occurred_at)}
                        </span>
                      </div>
                    </td>
                    <td>
                      <span className={`badge ${ACTION_BADGE[log.action] ?? "badge-pending"}`} style={{ fontSize: "10px" }}>
                        {formatAction(log.action)}
                      </span>
                    </td>
                    <td>
                      <span className={`text-xs font-mono font-medium ${OBJECT_TYPE_COLORS[log.object_type] ?? ""}`}>
                        {log.object_type}
                      </span>
                    </td>
                    <td>
                      <span className="font-mono text-xs" style={{ color: "var(--text-secondary)" }}>
                        {log.object_id.slice(0, 8)}…
                      </span>
                    </td>
                    <td>
                      {log.actor_id ? (
                        <div className="flex items-center gap-1.5">
                          <User size={11} style={{ color: "var(--text-muted)" }} />
                          <span className="font-mono text-xs" style={{ color: "var(--text-secondary)" }}>
                            {log.actor_id.slice(0, 8)}…
                          </span>
                        </div>
                      ) : (
                        <span className="text-xs" style={{ color: "var(--text-muted)" }}>system</span>
                      )}
                    </td>
                    <td>
                      {(log.before_summary || log.after_summary) ? (
                        <span className="text-xs font-mono px-1.5 py-0.5 rounded"
                              style={{ background: "var(--bg-elevated)", color: "var(--text-muted)", fontSize: "10px" }}>
                          {Object.keys(log.after_summary ?? log.before_summary ?? {}).slice(0, 2).join(", ")}
                        </span>
                      ) : (
                        <span className="text-xs" style={{ color: "var(--text-muted)" }}>—</span>
                      )}
                    </td>
                  </tr>
                ))}
                {logs.length === 0 && (
                  <tr>
                    <td colSpan={6} className="text-center py-10 text-sm" style={{ color: "var(--text-muted)" }}>
                      No audit records yet — run the seed script to populate data
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        {!isLoading && !isError && (
          <div className="flex items-center justify-between px-1 mt-3">
            <p className="text-xs" style={{ color: "var(--text-muted)" }}>
              {total === 0 ? "No records" : `Showing ${(page - 1) * PAGE_SIZE + 1}–${Math.min(page * PAGE_SIZE, total)} of ${total.toLocaleString()} records`}
            </p>
            <div className="flex gap-2">
              <button
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={page <= 1}
                className="btn-secondary h-8 text-xs px-3 flex items-center gap-1"
              >
                <ChevronLeft size={12} /> Previous
              </button>
              <span className="flex items-center px-3 text-xs font-mono" style={{ color: "var(--text-muted)" }}>
                {page} / {pages}
              </span>
              <button
                onClick={() => setPage((p) => Math.min(pages, p + 1))}
                disabled={page >= pages}
                className="btn-secondary h-8 text-xs px-3 flex items-center gap-1"
              >
                Next <ChevronRight size={12} />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
