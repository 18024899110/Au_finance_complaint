"use client";

import {
  ArrowLeft, AlertTriangle, CheckCircle2, Clock, FileText,
  BookOpen, Zap, Shield, GitBranch, User,
  ExternalLink, Loader2, RefreshCw,
} from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import {
  useCase, useCaseEvents, useCaseRuns, useCitations,
  useTriggerWorkflow, useWorkflowSteps,
  type Case, type CaseEvent, type WorkflowRun, type WorkflowStep, type Citation,
} from "@/lib/api";

// 鈹€鈹€ Display helpers 鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€

const STATUS_BADGE: Record<string, string> = {
  open: "badge-open", in_triage: "badge-review", awaiting_review: "badge-review",
  escalated: "badge-escalated", resolved: "badge-resolved",
};
const STATUS_LABEL: Record<string, string> = {
  open: "Open", in_triage: "In Triage", awaiting_review: "Awaiting Review",
  escalated: "Escalated", resolved: "Resolved",
};
const PRIORITY_BADGE: Record<string, string> = {
  low: "badge-pending", medium: "badge-open", high: "badge-high", critical: "badge-critical",
};
const EVENT_COLORS: Record<string, string> = {
  "case.created":       "bg-blue-500/20 text-blue-400",
  "case.updated":       "bg-blue-500/20 text-blue-400",
  "workflow.triggered": "bg-amber-500/20 text-amber-400",
  "review.approve":     "bg-green-500/20 text-green-400",
  "review.reject":      "bg-red-500/20 text-red-400",
  "review.escalate":    "bg-purple-500/20 text-purple-400",
};
const RUN_STATUS_COLORS: Record<string, string> = {
  queued:          "badge-pending",
  running:         "badge-review",
  awaiting_review: "badge-review",
  completed:       "badge-resolved",
  failed:          "badge-high",
  cancelled:       "badge-pending",
};

const WORKFLOW_NODE_ORDER = [
  "load_case",
  "redact_pii",
  "classify_case",
  "plan_retrieval",
  "retrieve_evidence",
  "rerank_evidence",
  "analyse_complaint",
  "generate_draft",
  "verify_citations",
  "check_risk",
  "create_review_task",
  "finalise",
];

function formatDate(iso: string) {
  return new Date(iso).toLocaleString("en-AU", {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

function formatProductArea(s: string) {
  return s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatNodeName(node: string) {
  return node.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function getRunAgeMinutes(run: WorkflowRun) {
  const start = run.started_at ?? run.completed_at;
  if (!start) return 0;
  return Math.max(0, (Date.now() - new Date(start).getTime()) / 60_000);
}

function getWorkflowProgress(run: WorkflowRun, steps: WorkflowStep[]) {
  if (run.status === "completed") return 100;

  const completed = steps.filter((s) => s.status === "completed").length;
  const progressFromSteps = Math.round((completed / WORKFLOW_NODE_ORDER.length) * 100);

  if (run.status === "failed" || run.status === "cancelled") {
    return Math.max(5, progressFromSteps);
  }

  const currentNodeIndex = run.current_node ? WORKFLOW_NODE_ORDER.indexOf(run.current_node) : -1;
  const progressFromNode = currentNodeIndex >= 0
    ? Math.round((currentNodeIndex / WORKFLOW_NODE_ORDER.length) * 100)
    : 0;

  if (run.status === "queued") return 3;
  return Math.min(96, Math.max(steps.some((s) => s.status === "running") ? 8 : 5, progressFromSteps, progressFromNode));
}

function getExpectedStepCount(run: WorkflowRun, steps: WorkflowStep[]) {
  if (run.status === "completed" && steps.length > 0) {
    return steps.length;
  }
  return WORKFLOW_NODE_ORDER.length;
}

function getRunHealth(run: WorkflowRun, steps: WorkflowStep[]) {
  if (run.status === "failed") return { label: "Failed", tone: "var(--status-high)" };
  if (run.status === "cancelled") return { label: "Cancelled", tone: "var(--text-muted)" };
  if (run.status === "completed") return { label: "Completed", tone: "var(--status-resolved)" };
  if (run.status === "awaiting_review") return { label: "Waiting for review", tone: "var(--status-review)" };

  const ageMinutes = getRunAgeMinutes(run);
  const runningStep = steps.find((s) => s.status === "running");
  const runningStepAge = runningStep?.started_at
    ? Math.max(0, (Date.now() - new Date(runningStep.started_at).getTime()) / 60_000)
    : 0;

  if (run.status === "queued" && ageMinutes > 2) {
    return { label: "Possibly stuck in queue", tone: "var(--status-high)" };
  }
  if (run.status === "running" && (ageMinutes > 8 || runningStepAge > 5)) {
    return { label: "Possibly stuck", tone: "var(--status-high)" };
  }
  return { label: run.status === "queued" ? "Queued" : "Running", tone: "var(--status-review)" };
}

function WorkflowRunCard({ run }: { run: WorkflowRun }) {
  const isActive = ["queued", "running", "awaiting_review"].includes(run.status);
  const { data: steps = [], isLoading: stepsLoading } = useWorkflowSteps(run.run_id, isActive);
  const progress = getWorkflowProgress(run, steps);
  const health = getRunHealth(run, steps);
  const activeStep = steps.find((s) => s.status === "running");
  const failedStep = steps.find((s) => s.status === "failed");
  const completedCount = steps.filter((s) => s.status === "completed").length;
  const expectedStepCount = getExpectedStepCount(run, steps);
  const shownNode = activeStep?.node_name ?? run.current_node;

  return (
    <div
      className="rounded-md p-3 space-y-3"
      style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)" }}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="font-mono text-xs" style={{ color: "var(--text-muted)", fontSize: "10px" }}>
          {run.run_id.slice(0, 12)}...
        </span>
        <span className={`badge ${RUN_STATUS_COLORS[run.status] ?? "badge-pending"}`} style={{ fontSize: "10px" }}>
          {run.status}
        </span>
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <p className="text-xs" style={{ color: health.tone }}>{health.label}</p>
          <p className="font-mono text-xs" style={{ color: "var(--text-muted)", fontSize: "10px" }}>{progress}%</p>
        </div>
        <div className="h-2 rounded-full overflow-hidden" style={{ background: "rgba(148,163,184,0.16)" }}>
          <div
            className="h-full rounded-full transition-all duration-500"
            style={{
              width: `${progress}%`,
              background: run.status === "failed"
                ? "var(--status-high)"
                : run.status === "completed"
                  ? "var(--status-resolved)"
                  : "var(--gold)",
            }}
          />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2 text-xs">
        <div>
          <p className="data-label mb-1">Current Node</p>
          <p className="font-mono" style={{ color: "var(--text-secondary)", fontSize: "11px" }}>
            {shownNode ? formatNodeName(shownNode) : "Not started"}
          </p>
        </div>
        <div>
          <p className="data-label mb-1">Steps</p>
          <p className="font-mono" style={{ color: "var(--text-secondary)", fontSize: "11px" }}>
            {stepsLoading ? "Loading..." : `${completedCount}/${expectedStepCount}`}
          </p>
        </div>
      </div>

      {steps.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {steps.map((step) => (
            <span
              key={step.step_id}
              className={`badge ${
                step.status === "completed"
                  ? "badge-resolved"
                  : step.status === "failed"
                    ? "badge-high"
                    : step.status === "running"
                      ? "badge-review"
                      : "badge-pending"
              }`}
              style={{ fontSize: "9px" }}
              title={step.error ?? step.node_name}
            >
              {formatNodeName(step.node_name)}
            </span>
          ))}
        </div>
      )}

      {(run.error_message || failedStep?.error) && (
        <p className="text-xs" style={{ color: "var(--status-high)" }}>
          {(failedStep?.error ?? run.error_message ?? "").slice(0, 160)}
        </p>
      )}

      {run.langsmith_trace_url && (
        <a
          href={run.langsmith_trace_url}
          target="_blank"
          rel="noreferrer"
          className="flex items-center gap-1 text-xs transition-colors hover:text-[var(--gold)]"
          style={{ color: "var(--text-muted)" }}
        >
          <ExternalLink size={10} /> LangSmith trace
        </a>
      )}

      <div className="flex gap-2 flex-wrap">
        {run.risk_flags.map((f) => (
          <span key={f} className="risk-flag">{f.replace(/_/g, " ")}</span>
        ))}
      </div>
      <p className="text-xs" style={{ color: "var(--text-muted)", fontSize: "10px" }}>
        Triggered {run.started_at ? formatDate(run.started_at) : "queued"}
      </p>
    </div>
  );
}

// 鈹€鈹€ Page 鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€

export default function CaseDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [reviewComment, setReviewComment] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);

  const { data: caseData, isLoading: caseLoading, isError: caseError } = useCase(id);
  const { data: events = [], isLoading: eventsLoading } = useCaseEvents(id);
  const { data: runs = [], isLoading: runsLoading } = useCaseRuns(id);
  const { data: citations = [], isLoading: citationsLoading } = useCitations(id);

  const triggerWorkflow = useTriggerWorkflow(id);

  const latestRun: WorkflowRun | undefined = runs[0];
  const draftResponse = latestRun?.state_snapshot?.["draft_response"] as string | undefined;

  const handleTriggerWorkflow = () => {
    setActionError(null);
    triggerWorkflow.mutate(undefined, {
      onError: (e) => setActionError(e.message),
    });
  };

  if (caseLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 size={24} className="animate-spin" style={{ color: "var(--text-muted)" }} />
      </div>
    );
  }

  if (caseError || !caseData) {
    return (
      <div className="text-center py-20">
        <p className="text-sm" style={{ color: "var(--status-high)" }}>Case not found or API unreachable</p>
        <Link href="/cases" className="btn-secondary mt-4 text-xs">鈫?Back to Cases</Link>
      </div>
    );
  }

  const c: Case = caseData;
  const riskFlags = c.classification?.risk_flags ?? [];
  const isHardship = c.is_hardship_related;
  const isVulnerable = c.is_vulnerable_customer;

  return (
    <div className="space-y-5 animate-fade-in">
      {/* 鈹€鈹€ Breadcrumb + Header 鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€ */}
      <div>
        <Link
          href="/cases"
          className="flex items-center gap-1.5 text-xs mb-3 transition-colors hover:text-[var(--gold)]"
          style={{ color: "var(--text-muted)" }}
        >
          <ArrowLeft size={12} /> Back to Cases
        </Link>
        <div className="flex items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-3 flex-wrap">
              <h1 className="font-display text-3xl font-light font-mono" style={{ fontSize: "1.6rem" }}>
                {c.case_id.slice(0, 8)}鈥?              </h1>
              <span className={`badge ${STATUS_BADGE[c.status] ?? "badge-pending"}`}>
                {STATUS_LABEL[c.status] ?? c.status}
              </span>
              <span className={`badge ${PRIORITY_BADGE[c.priority] ?? "badge-pending"}`}>
                {c.priority} priority
              </span>
              {isHardship && (
                <span className="risk-flag"><AlertTriangle size={10} />hardship</span>
              )}
              {isVulnerable && (
                <span className="risk-flag"><AlertTriangle size={10} />vulnerable customer</span>
              )}
              {riskFlags.map((f) => (
                <span key={f.flag_type} className="risk-flag">
                  <AlertTriangle size={10} />{f.flag_type.replace(/_/g, " ")}
                </span>
              ))}
            </div>
            <p className="mt-1.5 text-sm" style={{ color: "var(--text-secondary)" }}>
              {formatProductArea(c.product_area)} 路 {c.complaint_channel} 路{" "}
              {c.customer_ref ? `Customer ${c.customer_ref}` : "No customer ref"}
            </p>
          </div>
          <div className="flex gap-2 shrink-0">
            <button
              onClick={handleTriggerWorkflow}
              disabled={triggerWorkflow.isPending}
              className="btn-secondary text-xs h-8 px-3"
            >
              {triggerWorkflow.isPending ? (
                <Loader2 size={12} className="animate-spin" />
              ) : (
                <Zap size={12} />
              )}
              {triggerWorkflow.isPending ? "Starting..." : "Run Workflow"}
            </button>
            <Link href="/review" className="btn-primary text-xs h-8 px-3 flex items-center gap-1.5">
              <CheckCircle2 size={12} /> Review Queue
            </Link>
          </div>
        </div>
        {actionError && (
          <p className="mt-2 text-xs px-3 py-2 rounded-md" style={{ background: "rgba(239,68,68,0.1)", color: "var(--status-high)" }}>
            {actionError}
          </p>
        )}
        {triggerWorkflow.isSuccess && (
          <p className="mt-2 text-xs px-3 py-2 rounded-md" style={{ background: "rgba(16,185,129,0.08)", color: "var(--status-resolved)" }}>
            Workflow queued 鈥?run ID: {triggerWorkflow.data?.run_id?.slice(0, 8)}鈥?          </p>
        )}
      </div>

      {/* 鈹€鈹€ 3-column layout 鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€ */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">

        {/* Left: Complaint + Classification + Timeline */}
        <div className="space-y-5">
          {/* Complaint text */}
          <div className="card">
            <div className="flex items-center gap-2.5 px-4 py-3 border-b" style={{ borderColor: "var(--border)" }}>
              <FileText size={14} style={{ color: "var(--gold)" }} />
              <span className="text-sm font-medium">Complaint Text</span>
            </div>
            <div className="p-4">
              <div className="flex items-center gap-2 mb-3">
                <span className="badge badge-review text-xs">Original 鈥?PII not yet redacted</span>
              </div>
              <p
                className="text-sm leading-relaxed"
                style={{ color: "var(--text-secondary)", fontFamily: "var(--font-mono)", fontSize: "12px" }}
              >
                {c.complaint_text}
              </p>
            </div>
          </div>

          {/* AI Classification */}
          <div className="card">
            <div className="flex items-center gap-2.5 px-4 py-3 border-b" style={{ borderColor: "var(--border)" }}>
              <GitBranch size={14} style={{ color: "var(--gold)" }} />
              <span className="text-sm font-medium">AI Classification</span>
            </div>
            <div className="p-4 space-y-3">
              {c.classification ? (
                <>
                  {[
                    { label: "Category", value: c.classification.category },
                    { label: "Product Area", value: formatProductArea(c.classification.product_area) },
                    { label: "Confidence", value: `${(c.classification.confidence * 100).toFixed(1)}%` },
                    { label: "Risk Score", value: c.classification.risk_score.toFixed(2) },
                    { label: "Review Required", value: c.classification.requires_review ? "Yes" : "No" },
                  ].map(({ label, value }) => (
                    <div key={label} className="flex justify-between items-start gap-2">
                      <span className="data-label text-xs">{label}</span>
                      <span className="data-value text-xs text-right">{value}</span>
                    </div>
                  ))}
                  {riskFlags.length > 0 && (
                    <div className="mt-2 pt-3 border-t" style={{ borderColor: "var(--border)" }}>
                      <p className="data-label mb-2">Risk Flags</p>
                      <div className="flex flex-wrap gap-1">
                        {riskFlags.map((f) => (
                          <span key={f.flag_type} className="risk-flag">
                            <AlertTriangle size={9} />
                            {f.description ?? f.flag_type.replace(/_/g, " ")}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              ) : (
                <div className="text-center py-4">
                  <p className="text-xs" style={{ color: "var(--text-muted)" }}>
                    No classification yet 鈥?trigger the AI workflow to analyse this case
                  </p>
                </div>
              )}
            </div>
          </div>

          {/* Event Timeline */}
          <div className="card">
            <div className="flex items-center gap-2.5 px-4 py-3 border-b" style={{ borderColor: "var(--border)" }}>
              <Clock size={14} style={{ color: "var(--gold)" }} />
              <span className="text-sm font-medium">Event Timeline</span>
            </div>
            <div className="p-4">
              {eventsLoading ? (
                <div className="flex justify-center py-6">
                  <Loader2 size={16} className="animate-spin" style={{ color: "var(--text-muted)" }} />
                </div>
              ) : (
                <div className="relative space-y-4">
                  {events.map((e: CaseEvent, i: number) => (
                    <div key={e.event_id} className="flex gap-3">
                      <div className="flex flex-col items-center">
                        <div className={`w-6 h-6 rounded-full flex items-center justify-center text-xs shrink-0 ${EVENT_COLORS[e.event_type] ?? "bg-gray-500/20 text-gray-400"}`}>
                          {i + 1}
                        </div>
                        {i < events.length - 1 && (
                          <div className="w-px flex-1 mt-1" style={{ background: "var(--border)" }} />
                        )}
                      </div>
                      <div className="pb-4 min-w-0">
                        <div className="flex items-center gap-2">
                          <p className="text-xs font-medium" style={{ color: "var(--text-primary)" }}>
                            {e.event_type}
                          </p>
                          <span className="font-mono" style={{ color: "var(--text-muted)", fontSize: "10px" }}>
                            {formatDate(e.occurred_at)}
                          </span>
                        </div>
                        <p className="text-xs mt-0.5 truncate" style={{ color: "var(--text-muted)" }}>
                          {JSON.stringify(e.payload).slice(0, 80)}
                        </p>
                      </div>
                    </div>
                  ))}
                  {events.length === 0 && (
                    <p className="text-xs text-center" style={{ color: "var(--text-muted)" }}>No events yet</p>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Centre: Workflow Runs + Evidence placeholder */}
        <div className="space-y-5">
          <div className="card">
            <div className="flex items-center justify-between px-4 py-3 border-b" style={{ borderColor: "var(--border)" }}>
              <div className="flex items-center gap-2.5">
                <BookOpen size={14} style={{ color: "var(--gold)" }} />
                <span className="text-sm font-medium">Workflow Runs</span>
              </div>
              {runs.length > 0 && (
                <span className="badge badge-pending" style={{ fontSize: "10px" }}>
                  {runs.length} run{runs.length !== 1 ? "s" : ""}
                </span>
              )}
            </div>
            <div className="p-3 space-y-2">
              {runsLoading ? (
                <div className="flex justify-center py-6">
                  <Loader2 size={16} className="animate-spin" style={{ color: "var(--text-muted)" }} />
                </div>
              ) : runs.length === 0 ? (
                <div className="text-center py-8">
                  <RefreshCw size={20} className="mx-auto mb-2" style={{ color: "var(--text-muted)" }} />
                  <p className="text-xs" style={{ color: "var(--text-muted)" }}>
                    No workflow runs yet 鈥?click &ldquo;Run Workflow&rdquo; to start AI analysis
                  </p>
                </div>
              ) : (
                runs.map((run: WorkflowRun) => (
                  <WorkflowRunCard key={run.run_id} run={run} />
                ))
              )}
            </div>
          </div>

          {/* Evidence / Citations panel */}
          <div className="card">
            <div className="flex items-center justify-between px-4 py-3 border-b" style={{ borderColor: "var(--border)" }}>
              <div className="flex items-center gap-2.5">
                <BookOpen size={14} style={{ color: "var(--gold)" }} />
                <span className="text-sm font-medium">Evidence Citations</span>
              </div>
              {citations.length > 0 && (
                <span className="badge badge-pending" style={{ fontSize: "10px" }}>
                  {citations.length} citation{citations.length !== 1 ? "s" : ""}
                </span>
              )}
            </div>
            <div className="p-3 space-y-2">
              {citationsLoading ? (
                <div className="flex justify-center py-6">
                  <Loader2 size={16} className="animate-spin" style={{ color: "var(--text-muted)" }} />
                </div>
              ) : citations.length === 0 ? (
                <div className="text-center py-8">
                  <BookOpen size={20} className="mx-auto mb-2" style={{ color: "var(--text-muted)" }} />
                  <p className="text-xs" style={{ color: "var(--text-muted)" }}>
                    Citations appear here after the workflow completes the evidence retrieval step
                  </p>
                </div>
              ) : (
                citations.map((c: Citation) => (
                  <div
                    key={c.citation_id}
                    className="rounded-md p-3 space-y-1.5"
                    style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)" }}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-xs font-medium leading-snug" style={{ color: "var(--text-primary)" }}>
                        {c.source_document_title}
                        {c.source_section && (
                          <span className="font-normal" style={{ color: "var(--text-muted)" }}>
                            {" "}搂 {c.source_section}
                          </span>
                        )}
                      </p>
                      <span
                        className={`badge shrink-0 ${
                          c.verified
                            ? c.support_type === "direct" ? "badge-resolved"
                            : c.support_type === "partial" ? "badge-open"
                            : "badge-pending"
                            : "badge-high"
                        }`}
                        style={{ fontSize: "9px" }}
                      >
                        {c.support_type}
                      </span>
                    </div>
                    <p
                      className="text-xs leading-relaxed line-clamp-3"
                      style={{ color: "var(--text-secondary)", fontFamily: "var(--font-mono)", fontSize: "11px" }}
                    >
                      {c.claim_text}
                    </p>
                    <p className="text-xs" style={{ color: c.verified ? "var(--status-resolved)" : "var(--status-high)", fontSize: "10px" }}>
                      {c.verified ? "鉁?Verified" : "鉁?Unverified"}
                    </p>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* AI Draft Response */}
          <div className="card">
            <div className="flex items-center gap-2.5 px-4 py-3 border-b" style={{ borderColor: "var(--border)" }}>
              <FileText size={14} style={{ color: "var(--gold)" }} />
              <span className="text-sm font-medium">AI Draft Response</span>
            </div>
            <div className="p-4">
              {draftResponse ? (
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <span className="badge badge-pending text-xs">AI Generated 鈥?Pending Review</span>
                  </div>
                  <pre
                    className="text-xs leading-relaxed whitespace-pre-wrap break-words rounded-md p-3"
                    style={{
                      color: "var(--text-secondary)",
                      background: "var(--bg-elevated)",
                      border: "1px solid var(--border)",
                      fontFamily: "var(--font-body)",
                      maxHeight: "320px",
                      overflowY: "auto",
                    }}
                  >
                    {draftResponse}
                  </pre>
                </div>
              ) : (
                <div className="text-center py-8">
                  <FileText size={20} className="mx-auto mb-2" style={{ color: "var(--text-muted)" }} />
                  <p className="text-xs" style={{ color: "var(--text-muted)" }}>
                    AI draft response appears here after the workflow completes
                  </p>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Right: Case Metadata + Actions */}
        <div className="space-y-5">
          {/* Case metadata */}
          <div className="card">
            <div className="flex items-center gap-2.5 px-4 py-3 border-b" style={{ borderColor: "var(--border)" }}>
              <Shield size={14} style={{ color: "var(--gold)" }} />
              <span className="text-sm font-medium">Case Details</span>
            </div>
            <div className="p-4 space-y-3">
              {[
                { label: "Product Area", value: formatProductArea(c.product_area) },
                { label: "Channel", value: c.complaint_channel },
                { label: "Priority", value: c.priority },
                { label: "Status", value: STATUS_LABEL[c.status] ?? c.status },
                { label: "Customer Ref", value: c.customer_ref ?? "-" },
                { label: "Hardship", value: c.is_hardship_related ? "Yes" : "No" },
                { label: "Vulnerable Customer", value: c.is_vulnerable_customer ? "Yes" : "No" },
                { label: "Created", value: formatDate(c.created_at) },
                { label: "Last Updated", value: formatDate(c.updated_at) },
              ].map(({ label, value }) => (
                <div key={label} className="flex justify-between items-start gap-2">
                  <span className="data-label text-xs">{label}</span>
                  <span className="data-value text-xs text-right">{value}</span>
                </div>
              ))}
            </div>
          </div>

          {/* Reviewer actions (requires active review task 鈥?Phase 7) */}
          <div className="card">
            <div className="flex items-center gap-2.5 px-4 py-3 border-b" style={{ borderColor: "var(--border)" }}>
              <User size={14} style={{ color: "var(--gold)" }} />
              <span className="text-sm font-medium">Reviewer Actions</span>
            </div>
            <div className="p-4 space-y-3">
              {c.status === "awaiting_review" ? (
                <>
                  <textarea
                    rows={3}
                    placeholder="Add review notes..."
                    className="input w-full text-xs resize-none"
                    style={{ fontFamily: "var(--font-body)" }}
                    value={reviewComment}
                    onChange={(e) => setReviewComment(e.target.value)}
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <Link href={`/review`} className="btn-primary text-xs h-9 justify-center flex items-center gap-1.5">
                      <CheckCircle2 size={13} /> Go to Review
                    </Link>
                    <Link href={`/review`} className="btn-secondary text-xs h-9 justify-center flex items-center gap-1.5 border-red-500/30 text-red-400 hover:bg-red-500/10">
                      Reject
                    </Link>
                    <Link href={`/review`} className="btn-secondary text-xs h-9 justify-center col-span-2 flex items-center gap-1.5">
                      <Zap size={12} /> Request Redraft
                    </Link>
                    <Link href={`/review`} className="btn-secondary text-xs h-9 justify-center col-span-2 flex items-center gap-1.5 border-purple-500/30 text-purple-400">
                      <ExternalLink size={12} /> Escalate to Specialist
                    </Link>
                  </div>
                  <p className="text-xs text-center" style={{ color: "var(--text-muted)" }}>
                    Full action API wired in Phase 7
                  </p>
                </>
              ) : (
                <div className="text-center py-4">
                  <p className="text-xs" style={{ color: "var(--text-muted)" }}>
                    {c.status === "resolved"
                      ? "Case resolved 鈥?no further actions required"
                      : "Case not yet awaiting review"}
                  </p>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

