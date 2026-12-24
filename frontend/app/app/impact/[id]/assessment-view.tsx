"use client";

import { AlertTriangle, ArrowLeft, CheckCircle2, FileText, ListPlus, Loader2, ShieldCheck, XCircle } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { MemberSelect } from "@/components/app/member-select";
import { useCan } from "@/components/app/me-context";
import { CreateTaskDialog } from "@/components/app/task-dialog";
import { AuthorityBadge, ConfidenceMeter, StatusBadge, Tag } from "@/components/shared/badges";
import { Confirm } from "@/components/shared/confirm";
import { EmptyState, ErrorState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { formatDate, formatDateTime, humanize } from "@/lib/format";

type PlanItem = { obligation_id: string; title: string; description: string; priority: string; due_date: string | null; include: boolean };
type Assessment = {
  id: string; status: string; summary: string | null; missing_information: string[]; error: string | null; created_at: string;
  profile: { id: string; name: string; entity_type: string; business_functions: string[] };
  trace: { node: string; t_ms?: number }[]; obligation_count: number;
  action_plan: { id: string; status: string; items: PlanItem[]; review_note: string | null; reviewed_at: string | null } | null;
};
type Obligation = {
  id: string; description: string; source_quote: string; clause_ref: string | null; page: number | null; business_function: string | null;
  effective_date: string | null; suggested_action: string | null; applicability_rationale: string | null; confidence: number;
  verification_status: string; review_status: string; owner_id: string | null; chunk_id: string | null;
  document: { id: string; title: string; document_number: string | null; authority: string } | null;
};

function PlanReview({ a, onDone }: { a: Assessment; onDone: () => void }) {
  const can = useCan();
  const plan = a.action_plan!;
  const [items, setItems] = useState<PlanItem[]>(plan.items);
  const [note, setNote] = useState("");
  useEffect(() => {
    setItems(plan.items);
  }, [plan.items]);
  const pending = plan.status === "pending_review";
  const decide = async (approve: boolean) => {
    try {
      const r = await api<{ status: string; created_task_ids: string[] }>(`/api/impact/action-plans/${plan.id}/decision`, {
        method: "POST", body: { approve, note: note || null, items: approve ? items : null },
      });
      toast.success(approve ? `Plan approved — ${r.created_task_ids.length} task(s) created` : "Plan rejected; no tasks were created");
      onDone();
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Decision failed");
    }
  };
  const included = items.filter((i) => i.include).length;
  return (
    <Card className={pending ? "border-warning/40" : undefined}>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2"><CardTitle className="text-sm font-medium">AI-proposed action plan</CardTitle><StatusBadge status={plan.status} /></div>
        <CardDescription>
          {pending ? "No tasks are created until an authorized reviewer approves this plan. Untick items you don't want to create." : `Reviewed ${formatDateTime(plan.reviewed_at)}${plan.review_note ? ` — “${plan.review_note}”` : ""}`}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {!items.length ? <p className="text-sm text-muted-foreground">The agent proposed no actions.</p> : (
          <ul className="divide-y rounded-md border">
            {items.map((it, i) => (
              <li key={it.obligation_id + i} className="flex gap-3 p-3">
                <Checkbox checked={it.include} disabled={!pending || !can("tasks.approve")} aria-label={`Include ${it.title}`}
                  onCheckedChange={(v) => setItems((s) => s.map((x, j) => (j === i ? { ...x, include: !!v } : x)))} className="mt-0.5" />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">{it.title}</p>
                  <p className="mt-0.5 line-clamp-2 whitespace-pre-wrap text-xs text-muted-foreground">{it.description}</p>
                  <div className="mt-1 flex gap-2 text-xs"><Tag>{humanize(it.priority)} priority</Tag>{it.due_date && <Tag tone="info">Due {formatDate(it.due_date)}</Tag>}</div>
                </div>
              </li>
            ))}
          </ul>
        )}
        {pending && (can("tasks.approve") ? (
          <div className="mt-4 space-y-3">
            <Textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} rows={2} placeholder="Review note (optional)" aria-label="Review note" />
            <div className="flex flex-wrap justify-end gap-2">
              <Confirm title="Reject this action plan?" description="No tasks will be created. The obligations remain available for review." confirmLabel="Reject plan" destructive
                onConfirm={() => decide(false)} trigger={<Button variant="outline"><XCircle className="size-4" />Reject</Button>} />
              <Confirm title={`Approve and create ${included} task(s)?`} description="Tasks will be created in the Action Centre and linked to their source obligations. This action is recorded in the audit log."
                confirmLabel="Approve" onConfirm={() => decide(true)} trigger={<Button disabled={!included}><ShieldCheck className="size-4" />Approve & create {included} task(s)</Button>} />
            </div>
          </div>
        ) : (
          <p className="mt-4 rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">Awaiting review by a Reviewer or Organization Admin.</p>
        ))}
      </CardContent>
    </Card>
  );
}

function ObligationRow({ o, onChange }: { o: Obligation; onChange: () => void }) {
  const can = useCan();
  const patch = async (body: Record<string, string>) => {
    try {
      await api(`/api/impact/obligations/${o.id}`, { method: "PATCH", body });
      toast.success("Updated");
      onChange();
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Update failed");
    }
  };
  return (
    <li className="p-4">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        {o.document && <AuthorityBadge code={o.document.authority} />}
        {o.business_function && <Tag tone="accent">{o.business_function}</Tag>}
        <StatusBadge status={o.verification_status} />
        <ConfidenceMeter value={o.confidence} className="ml-auto" />
      </div>
      <p className="mt-2 text-sm font-medium">{o.description}</p>
      <blockquote className="mt-2 rounded-md bg-muted/60 px-3 py-2 text-[13px] italic text-foreground/80">
        “{o.source_quote}”
        <span className="mt-1 block text-[11px] not-italic text-muted-foreground">
          {o.document && <Link href={`/app/explorer/${o.document.id}${o.chunk_id ? `?chunk=${o.chunk_id}` : ""}`} className="text-primary hover:underline">{o.document.document_number ?? o.document.title}</Link>}
          {o.clause_ref && ` · Clause ${o.clause_ref}`}{o.page && ` · p. ${o.page}`}
        </span>
      </blockquote>
      <div className="mt-2 grid gap-2 text-xs sm:grid-cols-2">
        <p><span className="text-muted-foreground">Effective date: </span>{o.effective_date ? formatDate(o.effective_date) : "Not explicitly stated"}</p>
        {o.applicability_rationale && <p><span className="text-muted-foreground">Why it may apply (AI): </span>{o.applicability_rationale}</p>}
      </div>
      {o.suggested_action && <p className="mt-2 text-xs"><span className="font-medium text-warning">Suggested action (AI): </span>{o.suggested_action}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Select value={o.review_status} onValueChange={(v) => patch({ review_status: v })} disabled={!can("impact.review")}>
          <SelectTrigger className="h-8 w-48" aria-label="Review status"><SelectValue /></SelectTrigger>
          <SelectContent>{["unreviewed", "applicable", "not_applicable", "needs_information"].map((s) => <SelectItem key={s} value={s}>{humanize(s)}</SelectItem>)}</SelectContent>
        </Select>
        <div className="w-56"><MemberSelect value={o.owner_id ?? ""} onChange={(v) => patch({ owner_id: v })} placeholder="No owner" /></div>
        {can("tasks.create") && (
          <CreateTaskDialog defaults={{ title: (o.suggested_action || o.description).slice(0, 300), obligation_id: o.id, description: `${o.description}\n\nSource quote: “${o.source_quote}”` }}
            trigger={<Button variant="ghost" size="sm"><ListPlus className="size-4" />Task</Button>} />
        )}
      </div>
    </li>
  );
}

export function AssessmentView({ id }: { id: string }) {
  const { data: a, error, mutate } = useSWR<Assessment>(`/api/impact/assessments/${id}`, { refreshInterval: (d) => (d?.status === "running" ? 3000 : 0) });
  const [filter, setFilter] = useState("all");
  const { data: obl, mutate: mutO } = useSWR<{ items: Obligation[] }>(a && a.status !== "running" ? `/api/impact/assessments/${id}/obligations` : null);
  if (error) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (!a) return <div className="space-y-4"><Skeleton className="h-24" /><Skeleton className="h-64" /></div>;
  const shown = obl?.items.filter((o) => filter === "all" || o.review_status === filter) ?? [];

  return (
    <div>
      <Link href="/app/impact" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" /> Impact Assessment</Link>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2"><StatusBadge status={a.status} /><span className="text-xs text-muted-foreground">{formatDateTime(a.created_at)}</span></div>
          <h1 className="mt-2 text-xl font-semibold tracking-tight sm:text-2xl">{a.profile.name}</h1>
          <p className="text-sm text-muted-foreground">{humanize(a.profile.entity_type)} · {a.obligation_count} potentially relevant obligations</p>
        </div>
        {a.status !== "running" && (
          <Button asChild variant="outline"><Link href={`/app/reports?new=compliance_impact&assessment=${a.id}`}><FileText className="size-4" />Generate report</Link></Button>
        )}
      </div>
      <div className="mb-6 flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/5 px-4 py-3 text-sm">
        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" />
        <p>This is an AI-assisted applicability screening, not a legal determination. Each obligation must be reviewed by a qualified person before it is relied on.</p>
      </div>
      {a.status === "running" ? (
        <Card><CardContent className="flex flex-col items-center py-14 text-center" aria-live="polite">
          <Loader2 className="size-6 animate-spin text-primary" />
          <p className="mt-3 font-medium">The Impact agent is working</p>
          <p className="mt-1 text-sm text-muted-foreground">Retrieving requirements, mapping them to business functions and verifying quotes.</p>
          {a.trace.length > 0 && <p className="mt-3 text-xs text-muted-foreground">Last step: {humanize(a.trace[a.trace.length - 1].node)}</p>}
        </CardContent></Card>
      ) : a.status === "failed" ? (
        <ErrorState error={new Error(a.error ?? "The assessment failed.")} />
      ) : (
        <div className="grid gap-6 xl:grid-cols-[1.4fr_1fr]">
          <div className="space-y-4">
            {a.summary && <Card><CardHeader><CardTitle className="text-sm font-medium">Summary</CardTitle></CardHeader><CardContent className="text-sm">{a.summary}</CardContent></Card>}
            <Card>
              <CardHeader className="flex flex-row items-center justify-between space-y-0">
                <CardTitle className="text-sm font-medium">Obligations</CardTitle>
                <Select value={filter} onValueChange={setFilter}>
                  <SelectTrigger className="h-8 w-48" aria-label="Filter by review status"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="all">All review statuses</SelectItem>{["unreviewed", "applicable", "not_applicable", "needs_information"].map((s) => <SelectItem key={s} value={s}>{humanize(s)}</SelectItem>)}</SelectContent>
                </Select>
              </CardHeader>
              <CardContent className="p-0">
                {!obl ? <div className="p-4"><Skeleton className="h-40" /></div> : !shown.length ? (
                  <div className="p-4"><EmptyState title="No obligations" description={filter === "all" ? "No sufficiently supported obligations were found in the indexed corpus for this profile." : "None with this review status."} /></div>
                ) : <ul className="divide-y">{shown.map((o) => <ObligationRow key={o.id} o={o} onChange={() => mutO()} />)}</ul>}
              </CardContent>
            </Card>
          </div>
          <div className="space-y-4">
            {a.action_plan && <PlanReview a={a} onDone={() => mutate()} />}
            {a.missing_information.length > 0 && (
              <Card>
                <CardHeader><CardTitle className="text-sm font-medium">Missing information</CardTitle><CardDescription>Details that would sharpen the assessment.</CardDescription></CardHeader>
                <CardContent><ul className="list-disc space-y-1 pl-4 text-sm">{a.missing_information.map((m, i) => <li key={i}>{m}</li>)}</ul></CardContent>
              </Card>
            )}
            {a.action_plan?.status === "approved" && (
              <Link href="/app/tasks" className="surface flex items-center gap-2 p-4 text-sm hover:border-primary/40"><CheckCircle2 className="size-4 text-success" />View created tasks in the Action Centre</Link>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
