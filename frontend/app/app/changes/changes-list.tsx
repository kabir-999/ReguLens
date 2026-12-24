"use client";

import { GitCompareArrows } from "lucide-react";
import Link from "next/link";
import useSWR from "swr";

import { useCan } from "@/components/app/me-context";
import { AuthorityBadge, CategoryBadge, ConfidenceMeter, StatusBadge, Tag } from "@/components/shared/badges";
import { PageHeader } from "@/components/shared/page-header";
import { Pagination } from "@/components/shared/pagination";
import { EmptyState, ErrorState, ListSkeleton } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { qs } from "@/lib/api";
import { CHANGE_CATEGORIES, formatDate, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useQueryState } from "@/lib/use-query-state";
import type { ChangeSummary, Paged } from "@/types";

export function ChangesList() {
  const can = useCan();
  const { get, getAll, set } = useQueryState();
  const page = Number(get("page") || 1);
  const categories = getAll("category");
  const query = {
    category: categories, authority: get("authority") ? [get("authority")] : [], review_status: get("review_status"),
    document_id: get("document_id"), min_confidence: get("min_confidence"), sort: get("sort") || "newest", page, page_size: 20,
  };
  const { data, error, isLoading, mutate } = useSWR<Paged<ChangeSummary> & { summary: Record<string, number> }>(`/api/changes${qs(query)}`, { keepPreviousData: true });

  return (
    <div>
      <PageHeader
        title="Change Intelligence"
        description="Clause-level changes detected between document versions and amending circulars. Supersession is only reported when the text provides evidence."
        actions={can("changes.analyze") && <Button asChild><Link href="/app/changes/compare"><GitCompareArrows className="size-4" />Compare versions</Link></Button>}
      />
      <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label="Filter by category">
        <button onClick={() => set({ category: null })} className={cn("rounded-full border px-3 py-1 text-xs", !categories.length ? "border-primary bg-accent text-accent-foreground" : "bg-card hover:bg-muted")}>
          All {data && <span className="ml-1 tabular text-muted-foreground">{Object.values(data.summary).reduce((a, b) => a + b, 0)}</span>}
        </button>
        {CHANGE_CATEGORIES.map((c) => (
          <button key={c} onClick={() => set({ category: categories.includes(c) ? categories.filter((x) => x !== c) : [...categories, c] })}
            aria-pressed={categories.includes(c)}
            className={cn("rounded-full border px-3 py-1 text-xs", categories.includes(c) ? "border-primary bg-accent text-accent-foreground" : "bg-card hover:bg-muted")}>
            {humanize(c === "potential_conflict" ? "potentially_conflicting_instruction" : c)}
            {data && <span className="ml-1 tabular text-muted-foreground">{data.summary[c] ?? 0}</span>}
          </button>
        ))}
      </div>
      <div className="mb-4 flex flex-wrap gap-2">
        <Select value={get("authority") || "all"} onValueChange={(v) => set({ authority: v === "all" ? null : v })}>
          <SelectTrigger className="h-8 w-36" aria-label="Authority"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="all">All authorities</SelectItem>{["RBI", "SEBI", "IRDAI"].map((a) => <SelectItem key={a} value={a}>{a}</SelectItem>)}</SelectContent>
        </Select>
        <Select value={get("review_status") || "all"} onValueChange={(v) => set({ review_status: v === "all" ? null : v })}>
          <SelectTrigger className="h-8 w-40" aria-label="Review status"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">Any review status</SelectItem>
            <SelectItem value="unreviewed">Unreviewed</SelectItem><SelectItem value="confirmed">Confirmed</SelectItem><SelectItem value="dismissed">Dismissed</SelectItem>
          </SelectContent>
        </Select>
        <Select value={get("min_confidence") || "0"} onValueChange={(v) => set({ min_confidence: v === "0" ? null : v })}>
          <SelectTrigger className="h-8 w-44" aria-label="Minimum confidence"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="0">Any confidence</SelectItem><SelectItem value="0.5">≥ 50% confidence</SelectItem><SelectItem value="0.75">≥ 75% confidence</SelectItem></SelectContent>
        </Select>
        <Select value={query.sort} onValueChange={(v) => set({ sort: v })}>
          <SelectTrigger className="h-8 w-40" aria-label="Sort"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="newest">Newest first</SelectItem><SelectItem value="confidence">Highest confidence</SelectItem></SelectContent>
        </Select>
        {get("document_id") && <Button variant="ghost" size="sm" onClick={() => set({ document_id: null })}>Clear document filter</Button>}
      </div>
      {error ? <ErrorState error={error} onRetry={() => mutate()} />
        : isLoading && !data ? <ListSkeleton rows={6} />
        : !data?.items.length ? <EmptyState icon={GitCompareArrows} title="No changes found" description="Changes are detected automatically when a new version or an amending circular is ingested." />
        : (
          <>
            <ul className="space-y-3">
              {data.items.map((c) => (
                <li key={c.id}>
                  <Link href={`/app/changes/${c.id}`} className="surface block p-4 transition-colors hover:border-primary/40">
                    <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                      <AuthorityBadge code={c.authority} />
                      <CategoryBadge category={c.category} />
                      <StatusBadge status={c.review_status} />
                      {c.explanation_source === "llm" && <Tag tone="info">AI explanation</Tag>}
                      <ConfidenceMeter value={c.confidence} className="ml-auto" />
                    </div>
                    <p className="mt-1.5 font-medium">{c.title}</p>
                    <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                      {c.document && <span className="truncate">Source: {c.document.document_number ?? c.document.title}</span>}
                      {c.updated_clause_ref && <span>Clause {c.updated_clause_ref}</span>}
                      <span>Published {formatDate(c.publication_date)}</span>
                      {c.effective_date && <span>Effective {formatDate(c.effective_date)}</span>}
                      {c.affected_entities.slice(0, 3).map((e) => <Tag key={e}>{humanize(e)}</Tag>)}
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
            <Pagination page={page} pageSize={20} total={data.total} onPage={(p) => set({ page: String(p) }, false)} />
          </>
        )}
    </div>
  );
}
