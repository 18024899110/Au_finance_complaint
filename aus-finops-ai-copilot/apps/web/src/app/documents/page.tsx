"use client";

import {
  BookOpen, Upload, Search, Filter, CheckCircle2,
  Clock, FileText, AlertCircle, Loader2, X,
} from "lucide-react";
import { useState, useRef } from "react";
import { useDocuments, useUploadDocument } from "@/lib/api";
import type { Document } from "@/lib/api";

const STATUS_BADGE: Record<string, string> = {
  indexed:    "badge-resolved",
  processing: "badge-review",
  pending:    "badge-pending",
  failed:     "badge-high",
};
const TYPE_COLORS: Record<string, string> = {
  policy:          "bg-blue-500/10 text-blue-400 border border-blue-500/20",
  product_terms:   "bg-amber-500/10 text-amber-400 border border-amber-500/20",
  historical_case: "bg-green-500/10 text-green-400 border border-green-500/20",
  manual:          "bg-purple-500/10 text-purple-400 border border-purple-500/20",
  template:        "bg-gray-500/10 text-gray-400 border border-gray-500/20",
};
const SENSITIVITY_COLORS: Record<string, string> = {
  internal:     "badge-pending",
  confidential: "badge-review",
  restricted:   "badge-high",
};

const DOC_TYPES = ["policy", "product_terms", "historical_case", "manual", "template"];

function UploadModal({ onClose }: { onClose: () => void }) {
  const [title, setTitle] = useState("");
  const [docType, setDocType] = useState("policy");
  const [productArea, setProductArea] = useState("all");
  const [sensitivity, setSensitivity] = useState("internal");
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const upload = useUploadDocument();

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) { setError("Select a file first"); return; }
    setError(null);
    const fd = new FormData();
    fd.append("file", file);
    fd.append("document_type", docType);
    fd.append("product_area", productArea);
    fd.append("sensitivity", sensitivity);
    if (title) fd.append("title", title);
    upload.mutate(fd, {
      onSuccess: () => onClose(),
      onError: (e) => setError(e.message),
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4"
         style={{ background: "rgba(0,0,0,0.7)" }}>
      <div className="card w-full max-w-md p-5 space-y-4" style={{ background: "var(--bg-card)" }}>
        <div className="flex items-center justify-between">
          <h2 className="font-display text-xl font-light">Upload Document</h2>
          <button onClick={onClose} className="btn-secondary w-7 h-7 p-0 flex items-center justify-center">
            <X size={13} />
          </button>
        </div>
        <form onSubmit={handleSubmit} className="space-y-3">
          <div>
            <label className="data-label block mb-1">File *</label>
            <input
              ref={fileRef}
              type="file"
              accept=".pdf,.docx,.doc,.txt,.md"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="input w-full text-xs"
            />
            {file && <p className="text-xs mt-1 font-mono" style={{ color: "var(--text-muted)" }}>{file.name} ({Math.round(file.size / 1024)} KB)</p>}
          </div>
          <div>
            <label className="data-label block mb-1">Title (optional)</label>
            <input
              type="text"
              className="input w-full text-xs"
              placeholder="e.g. Complaints Handling Policy v4.2"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="data-label block mb-1">Document Type *</label>
              <select className="input w-full text-xs" value={docType} onChange={(e) => setDocType(e.target.value)}>
                {DOC_TYPES.map((t) => <option key={t} value={t}>{t.replace("_", " ")}</option>)}
              </select>
            </div>
            <div>
              <label className="data-label block mb-1">Sensitivity</label>
              <select className="input w-full text-xs" value={sensitivity} onChange={(e) => setSensitivity(e.target.value)}>
                {["internal", "confidential", "restricted"].map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </div>
          </div>
          <div>
            <label className="data-label block mb-1">Product Area</label>
            <input
              type="text"
              className="input w-full text-xs"
              placeholder="e.g. home_loans, credit_cards, all"
              value={productArea}
              onChange={(e) => setProductArea(e.target.value)}
            />
          </div>
          {error && <p className="text-xs px-3 py-2 rounded" style={{ background: "rgba(239,68,68,0.1)", color: "var(--status-high)" }}>{error}</p>}
          <div className="flex gap-2 pt-1">
            <button
              type="submit"
              disabled={upload.isPending || !file}
              className="btn-primary flex-1 text-xs h-9 justify-center"
            >
              {upload.isPending ? <><Loader2 size={12} className="animate-spin" /> Uploading…</> : <><Upload size={12} /> Upload & Ingest</>}
            </button>
            <button type="button" onClick={onClose} className="btn-secondary text-xs h-9 px-4">
              Cancel
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default function DocumentsPage() {
  const [showUpload, setShowUpload] = useState(false);
  const { data, isLoading, isError } = useDocuments({ page: 1, page_size: 50 });
  const docs = data?.items ?? [];
  const totalChunks = docs.reduce((s: number, d: Document) => s + d.chunk_count, 0);

  return (
    <div className="space-y-5 animate-fade-in">
      {showUpload && <UploadModal onClose={() => setShowUpload(false)} />}

      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-display text-3xl font-light">Knowledge Base</h1>
          <p className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>
            {isLoading ? "Loading…" : `${data?.total ?? 0} documents · ${totalChunks.toLocaleString()} indexed chunks`}
          </p>
        </div>
        <button className="btn-primary" onClick={() => setShowUpload(true)}>
          <Upload size={14} /> Upload Document
        </button>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-3 gap-4">
        {[
          { label: "Total Documents", value: isLoading ? "—" : String(data?.total ?? 0), sub: "Across all types" },
          { label: "Indexed Chunks", value: isLoading ? "—" : totalChunks.toLocaleString(), sub: "Vector + keyword indexed" },
          { label: "Active Policies", value: isLoading ? "—" : String(docs.filter((d: Document) => d.document_type === "policy").length), sub: "Complaint handling policies" },
        ].map((s) => (
          <div key={s.label} className="stat-tile">
            <span className="data-label">{s.label}</span>
            <span className="font-display text-3xl font-light" style={{ color: "var(--text-primary)" }}>{s.value}</span>
            <span className="text-xs" style={{ color: "var(--text-muted)" }}>{s.sub}</span>
          </div>
        ))}
      </div>

      {/* Filter bar */}
      <div className="card px-4 py-3 flex items-center gap-3">
        <div className="relative flex-1 min-w-48">
          <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2" style={{ color: "var(--text-muted)" }} />
          <input type="text" placeholder="Search documents…" className="input pl-9 h-8 text-xs w-full" readOnly />
        </div>
        <button className="btn-secondary h-8 text-xs px-3 flex items-center gap-1.5"><Filter size={12} /> Filter</button>
      </div>

      {/* Table */}
      {isLoading ? (
        <div className="card flex items-center justify-center py-16">
          <Loader2 size={22} className="animate-spin" style={{ color: "var(--text-muted)" }} />
        </div>
      ) : isError ? (
        <div className="card py-10 text-center text-sm" style={{ color: "var(--status-high)" }}>
          Failed to load documents — check API connection
        </div>
      ) : (
        <div className="card overflow-hidden">
          <table className="data-table">
            <thead>
              <tr>
                <th>Title</th>
                <th>Type</th>
                <th>Product Area</th>
                <th>Sensitivity</th>
                <th>Status</th>
                <th>Chunks</th>
                <th>Updated</th>
              </tr>
            </thead>
            <tbody>
              {docs.map((doc: Document) => (
                <tr key={doc.document_id} className="cursor-pointer">
                  <td>
                    <div className="flex items-center gap-2">
                      <FileText size={13} style={{ color: "var(--text-muted)" }} />
                      <span className="text-sm font-medium" style={{ color: "var(--text-primary)" }}>{doc.title}</span>
                    </div>
                  </td>
                  <td>
                    <span className={`badge text-xs ${TYPE_COLORS[doc.document_type] ?? ""}`} style={{ fontSize: "10px" }}>
                      {doc.document_type.replace(/_/g, " ")}
                    </span>
                  </td>
                  <td>
                    <span className="text-xs font-mono" style={{ color: "var(--text-muted)" }}>
                      {doc.product_area.replace(/_/g, " ")}
                    </span>
                  </td>
                  <td>
                    <span className={`badge ${SENSITIVITY_COLORS[doc.sensitivity] ?? "badge-pending"}`} style={{ fontSize: "10px" }}>
                      {doc.sensitivity}
                    </span>
                  </td>
                  <td>
                    <div className={`badge ${STATUS_BADGE[doc.ingestion_status] ?? "badge-pending"} gap-1.5`} style={{ fontSize: "10px" }}>
                      {doc.ingestion_status === "indexed" && <CheckCircle2 size={10} />}
                      {doc.ingestion_status === "processing" && <Clock size={10} />}
                      {doc.ingestion_status === "failed" && <AlertCircle size={10} />}
                      {doc.ingestion_status}
                    </div>
                  </td>
                  <td>
                    <span className="font-mono text-xs" style={{ color: doc.chunk_count > 0 ? "var(--text-primary)" : "var(--text-muted)" }}>
                      {doc.chunk_count > 0 ? doc.chunk_count.toLocaleString() : "—"}
                    </span>
                  </td>
                  <td>
                    <span className="font-mono text-xs" style={{ color: "var(--text-muted)" }}>
                      {new Date(doc.updated_at).toLocaleDateString("en-AU", { month: "short", day: "numeric", year: "2-digit" })}
                    </span>
                  </td>
                </tr>
              ))}
              {docs.length === 0 && (
                <tr>
                  <td colSpan={7} className="text-center py-10 text-sm" style={{ color: "var(--text-muted)" }}>
                    No documents yet — upload a policy or product terms PDF to get started
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
