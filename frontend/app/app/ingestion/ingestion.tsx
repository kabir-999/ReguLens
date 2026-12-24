"use client";

import { Activity, ExternalLink, Loader2, Network, RefreshCw, RotateCcw, ShieldOff, Upload } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { useCan } from "@/components/app/me-context";
import { StatusBadge, Tag } from "@/components/shared/badges";
import { Confirm } from "@/components/shared/confirm";
import { PageHeader } from "@/components/shared/page-header";
import { Pagination } from "@/components/shared/pagination";
import { CardsSkeleton, EmptyState, ErrorState, ListSkeleton } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, ApiError, qs } from "@/lib/api";
import { formatDateTime, humanize, pct, relativeTime } from "@/lib/format";
import { useQueryState } from "@/lib/use-query-state";

import { UploadDialog } from "@/components/app/upload-dialog";

type Overview = {
  counts: Record<string, number>; last_7_days: Record<string, number>; success_rate_7d: number | null;
  extraction_errors: number; ocr_documents: number; can_run_discovery: boolean;
  sources: { code: string; name: string; website: string; automated: boolean; reason: string | null; last_synced_at: string | null }[];
};
type Job = { id: string; job_type: string; status: string; source_url: string | null; title: string | null; attempts: number; max_attempts: number; error: string | null; result: Record<string, unknown> | null; document_id: string | null; created_at: string; finished_at: string | null; scope: string };

function Stat({ label, value, tone }: { label: string; value: React.ReactNode; tone?: string }) {
  return <div className="surface p-4"><p className="text-xs text-muted-foreground">{label}</p><p className={`mt-2 text-2xl font-semibold tabular ${tone ?? ""}`}>{value}</p></div>;
}

export function Ingestion() {
  const can = useCan();
  const { get, set } = useQueryState();
  const [uploadOpen, setUploadOpen] = useState(get("upload") === "1");
  const [discovering, setDiscovering] = useState<string | null>(null);
  const page = Number(get("page") || 1);
  const { data: ov, error: ovErr, mutate: mutOv } = useSWR<Overview>("/api/ingestion/overview", { refreshInterval: 15000 });
  const { data: jobs, error: jErr, mutate: mutJobs } = useSWR<{ items: Job[]; total: number }>(`/api/ingestion/jobs${qs({ status: get("status") ? [get("status")] : [], job_type: get("job_type"), page, page_size: 25 })}`, {
    refreshInterval: (d) => (d?.items.some((j) => j.status === "queued" || j.status === "running") ? 4000 : 20000), keepPreviousData: true,
  });
  const refresh = () => { mutOv(); mutJobs(); };

  const discover = async (code: string) => {
    setDiscovering(code);
    try {
      await api("/api/ingestion/discover", { method: "POST", body: { authority: code, limit: 10 } });
      toast.success(`Discovery queued for ${code}`);
      refresh();
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Could not start discovery");
    } finally {
      setDiscovering(null);
    }
  };
  const retry = async (id: string) => {
    try { await api(`/api/ingestion/jobs/${id}/retry`, { method: "POST" }); toast.success("Job re-queued"); refresh(); }
    catch (e) { toast.error(e instanceof ApiError ? e.message : "Retry failed"); }
  };

  return (
    <div>
      <PageHeader title="Ingestion" description="Discovery from official regulator feeds and manual uploads. Every fetch respects robots rules and rate limits; content hashing prevents duplicates."
        actions={<>
          <Button variant="ghost" size="sm" onClick={refresh} aria-label="Refresh"><RefreshCw className="size-4" /></Button>
          {can("admin.system") && (
            <Confirm title="Rebuild the knowledge graph?" description="The graph projection will be rebuilt from the relational records. This runs in the background and can take several minutes." confirmLabel="Queue rebuild"
              onConfirm={async () => { try { await api("/api/ingestion/graph/rebuild", { method: "POST" }); toast.success("Graph rebuild queued"); refresh(); } catch (e) { toast.error(e instanceof ApiError ? e.message : "Failed"); } }}
              trigger={<Button variant="outline"><Network className="size-4" />Rebuild graph</Button>} />
          )}
          {can("documents.upload") && <Button onClick={() => setUploadOpen(true)}><Upload className="size-4" />Upload document</Button>}
        </>} />

      {ovErr ? <ErrorState error={ovErr} onRetry={() => mutOv()} /> : !ov ? <CardsSkeleton count={6} /> : (
        <>
          <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <Stat label="Successful" value={ov.counts.succeeded ?? 0} />
            <Stat label="Failed" value={ov.counts.failed ?? 0} tone={(ov.counts.failed ?? 0) > 0 ? "text-destructive" : ""} />
            <Stat label="In progress" value={(ov.counts.queued ?? 0) + (ov.counts.running ?? 0)} />
            <Stat label="Duplicates skipped" value={ov.counts.duplicate ?? 0} />
            <Stat label="Extraction errors" value={ov.extraction_errors} />
            <Stat label="Success rate (7 days)" value={pct(ov.success_rate_7d)} />
          </div>
          <div className="mt-6 grid gap-4 md:grid-cols-3">
            {ov.sources.map((s) => (
              <Card key={s.code}>
                <CardHeader className="pb-2">
                  <div className="flex items-center justify-between"><CardTitle className="font-mono text-sm">{s.code}</CardTitle>
                    {s.automated ? <Tag tone="success">Automated feed</Tag> : <Tag tone="warning"><ShieldOff className="mr-1 size-3" />Upload only</Tag>}</div>
                  <p className="text-xs text-muted-foreground">{s.name}</p>
                </CardHeader>
                <CardContent className="space-y-3 text-sm">
                  <p className="text-muted-foreground">Last sync: <span className="text-foreground">{s.last_synced_at ? relativeTime(s.last_synced_at) : "Never"}</span></p>
                  {!s.automated && s.reason && <p className="text-xs text-muted-foreground">{s.reason}</p>}
                  <div className="flex items-center gap-2">
                    {s.automated && ov.can_run_discovery && (
                      <Button size="sm" variant="outline" onClick={() => discover(s.code)} disabled={discovering === s.code}>
                        {discovering === s.code ? <Loader2 className="size-4 animate-spin" /> : <Activity className="size-4" />}Run discovery
                      </Button>
                    )}
                    <a href={s.website} target="_blank" rel="noopener noreferrer nofollow" className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">Website <ExternalLink className="size-3" /></a>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        </>
      )}

      <div className="mt-8 mb-3 flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-sm font-medium">Jobs</h2>
        <Select value={get("status") || "all"} onValueChange={(v) => set({ status: v === "all" ? null : v })}>
          <SelectTrigger className="h-8 w-36" aria-label="Job status"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="all">Any status</SelectItem>{["queued", "running", "succeeded", "failed", "duplicate", "skipped"].map((s) => <SelectItem key={s} value={s}>{humanize(s)}</SelectItem>)}</SelectContent>
        </Select>
        <Select value={get("job_type") || "all"} onValueChange={(v) => set({ job_type: v === "all" ? null : v })}>
          <SelectTrigger className="h-8 w-40" aria-label="Job type"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="all">Any type</SelectItem>{["discover", "ingest_url", "ingest_upload", "graph_rebuild", "reindex"].map((s) => <SelectItem key={s} value={s}>{humanize(s)}</SelectItem>)}</SelectContent>
        </Select>
      </div>
      {jErr ? <ErrorState error={jErr} onRetry={() => mutJobs()} /> : !jobs ? <ListSkeleton /> : !jobs.items.length ? (
        <EmptyState title="No jobs" description="Run discovery or upload a document to start ingestion." />
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border bg-card">
            <table className="w-full text-sm">
              <thead className="border-b bg-muted/40 text-left text-xs text-muted-foreground">
                <tr><th className="px-4 py-2 font-medium">Job</th><th className="px-4 py-2 font-medium">Status</th><th className="px-4 py-2 font-medium">Attempts</th><th className="px-4 py-2 font-medium">Created</th><th className="px-4 py-2 font-medium">Finished</th><th className="px-4 py-2" /></tr>
              </thead>
              <tbody className="divide-y">
                {jobs.items.map((j) => (
                  <tr key={j.id} className="align-top">
                    <td className="max-w-md px-4 py-2.5">
                      <p className="font-medium">{humanize(j.job_type)} {j.scope === "organization" && <Tag tone="accent">Private</Tag>}</p>
                      {j.title && <p className="truncate text-xs text-muted-foreground">{j.title}</p>}
                      {j.source_url && <a href={j.source_url} target="_blank" rel="noopener noreferrer nofollow" className="block truncate text-xs text-muted-foreground hover:text-foreground">{j.source_url}</a>}
                      {j.error && <p className="mt-1 line-clamp-2 text-xs text-destructive">{j.error}</p>}
                      {j.result && typeof j.result.discovered === "number" && <p className="text-xs text-muted-foreground">{String(j.result.discovered)} discovered · {String(j.result.queued ?? 0)} queued</p>}
                    </td>
                    <td className="px-4 py-2.5"><span className="inline-flex items-center gap-1.5">{j.status === "running" && <Loader2 className="size-3 animate-spin" />}<StatusBadge status={j.status} /></span></td>
                    <td className="px-4 py-2.5 tabular text-muted-foreground">{j.attempts}/{j.max_attempts}</td>
                    <td className="px-4 py-2.5 text-muted-foreground">{formatDateTime(j.created_at)}</td>
                    <td className="px-4 py-2.5 text-muted-foreground">{formatDateTime(j.finished_at)}</td>
                    <td className="px-4 py-2.5 text-right">
                      {j.document_id && <Button asChild variant="ghost" size="sm"><Link href={`/app/explorer/${j.document_id}`}>Open</Link></Button>}
                      {j.status === "failed" && <Button variant="ghost" size="sm" onClick={() => retry(j.id)}><RotateCcw className="size-3.5" />Retry</Button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination page={page} pageSize={25} total={jobs.total} onPage={(p) => set({ page: String(p) }, false)} />
        </>
      )}
      <UploadDialog open={uploadOpen} onOpenChange={(o) => { setUploadOpen(o); if (!o && get("upload")) set({ upload: null }); }} onUploaded={refresh} />
    </div>
  );
}
