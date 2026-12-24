"use client";

import {
  ArrowRight,
  Bot,
  CalendarClock,
  ClipboardCheck,
  FileStack,
  FileText,
  GitCompareArrows,
  ListChecks,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import useSWR from "swr";

import { MagnitudeBars, WeeklyBars } from "@/components/app/charts";
import { useCan, useMe } from "@/components/app/me-context";
import { AuthorityBadge, CategoryBadge, ConfidenceMeter, StatusBadge, Tag } from "@/components/shared/badges";
import { PageHeader } from "@/components/shared/page-header";
import { CardsSkeleton, EmptyState, ErrorState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ACTION_LABEL, formatDate, humanize, relativeTime } from "@/lib/format";

type Dashboard = {
  metrics: Record<string, number>;
  authority_distribution: { authority: string; count: number }[];
  change_trend: { week: string; count: number }[];
  deadlines: { kind: "task" | "regulation"; id: string; title: string; date: string; status?: string; overdue?: boolean; authority?: string; evidence?: string }[];
  recent_investigations: { id: string; title: string; updated_at: string }[];
  recent_reports: { id: string; title: string; report_type: string; created_at: string }[];
  recent_changes: { id: string; title: string; category: string; authority: string; confidence: number; created_at: string }[];
  activity: { id: number; action: string; actor: string | null; target_type: string | null; created_at: string }[];
};

const AUTH_NAMES: Record<string, string> = { RBI: "Reserve Bank of India", SEBI: "SEBI", IRDAI: "IRDAI" };

function Metric({ label, value, icon: Icon, href }: { label: string; value: number; icon: typeof FileStack; href: string }) {
  return (
    <Link href={href} className="surface group p-4 transition-colors hover:border-primary/40">
      <div className="flex items-center justify-between text-muted-foreground">
        <span className="text-xs font-medium">{label}</span>
        <Icon className="size-4" aria-hidden />
      </div>
      <p className="mt-3 text-3xl font-semibold tracking-tight tabular">{value.toLocaleString("en-IN")}</p>
    </Link>
  );
}

function Panel({ title, action, children, className }: { title: string; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <Card className={className}>
      <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
        <CardTitle className="text-sm font-medium">{title}</CardTitle>
        {action}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

export default function DashboardPage() {
  const me = useMe();
  const can = useCan();
  const { data, error, mutate } = useSWR<Dashboard>("/api/dashboard");
  const first = me.full_name.split(" ")[0];

  return (
    <div>
      <PageHeader
        title={`Good ${new Date().getHours() < 12 ? "morning" : new Date().getHours() < 17 ? "afternoon" : "evening"}, ${first}`}
        description={me.active_organization ? `Overview for ${me.active_organization.name}` : "Platform overview"}
        actions={
          can("assistant.use") && (
            <Button asChild><Link href="/app/assistant"><Sparkles className="size-4" /> Ask the assistant</Link></Button>
          )
        }
      />
      {error ? (
        <ErrorState error={error} onRetry={() => mutate()} />
      ) : !data ? (
        <div className="space-y-4">
          <CardsSkeleton />
          <div className="grid gap-4 lg:grid-cols-3"><Skeleton className="h-72 lg:col-span-2" /><Skeleton className="h-72" /></div>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Metric label="Indexed regulations" value={data.metrics.indexed_regulations} icon={FileStack} href="/app/explorer" />
            <Metric label="New updates (7 days)" value={data.metrics.new_updates_7d} icon={GitCompareArrows} href="/app/explorer?sort=updated_desc" />
            <Metric label="Pending reviews" value={data.metrics.pending_reviews} icon={ClipboardCheck} href="/app/tasks?status=under_review&status=awaiting_approval" />
            <Metric label="Open tasks" value={data.metrics.open_tasks} icon={ListChecks} href="/app/tasks" />
          </div>

          {data.metrics.indexed_regulations === 0 && (
            <EmptyState
              icon={FileStack}
              title="No regulations indexed yet"
              description="Documents appear here once an administrator runs discovery from the official RBI or SEBI feeds, or uploads a regulatory PDF."
              action={can("documents.upload") && <Button asChild size="sm"><Link href="/app/ingestion">Go to ingestion</Link></Button>}
            />
          )}

          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="Detected changes per week (last 12 weeks)" className="lg:col-span-2"
              action={<Link href="/app/changes" className="text-xs text-primary hover:underline">View all</Link>}>
              {data.change_trend.length ? (
                <WeeklyBars data={data.change_trend} label="Changes detected" />
              ) : (
                <p className="py-16 text-center text-sm text-muted-foreground">No changes detected in the last 12 weeks.</p>
              )}
            </Panel>
            <Panel title="Regulations by authority">
              <MagnitudeBars data={data.authority_distribution.map((a) => ({ label: a.authority, sub: AUTH_NAMES[a.authority], value: a.count }))} />
              <p className="mt-4 text-xs text-muted-foreground">Includes the shared public corpus and your organization&apos;s private uploads.</p>
            </Panel>
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="Upcoming deadlines" className="lg:col-span-1">
              {data.deadlines.length ? (
                <ul className="divide-y">
                  {data.deadlines.map((d) => (
                    <li key={`${d.kind}-${d.id}`} className="py-2.5 first:pt-0 last:pb-0">
                      <Link href={d.kind === "task" ? `/app/tasks/${d.id}` : `/app/explorer/${d.id}`} className="group flex gap-3">
                        <div className="w-12 shrink-0 text-center">
                          <p className="text-[10px] uppercase text-muted-foreground">{new Date(d.date).toLocaleString("en-IN", { month: "short" })}</p>
                          <p className="text-lg font-semibold leading-none tabular">{new Date(d.date).getDate()}</p>
                        </div>
                        <div className="min-w-0">
                          <p className="truncate text-sm group-hover:text-primary">{d.title}</p>
                          <div className="mt-0.5 flex items-center gap-1.5">
                            {d.kind === "task" ? (
                              <>
                                <Tag tone={d.overdue ? "critical" : "neutral"}>{d.overdue ? "Overdue" : "Task due"}</Tag>
                                {d.status && <StatusBadge status={d.status} />}
                              </>
                            ) : (
                              <>
                                {d.authority && <AuthorityBadge code={d.authority} />}
                                <Tag tone="info">Effective date</Tag>
                              </>
                            )}
                          </div>
                        </div>
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="py-8 text-center text-sm text-muted-foreground">
                  <CalendarClock className="mx-auto mb-2 size-5" />No upcoming task deadlines or explicitly stated effective dates.
                </p>
              )}
            </Panel>

            <Panel title="Recent regulatory changes" className="lg:col-span-2"
              action={<Link href="/app/changes" className="text-xs text-primary hover:underline">Change Intelligence</Link>}>
              {data.recent_changes.length ? (
                <ul className="divide-y">
                  {data.recent_changes.map((c) => (
                    <li key={c.id}>
                      <Link href={`/app/changes/${c.id}`} className="flex items-center gap-3 py-2.5 hover:text-primary">
                        <AuthorityBadge code={c.authority} />
                        <span className="min-w-0 flex-1 truncate text-sm">{c.title}</span>
                        <CategoryBadge category={c.category} />
                        <ConfidenceMeter value={c.confidence} className="hidden sm:inline-flex" />
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="py-8 text-center text-sm text-muted-foreground">No changes detected yet.</p>
              )}
            </Panel>
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="Recent investigations" action={can("assistant.use") && <Link href="/app/assistant" className="text-xs text-primary hover:underline">New</Link>}>
              {data.recent_investigations.length ? (
                <ul className="space-y-1">
                  {data.recent_investigations.map((i) => (
                    <li key={i.id}>
                      <Link href={`/app/assistant?c=${i.id}`} className="flex items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-muted">
                        <Bot className="size-3.5 shrink-0 text-muted-foreground" />
                        <span className="flex-1 truncate">{i.title}</span>
                        <span className="text-xs text-muted-foreground">{relativeTime(i.updated_at)}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="py-6 text-center text-sm text-muted-foreground">Questions you ask the assistant are saved here.</p>
              )}
            </Panel>
            <Panel title="Recent AI-generated reports" action={<Link href="/app/reports" className="text-xs text-primary hover:underline">All reports</Link>}>
              {data.recent_reports.length ? (
                <ul className="space-y-1">
                  {data.recent_reports.map((r) => (
                    <li key={r.id}>
                      <Link href={`/app/reports/${r.id}`} className="flex items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-muted">
                        <FileText className="size-3.5 shrink-0 text-muted-foreground" />
                        <span className="flex-1 truncate">{r.title}</span>
                        <span className="text-xs text-muted-foreground">{formatDate(r.created_at)}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="py-6 text-center text-sm text-muted-foreground">No reports generated yet.</p>
              )}
            </Panel>
            <Panel title="Recent activity">
              {data.activity.length ? (
                <ul className="space-y-2.5">
                  {data.activity.map((a) => (
                    <li key={a.id} className="text-sm">
                      <span className="font-medium">{a.actor ?? "System"}</span>{" "}
                      <span className="text-muted-foreground">{ACTION_LABEL[a.action] ?? humanize(a.action)}</span>
                      <span className="block text-xs text-muted-foreground">{relativeTime(a.created_at)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="py-6 text-center text-sm text-muted-foreground">Team activity will appear here.</p>
              )}
            </Panel>
          </div>
          {data.metrics.unreviewed_obligations > 0 && (
            <Link href="/app/impact" className="surface flex items-center gap-3 p-4 text-sm hover:border-primary/40">
              <ClipboardCheck className="size-4 text-warning" />
              <span className="flex-1">
                <span className="font-medium tabular">{data.metrics.unreviewed_obligations}</span> AI-identified obligations are awaiting human applicability review.
              </span>
              <ArrowRight className="size-4 text-muted-foreground" />
            </Link>
          )}
        </div>
      )}
    </div>
  );
}
