"use client";

import { CalendarClock, ListChecks, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";

import { useCan } from "@/components/app/me-context";
import { CreateTaskDialog } from "@/components/app/task-dialog";
import { PriorityBadge, StatusBadge, Tag } from "@/components/shared/badges";
import { PageHeader } from "@/components/shared/page-header";
import { Pagination } from "@/components/shared/pagination";
import { EmptyState, ErrorState, ListSkeleton } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { qs } from "@/lib/api";
import { formatDate, humanize, relativeTime } from "@/lib/format";
import { STATUS_ORDER } from "@/lib/tasks";
import { useQueryState } from "@/lib/use-query-state";
import { cn } from "@/lib/utils";
import type { Paged, Task } from "@/types";

export function TaskList() {
  const can = useCan();
  const { get, getAll, set } = useQueryState();
  const [q, setQ] = useState(get("q"));
  const statuses = getAll("status");
  const page = Number(get("page") || 1);
  const query = { status: statuses, assignee: get("assignee"), priority: get("priority"), q: get("q"), overdue: get("overdue") === "1", sort: get("sort") || "updated", page, page_size: 25 };
  const { data, error, isLoading, mutate } = useSWR<Paged<Task> & { status_counts: Record<string, number> }>(`/api/tasks${qs(query)}`, { keepPreviousData: true });
  const total = data ? Object.values(data.status_counts).reduce((a, b) => a + b, 0) : 0;

  return (
    <div>
      <PageHeader title="Compliance Action Centre" description="Track compliance work from finding to approved completion."
        actions={can("tasks.create") && <CreateTaskDialog onCreated={() => mutate()} trigger={<Button><Plus className="size-4" />New task</Button>} />} />
      <div className="mb-4 flex gap-1 overflow-x-auto border-b" role="tablist" aria-label="Status">
        {[{ k: "", label: "All", n: total }, ...STATUS_ORDER.map((s) => ({ k: s, label: humanize(s), n: data?.status_counts[s] ?? 0 }))].map((t) => {
          const active = t.k ? statuses.length === 1 && statuses[0] === t.k : statuses.length === 0;
          return (
            <button key={t.k || "all"} role="tab" aria-selected={active} onClick={() => set({ status: t.k ? [t.k] : null })}
              className={cn("-mb-px shrink-0 border-b-2 px-3 py-2 text-sm", active ? "border-primary font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground")}>
              {t.label} <span className="ml-1 text-xs tabular text-muted-foreground">{t.n}</span>
            </button>
          );
        })}
      </div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <form className="relative" onSubmit={(e) => { e.preventDefault(); set({ q }); }} role="search">
          <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search tasks" className="h-8 w-56 pl-8" maxLength={200} aria-label="Search tasks" />
        </form>
        <Select value={get("assignee") || "all"} onValueChange={(v) => set({ assignee: v === "all" ? null : v })}>
          <SelectTrigger className="h-8 w-40" aria-label="Assignee"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="all">Anyone</SelectItem><SelectItem value="me">Assigned to me</SelectItem><SelectItem value="unassigned">Unassigned</SelectItem></SelectContent>
        </Select>
        <Select value={get("priority") || "all"} onValueChange={(v) => set({ priority: v === "all" ? null : v })}>
          <SelectTrigger className="h-8 w-36" aria-label="Priority"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="all">Any priority</SelectItem>{["critical", "high", "medium", "low"].map((p) => <SelectItem key={p} value={p}>{humanize(p)}</SelectItem>)}</SelectContent>
        </Select>
        <Select value={query.sort} onValueChange={(v) => set({ sort: v })}>
          <SelectTrigger className="h-8 w-40" aria-label="Sort"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="updated">Recently updated</SelectItem><SelectItem value="due">Due date</SelectItem><SelectItem value="priority">Priority</SelectItem><SelectItem value="created">Newest</SelectItem></SelectContent>
        </Select>
        <label className="flex items-center gap-2 text-sm"><Switch checked={query.overdue} onCheckedChange={(v) => set({ overdue: v ? "1" : null })} />Overdue only</label>
      </div>
      {error ? <ErrorState error={error} onRetry={() => mutate()} />
        : isLoading && !data ? <ListSkeleton rows={8} />
        : !data?.items.length ? <EmptyState icon={ListChecks} title="No tasks" description="Create tasks from regulatory changes, obligations, or manually." />
        : (
          <>
            <div className="overflow-x-auto rounded-lg border bg-card">
              <table className="w-full text-sm">
                <thead className="border-b bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr><th className="px-4 py-2 font-medium">Task</th><th className="px-4 py-2 font-medium">Status</th><th className="px-4 py-2 font-medium">Priority</th><th className="px-4 py-2 font-medium">Assignee</th><th className="px-4 py-2 font-medium">Due</th><th className="px-4 py-2 font-medium">Updated</th></tr>
                </thead>
                <tbody className="divide-y">
                  {data.items.map((t) => (
                    <tr key={t.id} className="hover:bg-muted/30">
                      <td className="max-w-md px-4 py-2.5">
                        <Link href={`/app/tasks/${t.id}`} className="font-medium hover:text-primary">{t.title}</Link>
                        <div className="mt-0.5 flex gap-1.5">{t.source !== "manual" && <Tag>{humanize(t.source)}</Tag>}{t.source === "ai_plan" && <Tag tone="info">From approved AI plan</Tag>}</div>
                      </td>
                      <td className="px-4 py-2.5"><StatusBadge status={t.status} /></td>
                      <td className="px-4 py-2.5"><PriorityBadge priority={t.priority} /></td>
                      <td className="px-4 py-2.5 text-muted-foreground">{t.assignee?.full_name ?? "—"}</td>
                      <td className={cn("px-4 py-2.5 tabular", t.overdue ? "font-medium text-destructive" : "text-muted-foreground")}>
                        {t.due_date ? <span className="inline-flex items-center gap-1">{t.overdue && <CalendarClock className="size-3.5" />}{formatDate(t.due_date)}</span> : "—"}
                      </td>
                      <td className="px-4 py-2.5 text-muted-foreground">{relativeTime(t.updated_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={page} pageSize={25} total={data.total} onPage={(p) => set({ page: String(p) }, false)} />
          </>
        )}
    </div>
  );
}
