"use client";

import { AlertTriangle, CheckCircle2, Database, KeyRound, Server, Settings } from "lucide-react";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const REQUIRED_SETTINGS = [
  {
    label: "AI provider key",
    value: "OPENAI_API_KEY",
    description: "Required for embeddings, retrieval, case classification, draft generation, and workflow execution.",
    required: true,
  },
  {
    label: "Database",
    value: "DATABASE_URL",
    description: "PostgreSQL with pgvector enabled.",
    required: true,
  },
  {
    label: "Queue and cache",
    value: "REDIS_URL",
    description: "Used by Celery workers and API caching.",
    required: true,
  },
  {
    label: "Object storage",
    value: "S3_BUCKET_DOCUMENTS / S3_BUCKET_ATTACHMENTS",
    description: "Stores uploaded complaint evidence and knowledge-base source documents.",
    required: true,
  },
  {
    label: "Allowed origins",
    value: "ALLOWED_ORIGINS",
    description: "Must include the production web domain before deployment.",
    required: true,
  },
  {
    label: "JWT signing secret",
    value: "SECRET_KEY",
    description: "Use a strong secret from AWS Secrets Manager in non-local environments.",
    required: true,
  },
];

const RUNTIME_CHECKS = [
  "API health and readiness endpoints",
  "Postgres migrations",
  "Redis worker queue",
  "Document upload storage",
  "OpenAI embeddings and workflow execution",
  "Frontend route rendering",
  "Audit log visibility",
];

export default function SettingsPage() {
  return (
    <div className="space-y-5 animate-fade-in">
      <div>
        <h1 className="font-display text-3xl font-light">Settings</h1>
        <p className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>
          Runtime configuration and deployment readiness for this tenant.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="card px-4 py-4 flex items-start gap-3">
          <div className="w-9 h-9 rounded-md flex items-center justify-center shrink-0"
               style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)" }}>
            <Server size={16} style={{ color: "var(--status-open)" }} />
          </div>
          <div className="min-w-0">
            <p className="data-label mb-1">Frontend API URL</p>
            <p className="font-mono text-xs break-all" style={{ color: "var(--text-primary)" }}>
              {API_URL}
            </p>
          </div>
        </div>

        <div className="card px-4 py-4 flex items-start gap-3">
          <div className="w-9 h-9 rounded-md flex items-center justify-center shrink-0"
               style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)" }}>
            <KeyRound size={16} style={{ color: "var(--status-review)" }} />
          </div>
          <div>
            <p className="data-label mb-1">Authentication</p>
            <p className="text-sm" style={{ color: "var(--text-primary)" }}>Development token</p>
            <p className="text-xs mt-1" style={{ color: "var(--text-muted)" }}>
              Replace with production auth before public launch.
            </p>
          </div>
        </div>

        <div className="card px-4 py-4 flex items-start gap-3">
          <div className="w-9 h-9 rounded-md flex items-center justify-center shrink-0"
               style={{ background: "var(--bg-elevated)", border: "1px solid var(--border)" }}>
            <Database size={16} style={{ color: "var(--status-resolved)" }} />
          </div>
          <div>
            <p className="data-label mb-1">Environment</p>
            <p className="text-sm" style={{ color: "var(--text-primary)" }}>Configured by deployment secrets</p>
            <p className="text-xs mt-1" style={{ color: "var(--text-muted)" }}>
              Sensitive values are intentionally not editable in the browser.
            </p>
          </div>
        </div>
      </div>

      <section>
        <div className="flex items-center gap-2 mb-3">
          <Settings size={15} style={{ color: "var(--gold)" }} />
          <h2 className="font-display text-xl font-light">Required Configuration</h2>
        </div>

        <div className="card overflow-hidden">
          <table className="data-table">
            <thead>
              <tr>
                <th>Setting</th>
                <th>Environment variable</th>
                <th>Purpose</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {REQUIRED_SETTINGS.map((setting) => (
                <tr key={setting.value}>
                  <td className="font-medium" style={{ color: "var(--text-primary)" }}>{setting.label}</td>
                  <td>
                    <span className="font-mono text-xs" style={{ color: "var(--text-secondary)" }}>
                      {setting.value}
                    </span>
                  </td>
                  <td className="text-xs" style={{ color: "var(--text-muted)" }}>{setting.description}</td>
                  <td>
                    <span className={setting.required ? "badge badge-review" : "badge badge-resolved"}>
                      {setting.required ? "Required" : "Optional"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="card p-4">
          <div className="flex items-center gap-2 mb-3">
            <CheckCircle2 size={15} style={{ color: "var(--status-resolved)" }} />
            <h2 className="font-display text-xl font-light">Smoke Checks</h2>
          </div>
          <div className="space-y-2">
            {RUNTIME_CHECKS.map((item) => (
              <div key={item} className="flex items-center gap-2 text-sm" style={{ color: "var(--text-secondary)" }}>
                <CheckCircle2 size={13} style={{ color: "var(--status-resolved)" }} />
                <span>{item}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="card p-4">
          <div className="flex items-center gap-2 mb-3">
            <AlertTriangle size={15} style={{ color: "var(--status-review)" }} />
            <h2 className="font-display text-xl font-light">Production Notes</h2>
          </div>
          <p className="text-sm leading-relaxed" style={{ color: "var(--text-secondary)" }}>
            This screen is a deployment checklist, not a secret editor. Production values should be managed in
            AWS Secrets Manager or the deployment platform, then injected into the API, worker, and web services.
          </p>
        </div>
      </section>
    </div>
  );
}
