"use client";

import {
  FolderOpen, ClipboardCheck, AlertTriangle, CheckCircle2,
  TrendingUp, Clock, ArrowRight, Activity, Loader2,
} from "lucide-react";
import Link from "next/link";
import { useCases } from "@/lib/api";
import type { Case } from "@/lib/api";

const STATUS_COLORS: Record<string, string> = {
  open:            "badge-open",
  in_triage:       "badge-review",
  awaiting_review: "badge-review",
  escalated:       "badge-escalated",
  resolved:        "badge-resolved",
  closed:          "badge-pending",
};
const STATUS_LABELS: Record<string, string> = {
  open:            "Open",
  in_triage:       "In Triage",
  awaiting_review: "Awaiting Review",
  escalated:       "Escalated",
  resolved:        "Resolved",
};
const PRIORITY_COLORS: Record<string, string> = {
  low: "badge-pending", medium: "badge-open", high: "badge-high", critical: "badge-critical",
};

function formatRelative(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60_000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs} hr ago`;
  return `${Math.floor(hrs / 24)} days ago`;
}

function formatProductArea(s: string): string {
  return s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export default function DashboardPage() {
  // Parallel queries for stat tiles
  const allCases    = useCases({ page: 1, page_size: 1 });
  const openCases   = useCases({ status: "open", page: 1, page_size: 1 });
  const reviewCases = useCases({ status: "awaiting_review", page: 1, page_size: 1 });
  const recentCases = useCases({ page: 1, page_size: 8 });

  const highRiskCount = recentCases.data?.items.filter((c) =>
    c.priority === "critical" || c.priority === "high"
  ).length ?? 0;

  const resolvedCount = recentCases.data?.items.filter((c) =>
    c.status === "resolved"
  ).length ?? 0;

  const STATS = [
    {
      label: "Open Cases",
      value: openCases.isLoading ? "—" : String(openCases.data?.total ?? 0),
      delta: "Active complaints",
      deltaPositive: false,
      icon: FolderOpen,
      iconColor: "var(--status-open)",
      iconBg: "rgba(59,130,246,0.1)",
    },
    {
      label: "Pending Review",
      value: reviewCases.isLoading ? "—" : String(reviewCases.data?.total ?? 0),
      delta: "Awaiting reviewer action",
      deltaPositive: false,
      icon: ClipboardCheck,
      iconColor: "var(--status-review)",
      iconBg: "rgba(245,158,11,0.1)",
    },
    {
      label: "High Risk",
      value: recentCases.isLoading ? "—" : String(highRiskCount),
      delta: "High + critical priority",
      deltaPositive: false,
      icon: AlertTriangle,
      iconColor: "var(--status-high)",
      iconBg: "rgba(239,68,68,0.1)",
    },
    {
      label: "Total Cases",
      value: allCases.isLoading ? "—" : String(allCases.data?.total ?? 0),
      delta: "All time this tenant",
      deltaPositive: true,
      icon: CheckCircle2,
      iconColor: "var(--status-resolved)",
      iconBg: "rgba(16,185,129,0.1)",
    },
  ];

  return (
    <div className="space-y-6 animate-fade-in">
      {/* ── Page header ───────────────────────────────────────────────────────── */}
      <div className="flex items-start justify-between">
        <div>
          <h1 className="font-display text-3xl font-light" style={{ color: "var(--text-primary)" }}>
            Operations Dashboard
          </h1>
          <p className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>
            Sydney · AEST ·{" "}
            {new Date().toLocaleDateString("en-AU", {
              weekday: "long", year: "numeric", month: "long", day: "numeric",
            })}
          </p>
        </div>
        <Link href="/cases/new" className="btn-primary">
          <FolderOpen size={14} />
          New Case
        </Link>
      </div>

      {/* ── Stat tiles ────────────────────────────────────────────────────────── */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 stagger-children">
        {STATS.map((stat) => {
          const Icon = stat.icon;
          return (
            <div key={stat.label} className="stat-tile animate-slide-up">
              <div className="flex items-center justify-between">
                <span className="data-label">{stat.label}</span>
                <div
                  className="flex items-center justify-center w-8 h-8 rounded-md"
                  style={{ background: stat.iconBg }}
                >
                  <Icon size={16} style={{ color: stat.iconColor }} />
                </div>
              </div>
              <div>
                <span
                  className="font-display text-4xl font-light"
                  style={{ color: "var(--text-primary)", letterSpacing: "-0.02em" }}
                >
                  {stat.value}
                </span>
              </div>
              <div className="flex items-center gap-1.5">
                <TrendingUp size={11} style={{ color: stat.deltaPositive ? "var(--status-resolved)" : "var(--text-muted)" }} />
                <span className="text-xs font-mono" style={{ color: stat.deltaPositive ? "var(--status-resolved)" : "var(--text-muted)" }}>
                  {stat.delta}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* ── Main content grid ──────────────────────────────────────────────────── */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        {/* Recent Cases — 2/3 */}
        <div className="card xl:col-span-2">
          <div className="flex items-center justify-between px-5 py-4 border-b"
               style={{ borderColor: "var(--border)" }}>
            <div className="flex items-center gap-3">
              <FolderOpen size={15} style={{ color: "var(--gold)" }} />
              <span className="font-medium text-sm" style={{ color: "var(--text-primary)" }}>
                Recent Cases
              </span>
            </div>
            <Link href="/cases" className="flex items-center gap-1 text-xs transition-colors hover:text-[var(--gold)]"
                  style={{ color: "var(--text-muted)" }}>
              View all <ArrowRight size={12} />
            </Link>
          </div>

          {recentCases.isLoading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 size={20} className="animate-spin" style={{ color: "var(--text-muted)" }} />
            </div>
          ) : recentCases.isError ? (
            <div className="px-5 py-6 text-sm text-center" style={{ color: "var(--status-high)" }}>
              Failed to load cases — API unreachable
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Case ID</th>
                    <th>Product</th>
                    <th>Status</th>
                    <th>Priority</th>
                    <th>Risk</th>
                    <th>When</th>
                  </tr>
                </thead>
                <tbody>
                  {(recentCases.data?.items ?? []).map((c: Case) => {
                    const riskFlags = c.classification?.risk_flags ?? [];
                    return (
                      <tr key={c.case_id} className="cursor-pointer">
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
                          <span className={`badge ${STATUS_COLORS[c.status] ?? "badge-pending"}`}>
                            {STATUS_LABELS[c.status] ?? c.status}
                          </span>
                        </td>
                        <td>
                          <span className={`badge ${PRIORITY_COLORS[c.priority] ?? "badge-pending"}`}>
                            {c.priority}
                          </span>
                        </td>
                        <td>
                          {riskFlags.length > 0 ? (
                            <div className="flex flex-wrap gap-1">
                              {riskFlags.slice(0, 2).map((f) => (
                                <span key={f.flag_type} className="risk-flag">
                                  {f.flag_type.replace(/_/g, " ")}
                                </span>
                              ))}
                            </div>
                          ) : (
                            <span className="text-xs" style={{ color: "var(--text-muted)" }}>—</span>
                          )}
                        </td>
                        <td>
                          <div className="flex items-center gap-1.5">
                            <Clock size={11} style={{ color: "var(--text-muted)" }} />
                            <span className="text-xs font-mono" style={{ color: "var(--text-muted)" }}>
                              {formatRelative(c.created_at)}
                            </span>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {(recentCases.data?.items ?? []).length === 0 && (
                <div className="py-10 text-center text-sm" style={{ color: "var(--text-muted)" }}>
                  No cases yet — run the seed script to add sample data
                </div>
              )}
            </div>
          )}
        </div>

        {/* Activity feed — 1/3 */}
        <div className="card">
          <div className="flex items-center gap-3 px-5 py-4 border-b"
               style={{ borderColor: "var(--border)" }}>
            <Activity size={15} style={{ color: "var(--gold)" }} />
            <span className="font-medium text-sm" style={{ color: "var(--text-primary)" }}>
              Case Events Feed
            </span>
          </div>
          {recentCases.isLoading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 size={20} className="animate-spin" style={{ color: "var(--text-muted)" }} />
            </div>
          ) : (
            <div className="divide-y" style={{ borderColor: "var(--border)" }}>
              {(recentCases.data?.items ?? []).slice(0, 6).map((c: Case) => {
                const isHigh = c.priority === "critical" || c.priority === "high";
                const iconClass = isHigh
                  ? "bg-red-500/20 text-red-400"
                  : c.status === "awaiting_review"
                  ? "bg-amber-500/20 text-amber-400"
                  : "bg-blue-500/20 text-blue-400";
                return (
                  <div key={c.case_id} className="flex gap-3 px-5 py-3.5">
                    <div className="mt-0.5 shrink-0">
                      <span className={`inline-flex items-center justify-center w-6 h-6 rounded-full text-xs font-mono ${iconClass}`}>
                        {c.priority[0].toUpperCase()}
                      </span>
                    </div>
                    <div className="min-w-0">
                      <p className="text-xs font-medium" style={{ color: "var(--text-primary)" }}>
                        {STATUS_LABELS[c.status] ?? c.status} — {formatProductArea(c.product_area)}
                      </p>
                      <p className="text-xs mt-0.5 truncate font-mono" style={{ color: "var(--text-muted)" }}>
                        {c.case_id.slice(0, 12)}… · {formatRelative(c.created_at)}
                      </p>
                    </div>
                  </div>
                );
              })}
              {(recentCases.data?.items ?? []).length === 0 && (
                <div className="px-5 py-8 text-center text-xs" style={{ color: "var(--text-muted)" }}>
                  No recent activity
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* ── Metrics row ────────────────────────────────────────────────────────── */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {[
          {
            label: "Total Cases",
            value: allCases.data?.total != null ? String(allCases.data.total) : "—",
            sub: "All tenants combined",
            color: "var(--status-open)",
          },
          {
            label: "Open + In Triage",
            value: openCases.data?.total != null ? String(openCases.data.total) : "—",
            sub: "Requiring action",
            color: "var(--status-review)",
          },
          {
            label: "Awaiting Review",
            value: reviewCases.data?.total != null ? String(reviewCases.data.total) : "—",
            sub: "Pending reviewer decision",
            color: "var(--gold)",
          },
        ].map((m) => (
          <div key={m.label} className="card px-5 py-4 flex items-center gap-4">
            <div className="flex-1">
              <p className="data-label">{m.label}</p>
              <p className="font-display text-2xl font-light mt-1" style={{ color: m.color }}>
                {m.value}
              </p>
              <p className="text-xs mt-0.5" style={{ color: "var(--text-muted)" }}>{m.sub}</p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
