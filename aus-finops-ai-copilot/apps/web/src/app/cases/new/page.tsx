"use client";

import { ArrowLeft, FolderOpen, Loader2, CheckCircle2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useCreateCase } from "@/lib/api";

// Values must match complaint_channel_enum and product_area_enum in the DB schema
const CHANNELS = ["email", "phone", "web_form", "branch", "social_media", "afca", "other"];
const PRODUCT_AREAS = [
  "home_loan", "personal_loan", "credit_card", "transaction_account",
  "savings_account", "term_deposit", "superannuation", "insurance", "investment", "other",
];
const PRIORITIES = ["low", "medium", "high", "critical"];

export default function NewCasePage() {
  const router = useRouter();
  const createCase = useCreateCase();

  const [form, setForm] = useState({
    complaint_text: "",
    complaint_channel: "email",
    product_area: "transaction_account",
    priority: "medium",
    is_vulnerable_customer: false,
    is_hardship_related: false,
    customer_ref: "",
  });
  const [error, setError] = useState<string | null>(null);

  const set = (k: string, v: unknown) => setForm((f) => ({ ...f, [k]: v }));

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (form.complaint_text.trim().length < 10) {
      setError("Complaint text must be at least 10 characters");
      return;
    }
    createCase.mutate(
      {
        ...form,
        customer_ref: form.customer_ref || undefined,
      },
      {
        onSuccess: (c) => router.push(`/cases/${c.case_id}`),
        onError: (e) => setError(e.message),
      }
    );
  };

  return (
    <div className="space-y-5 animate-fade-in max-w-2xl">
      <div>
        <Link href="/cases" className="flex items-center gap-1.5 text-xs mb-3 transition-colors hover:text-[var(--gold)]"
              style={{ color: "var(--text-muted)" }}>
          <ArrowLeft size={12} /> Back to Cases
        </Link>
        <h1 className="font-display text-3xl font-light">New Complaint Case</h1>
        <p className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>
          Create a new complaint case for AI triage and analysis
        </p>
      </div>

      <form onSubmit={handleSubmit} className="card p-6 space-y-5">
        {/* Complaint text */}
        <div>
          <label className="data-label block mb-1.5">
            Complaint Text <span style={{ color: "var(--status-high)" }}>*</span>
          </label>
          <textarea
            rows={7}
            required
            minLength={10}
            maxLength={50000}
            placeholder="Enter the full complaint text as received from the customer…"
            className="input w-full text-sm resize-none"
            value={form.complaint_text}
            onChange={(e) => set("complaint_text", e.target.value)}
          />
          <p className="text-xs mt-1 text-right font-mono" style={{ color: "var(--text-muted)" }}>
            {form.complaint_text.length} / 50,000
          </p>
        </div>

        {/* Channel + Product row */}
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="data-label block mb-1.5">Channel <span style={{ color: "var(--status-high)" }}>*</span></label>
            <select className="input w-full text-sm" value={form.complaint_channel}
                    onChange={(e) => set("complaint_channel", e.target.value)}>
              {CHANNELS.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div>
            <label className="data-label block mb-1.5">Product Area <span style={{ color: "var(--status-high)" }}>*</span></label>
            <select className="input w-full text-sm" value={form.product_area}
                    onChange={(e) => set("product_area", e.target.value)}>
              {PRODUCT_AREAS.map((p) => <option key={p} value={p}>{p.replace(/_/g, " ")}</option>)}
            </select>
          </div>
        </div>

        {/* Priority + Customer ref row */}
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="data-label block mb-1.5">Priority</label>
            <select className="input w-full text-sm" value={form.priority}
                    onChange={(e) => set("priority", e.target.value)}>
              {PRIORITIES.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
          </div>
          <div>
            <label className="data-label block mb-1.5">Customer Reference</label>
            <input
              type="text"
              className="input w-full text-sm"
              placeholder="e.g. CUST-001234"
              value={form.customer_ref}
              onChange={(e) => set("customer_ref", e.target.value)}
            />
          </div>
        </div>

        {/* Flags */}
        <div className="border-t pt-4 space-y-3" style={{ borderColor: "var(--border)" }}>
          <p className="data-label">Risk Flags</p>
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={form.is_hardship_related}
                onChange={(e) => set("is_hardship_related", e.target.checked)}
                className="w-4 h-4 rounded"
                style={{ accentColor: "var(--gold)" }}
              />
              <span className="text-sm" style={{ color: "var(--text-secondary)" }}>
                Hardship related
              </span>
            </label>
            <label className="flex items-center gap-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={form.is_vulnerable_customer}
                onChange={(e) => set("is_vulnerable_customer", e.target.checked)}
                className="w-4 h-4 rounded"
                style={{ accentColor: "var(--gold)" }}
              />
              <span className="text-sm" style={{ color: "var(--text-secondary)" }}>
                Vulnerable customer
              </span>
            </label>
          </div>
          {(form.is_hardship_related || form.is_vulnerable_customer) && (
            <p className="text-xs px-3 py-2 rounded-md"
               style={{ background: "rgba(245,158,11,0.08)", border: "1px solid var(--border-accent)", color: "var(--gold)" }}>
              This case will be automatically flagged for priority human review after AI triage
            </p>
          )}
        </div>

        {error && (
          <p className="text-xs px-3 py-2 rounded-md" style={{ background: "rgba(239,68,68,0.1)", color: "var(--status-high)" }}>
            {error}
          </p>
        )}

        <div className="flex gap-3 pt-1">
          <button
            type="submit"
            disabled={createCase.isPending}
            className="btn-primary flex-1 h-10 justify-center text-sm"
          >
            {createCase.isPending ? (
              <><Loader2 size={14} className="animate-spin" /> Creating…</>
            ) : (
              <><FolderOpen size={14} /> Create Case</>
            )}
          </button>
          <Link href="/cases" className="btn-secondary h-10 px-5 flex items-center text-sm">
            Cancel
          </Link>
        </div>
      </form>
    </div>
  );
}
