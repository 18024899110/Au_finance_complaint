"use client";

import {
  FolderOpen, Filter, Search, Plus, Clock, AlertTriangle, ChevronLeft, ChevronRight, Loader2,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useCases } from "@/lib/api";
import type { Case } from "@/lib/api";

const STATUS_BADGE: Record<string, string> = {
  open: "badge-open", in_triage: "badge-review", awaiting_review: "badge-review",
  escalated: "badge-escalated", resolved: "badge-resolved", closed: "badge-pending",
};
const STATUS_LABEL: Record<string, string> = {
  open: "Open", in_triage: "In Triage", awaiting_review: "Awaiting Review",
  escalated: "Escalated", resolved: "Resolved", closed: "Closed",
};
const PRIORITY_BADGE: Record<string, string> = {
  low: "badge-pending", medium: "badge-open", high: "badge-high", critical: "badge-critical",
};
const STATUS_FILTERS = ["All", "open", "in_triage", "awaiting_review", "escalated", "resolved"];

function formatProductArea(s: string) {
  return s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatDate(iso: string) {
  return new Date(iso).toLocaleDateString("en-AU", {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

export default function CasesPage() {
  const [statusFilter, setStatusFilter] = useState<string>("All");
  const [page, setPage] = useState(1);
  const PAGE_SIZE = 20;

  const { data, isLoading, isError } = useCases({
    ...(statusFilter !== "All" && { status: statusFilter }),
    page,
    page_size: PAGE_SIZE,
  });

  const cases = data?.items ?? [];
  const total = data?.total ?? 0;
  const pages = data?.pages ?? 1;

  return (
    <div className="space-y-5 animate-fade-in">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-display text-3xl font-light">Complaint Cases</h1>
          <p className="text-sm mt-1" style={{ color: "var(--text-secondary)" }}>
            {isLoading ? "Loading…" : `${total} cases`}
            {statusFilter !== "All" ? ` · filtered by ${STATUS_LABEL[statusFilter] ?? statusFilter}` : ""}
          </p>
        </div>
        <Link href="/cases/new" className="btn-primary">
          <Plus size={14} />
          New Case
        </Link>
      </div>

      {/* Filter bar */}
      <div className="card px-4 py-3 flex items-center gap-3 flex-wrap">
        <div className="relative flex-1 min-w-48">
          <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2" style={{ color: "var(--text-muted)" }} />
          <input type="text" placeholder="Search cases…" className="input pl-9 h-8 text-xs w-full" readOnly />
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {STATUS_FILTERS.map((s) => (
            <button
              key={s}
              onClick={() => { setStatusFilter(s); setPage(1); }}
              className={`btn-secondary h-8 text-xs px-3 ${statusFilter === s ? "border-[var(--border-accent)] !text-[var(--gold)]" : ""}`}
            >
              {s === "All" ? "All Status" : STATUS_LABEL[s] ?? s}
            </button>
          ))}
        </div>
      </div>

      {/* Cases table */}
      <div className="card overflow-hidden">
        {isLoading ? (
          <div className="flex items-center justify-center py-16">
            <Loader2 size={22} className="animate-spin" style={{ color: "var(--text-muted)" }} />
          </div>
        ) : isError ? (
          <div className="py-12 text-center text-sm" style={{ color: "var(--status-high)" }}>
            Failed to load cases — check API connection
          </div>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Case ID</th>
                <th>Product Area</th>
                <th>Channel</th>
                <th>Status</th>
                <th>Priority</th>
                <th>Risk Flags</th>
                <th>Customer</th>
                <th>Created</th>
              </tr>
            </thead>
            <tbody>
              {cases.map((c: Case) => {
                const riskFlags = c.classification?.risk_flags ?? [];
                return (
                  <tr key={c.case_id}>
                    <td>
                      <Link
                        href={`/cases/${c.case_id}`}
                        className="font-mono text-xs font-medium transition-colors hover:text-[var(--gold)]"
                        style={{ color: "var(--status-open)" }}
                      >
                        {c.case_id.slice(0, 8)}…
                      </Link>
                    </td>
                    <td>
                      <span className="text-xs font-mono" style={{ color: "var(--text-muted)" }}>
                        {formatProductArea(c.product_area)}
                      </span>
                    </td>
                    <td>
                      <span className="text-xs" style={{ color: "var(--text-muted)" }}>
                        {c.complaint_channel}
                      </span>
                    </td>
                    <td>
                      <span className={`badge ${STATUS_BADGE[c.status] ?? "badge-pending"}`}>
                        {STATUS_LABEL[c.status] ?? c.status}
                      </span>
                    </td>
                    <td>
                      <span className={`badge ${PRIORITY_BADGE[c.priority] ?? "badge-pending"}`}>
                        {c.priority}
                      </span>
                    </td>
                    <td>
                      <div className="flex flex-wrap gap-1">
                        {c.is_hardship_related && (
                          <span className="risk-flag"><AlertTriangle size={9} />hardship</span>
                        )}
                        {c.is_vulnerable_customer && (
                          <span className="risk-flag"><AlertTriangle size={9} />vulnerable</span>
                        )}
                        {riskFlags.slice(0, 1).map((f) => (
                          <span key={f.flag_type} className="risk-flag">
                            <AlertTriangle size={9} />{f.flag_type.replace(/_/g, " ")}
                          </span>
                        ))}
                        {riskFlags.length === 0 && !c.is_hardship_related && !c.is_vulnerable_customer && (
                          <span className="text-xs" style={{ color: "var(--text-muted)" }}>—</span>
                        )}
                      </div>
                    </td>
                    <td>
                      <span className="text-xs font-mono" style={{ color: "var(--text-secondary)" }}>
                        {c.customer_ref ?? <span style={{ color: "var(--text-muted)" }}>—</span>}
                      </span>
                    </td>
                    <td>
                      <div className="flex items-center gap-1.5">
                        <Clock size={11} style={{ color: "var(--text-muted)" }} />
                        <span className="font-mono text-xs" style={{ color: "var(--text-muted)" }}>
                          {formatDate(c.created_at)}
                        </span>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {cases.length === 0 && (
                <tr>
                  <td colSpan={8} className="text-center py-10 text-sm" style={{ color: "var(--text-muted)" }}>
                    No cases found
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        )}
      </div>

      {/* Pagination */}
      <div className="flex items-center justify-between px-1">
        <p className="text-xs" style={{ color: "var(--text-muted)" }}>
          {isLoading ? "—" : `Showing ${(page - 1) * PAGE_SIZE + 1}–${Math.min(page * PAGE_SIZE, total)} of ${total} cases`}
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
    </div>
  );
}
