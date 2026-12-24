"use client";

import { ExternalLink, FileText, Filter, Lock, Search, Sparkles, Upload, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import useSWR from "swr";

import { useCan } from "@/components/app/me-context";
import { AuthorityBadge, StatusBadge, Tag } from "@/components/shared/badges";
import { PageHeader } from "@/components/shared/page-header";
import { Pagination } from "@/components/shared/pagination";
import { EmptyState, ErrorState, ListSkeleton } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, qs } from "@/lib/api";
import { UploadDialog } from "@/components/app/upload-dialog";
import { formatDate, humanize } from "@/lib/format";
import { useQueryState } from "@/lib/use-query-state";
import type { Citation, DocumentSummary, Paged } from "@/types";

type Facets = {
  topics: { value: string; count: number }[];
  document_types: { value: string; count: number }[];
  authorities: { value: string; name: string; count: number }[];
  statuses: string[];
};

function Filters() {
  const { get, getAll, set } = useQueryState();
  const { data: facets } = useSWR<Facets>("/api/documents/facets");
  const toggle = (key: string, value: string) => {
    const cur = getAll(key);
    set({ [key]: cur.includes(value) ? cur.filter((v) => v !== value) : [...cur, value] });
  };
  return (
    <div className="space-y-6 text-sm">
      <fieldset>
        <legend className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Authority</legend>
        {facets?.authorities.map((a) => (
          <label key={a.value} className="flex items-center gap-2 py-1">
            <Checkbox checked={getAll("authority").includes(a.value)} onCheckedChange={() => toggle("authority", a.value)} />
            <span className="flex-1">{a.value}</span>
            <span className="text-xs text-muted-foreground tabular">{a.count}</span>
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Document type</legend>
        {facets?.document_types.map((t) => (
          <label key={t.value} className="flex items-center gap-2 py-1">
            <Checkbox checked={getAll("document_type").includes(t.value)} onCheckedChange={() => toggle("document_type", t.value)} />
            <span className="flex-1">{humanize(t.value)}</span>
            <span className="text-xs text-muted-foreground tabular">{t.count}</span>
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Status</legend>
        {facets?.statuses.map((s) => (
          <label key={s} className="flex items-center gap-2 py-1">
            <Checkbox checked={getAll("status").includes(s)} onCheckedChange={() => toggle("status", s)} />
            <span>{humanize(s)}</span>
          </label>
        ))}
      </fieldset>
      <div className="space-y-1.5">
        <Label htmlFor="f-topic" className="text-xs uppercase tracking-wide text-muted-foreground">Topic</Label>
        <Select value={get("topic") || "any"} onValueChange={(v) => set({ topic: v === "any" ? null : v })}>
          <SelectTrigger id="f-topic"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="any">Any topic</SelectItem>
            {facets?.topics.map((t) => <SelectItem key={t.value} value={t.value}>{humanize(t.value)} ({t.count})</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="f-num" className="text-xs uppercase tracking-wide text-muted-foreground">Document number</Label>
        <Input id="f-num" defaultValue={get("document_number")} placeholder="e.g. RBI/2024-25/" maxLength={200}
          onKeyDown={(e) => e.key === "Enter" && set({ document_number: (e.target as HTMLInputElement).value })}
          onBlur={(e) => e.target.value !== get("document_number") && set({ document_number: e.target.value })} />
      </div>
      {(["published", "effective"] as const).map((k) => (
        <fieldset key={k} className="space-y-1.5">
          <legend className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{k === "published" ? "Publication date" : "Effective date"}</legend>
          <div className="grid grid-cols-2 gap-2">
            <Input type="date" aria-label={`${k} from`} value={get(`${k}_from`)} onChange={(e) => set({ [`${k}_from`]: e.target.value })} />
            <Input type="date" aria-label={`${k} to`} value={get(`${k}_to`)} onChange={(e) => set({ [`${k}_to`]: e.target.value })} />
          </div>
        </fieldset>
      ))}
      <div className="space-y-1.5">
        <Label className="text-xs uppercase tracking-wide text-muted-foreground">Visibility</Label>
        <Select value={get("visibility") || "all"} onValueChange={(v) => set({ visibility: v === "all" ? null : v })}>
          <SelectTrigger aria-label="Visibility"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All documents</SelectItem>
            <SelectItem value="public">Public regulatory corpus</SelectItem>
            <SelectItem value="organization">My organization&apos;s uploads</SelectItem>
          </SelectContent>
        </Select>
      </div>
    </div>
  );
}

const FILTER_KEYS = ["authority", "document_type", "status", "topic", "document_number", "published_from", "published_to", "effective_from", "effective_to", "visibility"];

function DocRow({ d }: { d: DocumentSummary }) {
  return (
    <li className="surface p-4 transition-colors hover:border-primary/40">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <AuthorityBadge code={d.authority} />
        <span>{humanize(d.document_type)}</span>
        {d.document_number && <span className="font-mono">{d.document_number}</span>}
        <StatusBadge status={d.status} />
        {d.visibility === "organization" && <Tag tone="accent"><Lock className="mr-1 size-3" />Private</Tag>}
      </div>
      <Link href={`/app/explorer/${d.id}`} className="mt-1.5 block font-medium leading-snug hover:text-primary">{d.title}</Link>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span>Published {formatDate(d.publication_date)}</span>
        {d.effective_date && <span>Effective {formatDate(d.effective_date)}</span>}
        <span>{d.version_count ?? 0} version{d.version_count === 1 ? "" : "s"}</span>
        {d.topics.slice(0, 3).map((t) => <Tag key={t}>{humanize(t)}</Tag>)}
        {d.source_url && (
          <a href={d.source_url} target="_blank" rel="noopener noreferrer nofollow" className="ml-auto inline-flex items-center gap-1 hover:text-primary">
            Official source <ExternalLink className="size-3" />
          </a>
        )}
      </div>
    </li>
  );
}

type SemanticResult = { results: Citation[]; timings_ms: Record<string, number>; reranker: string; embedder: string; warnings: string[] };

function SemanticResults({ query, authorities, types }: { query: string; authorities: string[]; types: string[] }) {
  const { data, error, isLoading, mutate } = useSWR<SemanticResult>(
    query.length >= 2 ? ["semantic", query, authorities.join(","), types.join(",")] : null,
    () => api<SemanticResult>("/api/documents/semantic-search", { method: "POST", body: { query, authorities, document_types: types, limit: 20 } }),
  );
  if (query.length < 2) return <EmptyState icon={Sparkles} title="Describe what you're looking for" description="Semantic search finds passages by meaning — e.g. “time limit for reporting cyber incidents”." />;
  if (error) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (isLoading || !data) return <ListSkeleton rows={6} />;
  if (!data.results.length) return <EmptyState title="No matching passages" description="Try different wording or remove filters." />;
  return (
    <div>
      <p className="mb-3 text-xs text-muted-foreground">
        {data.results.length} passages · hybrid retrieval ({data.embedder}, reranked by {data.reranker}) · {Math.round(data.timings_ms.total ?? 0)} ms
      </p>
      {data.warnings.map((w) => <p key={w} className="mb-2 rounded-md bg-warning/10 px-3 py-2 text-xs text-warning">{w}</p>)}
      <ul className="space-y-3">
        {data.results.map((c) => (
          <li key={c.chunk_id} className="surface p-4">
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <AuthorityBadge code={c.authority} />
              {c.document_number && <span className="font-mono">{c.document_number}</span>}
              {c.clause_ref && <Tag tone="accent">Clause {c.clause_ref}</Tag>}
              {c.page_start && <span>p. {c.page_start}{c.page_end && c.page_end !== c.page_start ? `–${c.page_end}` : ""}</span>}
              {c.injection_flag && <Tag tone="warning">Contains instruction-like text</Tag>}
            </div>
            <Link href={`/app/explorer/${c.document_id}?chunk=${c.chunk_id}`} className="mt-1 block font-medium hover:text-primary">{c.title}</Link>
            <p className="mt-2 line-clamp-4 text-sm text-foreground/80">{c.excerpt}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Explorer() {
  const can = useCan();
  const { get, getAll, set, params } = useQueryState();
  const mode = get("mode") === "semantic" ? "semantic" : "keyword";
  const [q, setQ] = useState(get("q"));
  const [uploadOpen, setUploadOpen] = useState(false);
  useEffect(() => {
    setQ(get("q"));
  }, [get]);
  const page = Number(get("page") || 1);

  const listParams = {
    q: get("q"), authority: getAll("authority"), document_type: getAll("document_type"), status: getAll("status"),
    topic: get("topic"), document_number: get("document_number"), published_from: get("published_from"),
    published_to: get("published_to"), effective_from: get("effective_from"), effective_to: get("effective_to"),
    visibility: get("visibility"), sort: get("sort") || (get("q") ? "relevance" : "published_desc"), page, page_size: 20,
  };
  const { data, error, isLoading, mutate } = useSWR<Paged<DocumentSummary>>(mode === "keyword" ? `/api/documents${qs(listParams)}` : null, { keepPreviousData: true });
  const activeFilters = FILTER_KEYS.filter((k) => params.getAll(k).length > 0);

  return (
    <div>
      <PageHeader
        title="Regulatory Explorer"
        description="Search the indexed regulatory library. Every document links to its official source."
        actions={can("documents.upload") && <Button variant="outline" onClick={() => setUploadOpen(true)}><Upload className="size-4" />Upload document</Button>}
      />
      <div className="mb-4 flex flex-col gap-3 sm:flex-row">
        <form className="relative flex-1" onSubmit={(e) => { e.preventDefault(); set({ q }); }} role="search">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input value={q} onChange={(e) => setQ(e.target.value)} maxLength={mode === "semantic" ? 1000 : 300} className="h-10 pl-9"
            placeholder={mode === "semantic" ? "Describe a requirement in plain language…" : "Search titles, circular numbers and full text…"} aria-label="Search regulations" />
        </form>
        <Tabs value={mode} onValueChange={(v) => set({ mode: v === "semantic" ? "semantic" : null })}>
          <TabsList className="h-10">
            <TabsTrigger value="keyword"><Search className="size-3.5" />Full-text</TabsTrigger>
            <TabsTrigger value="semantic"><Sparkles className="size-3.5" />Semantic</TabsTrigger>
          </TabsList>
        </Tabs>
        <Sheet>
          <SheetTrigger asChild>
            <Button variant="outline" className="h-10 lg:hidden"><Filter className="size-4" />Filters{activeFilters.length ? ` (${activeFilters.length})` : ""}</Button>
          </SheetTrigger>
          <SheetContent side="left" className="overflow-y-auto">
            <SheetHeader><SheetTitle>Filters</SheetTitle></SheetHeader>
            <div className="px-4 pb-6"><Filters /></div>
          </SheetContent>
        </Sheet>
      </div>
      <div className="grid gap-6 lg:grid-cols-[240px_1fr]">
        <aside className="hidden lg:block" aria-label="Filters"><Filters /></aside>
        <section className="min-w-0">
          {activeFilters.length > 0 && (
            <div className="mb-3 flex flex-wrap items-center gap-2">
              {activeFilters.map((k) => (
                <button key={k} onClick={() => set({ [k]: null })} className="inline-flex items-center gap-1 rounded-full border bg-card px-2.5 py-0.5 text-xs hover:bg-muted">
                  {humanize(k)}: {params.getAll(k).map(humanize).join(", ")} <X className="size-3" />
                </button>
              ))}
              <button className="text-xs text-primary hover:underline" onClick={() => set(Object.fromEntries(FILTER_KEYS.map((k) => [k, null])))}>Clear all</button>
            </div>
          )}
          {mode === "semantic" ? (
            <SemanticResults query={get("q")} authorities={getAll("authority")} types={getAll("document_type")} />
          ) : (
            <>
              <div className="mb-3 flex items-center justify-between">
                <p className="text-sm text-muted-foreground tabular">{data ? `${data.total.toLocaleString("en-IN")} documents` : " "}</p>
                <Select value={listParams.sort} onValueChange={(v) => set({ sort: v })}>
                  <SelectTrigger className="h-8 w-44" aria-label="Sort"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {get("q") && <SelectItem value="relevance">Most relevant</SelectItem>}
                    <SelectItem value="published_desc">Newest published</SelectItem>
                    <SelectItem value="published_asc">Oldest published</SelectItem>
                    <SelectItem value="updated_desc">Recently updated</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              {error ? <ErrorState error={error} onRetry={() => mutate()} />
                : isLoading && !data ? <ListSkeleton rows={8} />
                : !data?.items.length ? (
                  <EmptyState icon={FileText} title={get("q") || activeFilters.length ? "No documents match" : "The library is empty"}
                    description={get("q") || activeFilters.length ? "Adjust your search or filters, or try semantic search." : "Documents appear once ingestion has run."} />
                ) : (
                  <>
                    <ul className="space-y-3">{data.items.map((d) => <DocRow key={d.id} d={d} />)}</ul>
                    <Pagination page={page} pageSize={20} total={data.total} onPage={(p) => set({ page: String(p) }, false)} />
                  </>
                )}
            </>
          )}
        </section>
      </div>
      <UploadDialog open={uploadOpen} onOpenChange={setUploadOpen} onUploaded={() => mutate()} />
    </div>
  );
}
