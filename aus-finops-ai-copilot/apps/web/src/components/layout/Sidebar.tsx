"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  LayoutDashboard,
  FolderOpen,
  ClipboardCheck,
  BookOpen,
  BarChart3,
  Settings,
  Shield,
  ChevronRight,
} from "lucide-react";
import { cn } from "@/lib/utils";

const NAV_ITEMS = [
  { href: "/",          icon: LayoutDashboard, label: "Dashboard" },
  { href: "/cases",     icon: FolderOpen,      label: "Cases" },
  { href: "/review",    icon: ClipboardCheck,  label: "Review Queue" },
  { href: "/documents", icon: BookOpen,        label: "Knowledge Base" },
  { href: "/admin",     icon: BarChart3,       label: "Evaluation" },
];

export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside className="w-60 flex flex-col shrink-0 border-r bg-[#080d1a]"
           style={{ borderColor: "var(--border)" }}>
      {/* Logo / wordmark */}
      <div className="flex items-center gap-3 px-5 py-5 border-b"
           style={{ borderColor: "var(--border)" }}>
        <div className="flex items-center justify-center w-8 h-8 rounded-md"
             style={{ background: "var(--gold-muted)", border: "1px solid var(--border-accent)" }}>
          <Shield size={16} style={{ color: "var(--gold)" }} />
        </div>
        <div>
          <p className="text-xs font-semibold tracking-widest uppercase font-mono"
             style={{ color: "var(--gold)", letterSpacing: "0.12em" }}>
            FinOps
          </p>
          <p className="text-xs" style={{ color: "var(--text-muted)" }}>
            AI Copilot
          </p>
        </div>
      </div>

      {/* Navigation */}
      <nav className="flex-1 px-3 py-4 space-y-0.5">
        <p className="data-label px-3 mb-3 mt-1">Navigation</p>
        {NAV_ITEMS.map(({ href, icon: Icon, label }) => {
          const isActive = href === "/"
            ? pathname === "/"
            : pathname.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              className={cn(
                "nav-item",
                isActive && "active"
              )}
            >
              <Icon size={16} />
              <span className="flex-1">{label}</span>
              {isActive && <ChevronRight size={12} style={{ color: "var(--gold)" }} />}
            </Link>
          );
        })}
      </nav>

      {/* Bottom section */}
      <div className="px-3 py-4 border-t space-y-0.5"
           style={{ borderColor: "var(--border)" }}>
        <Link href="/admin/settings" className="nav-item">
          <Settings size={16} />
          <span>Settings</span>
        </Link>

        {/* Tenant indicator */}
        <div className="mt-3 mx-1 rounded-md px-3 py-2.5"
             style={{ background: "var(--bg-card)", border: "1px solid var(--border)" }}>
          <p className="data-label mb-1">Tenant</p>
          <p className="text-xs font-medium" style={{ color: "var(--text-primary)" }}>
            Demo Financial Group
          </p>
          <p className="text-xs mt-0.5" style={{ color: "var(--text-muted)" }}>
            Admin · AP-SE-2
          </p>
        </div>
      </div>
    </aside>
  );
}
