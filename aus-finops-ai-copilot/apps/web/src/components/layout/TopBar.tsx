"use client";

import { Bell, Search, User } from "lucide-react";

export function TopBar() {
  return (
    <header
      className="flex items-center justify-between px-6 h-14 shrink-0 border-b"
      style={{ background: "var(--bg-surface)", borderColor: "var(--border)" }}
    >
      {/* Gold rule at very top */}
      <div className="absolute top-0 left-0 right-0 gold-rule" />

      {/* Search */}
      <div className="flex items-center gap-2 w-72">
        <div className="relative flex-1">
          <Search
            size={14}
            className="absolute left-3 top-1/2 -translate-y-1/2"
            style={{ color: "var(--text-muted)" }}
          />
          <input
            type="text"
            placeholder="Search cases, documents…"
            className="input pl-9 h-8 text-xs"
          />
        </div>
      </div>

      {/* Right actions */}
      <div className="flex items-center gap-3">
        {/* Environment indicator */}
        <span
          className="badge badge-review text-xs"
          style={{ fontSize: "10px", letterSpacing: "0.1em" }}
        >
          LOCAL
        </span>

        <button className="relative p-2 rounded-md transition-colors hover:bg-[var(--bg-card)]">
          <Bell size={16} style={{ color: "var(--text-secondary)" }} />
          <span
            className="absolute top-1.5 right-1.5 w-1.5 h-1.5 rounded-full"
            style={{ background: "var(--gold)" }}
          />
        </button>

        <div
          className="flex items-center gap-2.5 rounded-md px-3 py-1.5 cursor-pointer transition-colors hover:bg-[var(--bg-card)]"
          style={{ border: "1px solid var(--border)" }}
        >
          <div
            className="flex items-center justify-center w-6 h-6 rounded-full text-xs font-semibold"
            style={{ background: "var(--gold-muted)", color: "var(--gold)" }}
          >
            A
          </div>
          <div className="hidden sm:block">
            <p className="text-xs font-medium" style={{ color: "var(--text-primary)" }}>
              Admin User
            </p>
            <p className="text-xs" style={{ color: "var(--text-muted)", fontSize: "10px" }}>
              admin
            </p>
          </div>
        </div>
      </div>
    </header>
  );
}
