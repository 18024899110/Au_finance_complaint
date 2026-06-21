import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatDate(date: string | Date): string {
  return new Intl.DateTimeFormat("en-AU", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Australia/Sydney",
  }).format(new Date(date));
}

export function formatDateShort(date: string | Date): string {
  return new Intl.DateTimeFormat("en-AU", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Australia/Sydney",
  }).format(new Date(date));
}

export function truncate(str: string, max: number): string {
  return str.length > max ? str.slice(0, max) + "…" : str;
}

export const STATUS_BADGE_MAP: Record<string, string> = {
  open:             "badge-open",
  in_triage:        "badge-review",
  awaiting_review:  "badge-review",
  under_review:     "badge-review",
  escalated:        "badge-escalated",
  resolved:         "badge-resolved",
  closed:           "badge-pending",
};

export const PRIORITY_BADGE_MAP: Record<string, string> = {
  low:      "badge-pending",
  medium:   "badge-open",
  high:     "badge-high",
  critical: "badge-critical",
};

export const STATUS_LABEL: Record<string, string> = {
  open:             "Open",
  in_triage:        "In Triage",
  awaiting_review:  "Awaiting Review",
  under_review:     "Under Review",
  escalated:        "Escalated",
  resolved:         "Resolved",
  closed:           "Closed",
};
