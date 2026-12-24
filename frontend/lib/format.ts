export function formatDate(value: string | null | undefined, opts: Intl.DateTimeFormatOptions = {}): string {
  if (!value) return "—";
  const d = new Date(value.length === 10 ? `${value}T00:00:00` : value);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", ...opts });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  return d.toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function relativeTime(value: string | null | undefined): string {
  if (!value) return "—";
  const diff = (Date.now() - new Date(value).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 86400 * 30) return `${Math.floor(diff / 86400)}d ago`;
  return formatDate(value);
}

export function humanize(value: string | null | undefined): string {
  if (!value) return "—";
  const s = value.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function pct(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  return `${Math.round(n * 100)}%`;
}

export const ROLE_LABEL: Record<string, string> = {
  super_admin: "Super Admin",
  org_admin: "Organization Admin",
  compliance_analyst: "Compliance Analyst",
  reviewer: "Reviewer",
  viewer: "Viewer",
};

export const DOC_TYPES = [
  "circular",
  "master_direction",
  "master_circular",
  "notification",
  "regulation",
  "guideline",
  "press_release",
  "other",
];

export const CHANGE_CATEGORIES = [
  "new_requirement",
  "modified_requirement",
  "removed_requirement",
  "clarification",
  "superseded_regulation",
  "potential_conflict",
];

export const ACTION_LABEL: Record<string, string> = {
  task_created: "created a task",
  task_status_changed: "updated a task status",
  report_generated: "generated a report",
  document_uploaded: "uploaded a document",
  impact_assessment_started: "started an impact assessment",
  action_plan_approved: "approved an AI action plan",
  action_plan_rejected: "rejected an AI action plan",
  assistant_query: "asked the research assistant",
  member_added: "added a member",
  comparison_run: "compared document versions",
};
