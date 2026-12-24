import { Badge } from "@/components/ui/badge";
import { humanize } from "@/lib/format";
import { cn } from "@/lib/utils";

type Tone = "neutral" | "accent" | "success" | "warning" | "critical" | "info";

const TONES: Record<Tone, string> = {
  neutral: "bg-muted text-muted-foreground border-transparent",
  accent: "bg-accent text-accent-foreground border-transparent",
  success: "bg-success/10 text-success border-success/20",
  warning: "bg-warning/10 text-warning border-warning/25",
  critical: "bg-destructive/10 text-destructive border-destructive/20",
  info: "bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/20",
};

export function Tag({ tone = "neutral", className, children }: { tone?: Tone; className?: string; children: React.ReactNode }) {
  return (
    <Badge variant="outline" className={cn("rounded-md px-1.5 py-0 text-[11px] font-medium", TONES[tone], className)}>
      {children}
    </Badge>
  );
}

const STATUS_TONE: Record<string, Tone> = {
  // document statuses
  active: "success",
  amended: "warning",
  superseded: "critical",
  withdrawn: "critical",
  draft: "neutral",
  unknown: "neutral",
  // tasks
  open: "neutral",
  under_review: "info",
  in_progress: "accent",
  awaiting_approval: "warning",
  completed: "success",
  rejected: "critical",
  // jobs
  queued: "neutral",
  running: "accent",
  succeeded: "success",
  failed: "critical",
  duplicate: "neutral",
  skipped: "neutral",
  // reviews / verification
  unreviewed: "neutral",
  confirmed: "success",
  dismissed: "neutral",
  verified: "success",
  partially_verified: "warning",
  unverified: "critical",
  supported: "info",
  suggestion: "accent",
  no_claims: "neutral",
  applicable: "success",
  not_applicable: "neutral",
  needs_information: "warning",
  awaiting_review: "warning",
  pending_review: "warning",
  approved: "success",
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  return (
    <Tag tone={STATUS_TONE[status] ?? "neutral"} className={className}>
      {humanize(status)}
    </Tag>
  );
}

const CATEGORY_TONE: Record<string, Tone> = {
  new_requirement: "accent",
  modified_requirement: "warning",
  removed_requirement: "critical",
  clarification: "info",
  superseded_regulation: "critical",
  potential_conflict: "warning",
};

export function CategoryBadge({ category }: { category: string }) {
  return <Tag tone={CATEGORY_TONE[category] ?? "neutral"}>{humanize(category)}</Tag>;
}

const PRIORITY_TONE: Record<string, Tone> = { low: "neutral", medium: "info", high: "warning", critical: "critical" };

export function PriorityBadge({ priority }: { priority: string }) {
  return <Tag tone={PRIORITY_TONE[priority] ?? "neutral"}>{humanize(priority)}</Tag>;
}

export function AuthorityBadge({ code }: { code: string }) {
  return (
    <span className="inline-flex h-5 items-center rounded border border-border bg-card px-1.5 font-mono text-[10px] font-semibold tracking-wide text-foreground/80">
      {code}
    </span>
  );
}

export function ConfidenceMeter({ value, className }: { value: number | null | undefined; className?: string }) {
  if (value === null || value === undefined) return <span className="text-xs text-muted-foreground">—</span>;
  const pct = Math.round(value * 100);
  const tone = value >= 0.75 ? "bg-success" : value >= 0.5 ? "bg-warning" : "bg-destructive";
  return (
    <span className={cn("inline-flex items-center gap-1.5", className)} title={`Confidence ${pct}%`}>
      <span className="h-1.5 w-12 overflow-hidden rounded-full bg-muted" aria-hidden>
        <span className={cn("block h-full rounded-full", tone)} style={{ width: `${pct}%` }} />
      </span>
      <span className="text-xs tabular text-muted-foreground">{pct}%</span>
    </span>
  );
}
