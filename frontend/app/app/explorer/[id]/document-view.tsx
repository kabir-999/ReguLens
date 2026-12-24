"use client";

import { AlertTriangle, ArrowLeft, Download, ExternalLink, FileUp, GitCompareArrows, Lock, Network, Table2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { GraphCanvas, GraphLegend, GraphTable, type GEdge, type GNode } from "@/components/app/graph-canvas";
import { useCan } from "@/components/app/me-context";
import { UploadDialog } from "@/components/app/upload-dialog";
import { AuthorityBadge, ConfidenceMeter, StatusBadge, Tag } from "@/components/shared/badges";
import { Pagination } from "@/components/shared/pagination";
import { EmptyState, ErrorState, ListSkeleton } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { downloadFile, qs } from "@/lib/api";
import { formatBytes, formatDate, formatDateTime, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Chunk, DocumentDetail, Paged, Relationship } from "@/types";

function Meta({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 text-sm">{children}</dd>
    </div>
  );
}

function ChunkViewer({ doc, versionId, highlight }: { doc: DocumentDetail; versionId: string; highlight?: string | null }) {
  const [page, setPage] = useState(1);
  const located = useRef(false);
  const { data: loc } = useSWR<{ version_id: string; page: number }>(highlight ? `/api/documents/${doc.id}/chunks/${highlight}/locate` : null);
  useEffect(() => {
    if (loc && !located.current && loc.version_id === versionId) {
      located.current = true;
      setPage(loc.page);
    }
  }, [loc, versionId]);
  useEffect(() => {
    setPage((p) => (located.current ? p : 1));
  }, [versionId]);
  const { data, error, mutate } = useSWR<Paged<Chunk>>(`/api/documents/${doc.id}/versions/${versionId}/chunks${qs({ page, page_size: 50, highlight })}`);
  useEffect(() => {
    if (data && highlight) document.getElementById(`chunk-${highlight}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [data, highlight]);
  if (error) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (!data) return <ListSkeleton rows={6} />;
  if (!data.items.length) return <EmptyState title="No extracted text" description="This version has not been processed, or extraction failed. Check its status in the Versions tab." />;
  return (
    <div>
      <ol className="space-y-3">
        {data.items.map((c) => (
          <li key={c.id} id={`chunk-${c.id}`} className={cn("rounded-lg border bg-card p-4 scroll-mt-24", c.highlight && "border-primary ring-2 ring-primary/20")}>
            <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              {c.clause_ref && <Tag tone="accent">Clause {c.clause_ref}</Tag>}
              {c.section_ref && <Tag>Section {c.section_ref}</Tag>}
              {c.heading && <span className="font-medium text-foreground">{c.heading}</span>}
              {c.is_table && <Tag tone="info"><Table2 className="mr-1 size-3" />Table</Tag>}
              {c.injection_flag && (
                <Tag tone="warning"><AlertTriangle className="mr-1 size-3" />Contains instruction-like text — treated as data only</Tag>
              )}
              <span className="ml-auto tabular">{c.page_start ? `p. ${c.page_start}${c.page_end && c.page_end !== c.page_start ? `–${c.page_end}` : ""}` : ""}</span>
            </div>
            <p className={cn("whitespace-pre-wrap text-sm leading-relaxed text-foreground/90", c.is_table && "overflow-x-auto font-mono text-xs")}>{c.text}</p>
          </li>
        ))}
      </ol>
      <Pagination page={page} pageSize={50} total={data.total} onPage={setPage} />
    </div>
  );
}

function RelationshipList({ rels }: { rels: Relationship[] }) {
  if (!rels.length) return <EmptyState icon={Network} title="No relationships detected" description="ReguLens records amendments, supersessions and references only when the document text provides evidence." />;
  return (
    <ul className="divide-y rounded-lg border bg-card">
      {rels.map((r) => (
        <li key={r.id} className="p-4">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-mono text-xs font-semibold">{r.direction === "outgoing" ? r.relation : `${r.relation} (by)`}</span>
            {r.document ? (
              <Link href={`/app/explorer/${r.document.id}`} className="font-medium hover:text-primary">{r.document.title}</Link>
            ) : (
              <span className="text-muted-foreground">{r.reference} <Tag>Not yet indexed</Tag></span>
            )}
            {r.document && <StatusBadge status={r.document.status} />}
            <ConfidenceMeter value={r.confidence} className="ml-auto" />
          </div>
          {r.evidence && (
            <blockquote className="mt-2 border-l-2 border-primary/50 pl-3 text-xs italic text-muted-foreground">
              “{r.evidence}”{r.page ? ` — p. ${r.page}` : ""}
            </blockquote>
          )}
        </li>
      ))}
    </ul>
  );
}

function DocGraph({ docId }: { docId: string }) {
  const router = useRouter();
  const { data, error, mutate } = useSWR<{ nodes: GNode[]; edges: GEdge[]; source: string }>(`/api/graph/documents/${docId}`);
  const { data: chain } = useSWR<{ documents: { id: string; title: string; number: string | null; status: string; publication_date: string | null }[]; links: { source: string; target: string; type: string; confidence: number }[]; source: string }>(`/api/graph/documents/${docId}/amendment-chain`);
  const [table, setTable] = useState(false);
  if (error) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (!data) return <Skeleton className="h-96" />;
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <CardTitle className="text-sm font-medium">Connected entities</CardTitle>
          <div className="flex gap-2">
            <Button variant="ghost" size="sm" onClick={() => setTable((t) => !t)}>{table ? "Show diagram" : "Show as table"}</Button>
            <Button asChild variant="outline" size="sm"><Link href={`/app/graph?uid=doc:${docId}`}>Open in graph explorer</Link></Button>
          </div>
        </CardHeader>
        <CardContent>
          {data.nodes.length <= 1 ? (
            <p className="py-10 text-center text-sm text-muted-foreground">No graph connections yet. The graph is built when the document is ingested.</p>
          ) : table ? (
            <GraphTable nodes={data.nodes} edges={data.edges} />
          ) : (
            <>
              <GraphCanvas nodes={data.nodes} edges={data.edges} centerUid={`doc:${docId}`} height={420}
                onSelect={(n) => n.document_id && n.document_id !== docId ? router.push(`/app/explorer/${n.document_id}`) : n.uid && router.push(`/app/graph?uid=${encodeURIComponent(n.uid)}`)} />
              <GraphLegend className="mt-2" />
            </>
          )}
        </CardContent>
      </Card>
      {chain && chain.documents.length > 1 && (
        <Card>
          <CardHeader><CardTitle className="text-sm font-medium">Amendment chain</CardTitle></CardHeader>
          <CardContent>
            <ol className="space-y-2">
              {[...chain.documents].sort((a, b) => (a.publication_date ?? "").localeCompare(b.publication_date ?? "")).map((d) => (
                <li key={d.id} className="flex items-center gap-3 text-sm">
                  <span className="w-24 shrink-0 text-xs text-muted-foreground tabular">{formatDate(d.publication_date)}</span>
                  <Link href={`/app/explorer/${d.id}`} className={cn("flex-1 truncate hover:text-primary", d.id === docId && "font-semibold")}>{d.title}</Link>
                  <StatusBadge status={d.status} />
                </li>
              ))}
            </ol>
            {chain.source !== "age" && <p className="mt-3 text-xs text-muted-foreground">Computed from relational records (graph temporarily unavailable).</p>}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

export function DocumentView({ id }: { id: string }) {
  const can = useCan();
  const params = useSearchParams();
  const highlight = params.get("chunk");
  const { data: doc, error, mutate } = useSWR<DocumentDetail>(`/api/documents/${id}`);
  const [versionId, setVersionId] = useState<string | null>(null);
  const [tab, setTab] = useState(highlight ? "content" : "overview");
  const [uploadOpen, setUploadOpen] = useState(false);
  const { data: loc } = useSWR<{ version_id: string }>(highlight ? `/api/documents/${id}/chunks/${highlight}/locate` : null);

  useEffect(() => {
    if (!doc) return;
    if (loc?.version_id) setVersionId(loc.version_id);
    else if (!versionId) setVersionId(doc.current_version_id ?? doc.versions[0]?.id ?? null);
  }, [doc, loc, versionId]);

  if (error) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (!doc) return <div className="space-y-4"><Skeleton className="h-24" /><Skeleton className="h-96" /></div>;

  const current = doc.versions.find((v) => v.is_current) ?? doc.versions[0];
  const download = async (vid: string, n: number) => {
    try {
      await downloadFile(`/api/documents/${doc.id}/versions/${vid}/download`, `document-v${n}.pdf`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Download failed");
    }
  };

  return (
    <div>
      <Link href="/app/explorer" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" /> Regulatory Explorer
      </Link>
      <div className="mb-6 flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <AuthorityBadge code={doc.authority} />
            <span>{humanize(doc.document_type)}</span>
            {doc.document_number && <span className="font-mono">{doc.document_number}</span>}
            <StatusBadge status={doc.status} />
            {doc.visibility === "organization" && <Tag tone="accent"><Lock className="mr-1 size-3" />Private to your organization</Tag>}
          </div>
          <h1 className="mt-2 text-xl font-semibold tracking-tight text-balance sm:text-2xl">{doc.title}</h1>
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          {doc.source_url && (
            <Button asChild variant="outline" size="sm">
              <a href={doc.source_url} target="_blank" rel="noopener noreferrer nofollow">Official source <ExternalLink className="size-3.5" /></a>
            </Button>
          )}
          {current && <Button variant="outline" size="sm" onClick={() => download(current.id, current.version_number)}><Download className="size-3.5" />Download PDF</Button>}
          {can("documents.upload") && (doc.visibility === "organization" || can("documents.manage_global")) && (
            <Button variant="outline" size="sm" onClick={() => setUploadOpen(true)}><FileUp className="size-3.5" />Upload new version</Button>
          )}
          {can("changes.analyze") && doc.versions.length > 1 && (
            <Button asChild size="sm"><Link href={`/app/changes/compare?document=${doc.id}`}><GitCompareArrows className="size-3.5" />Compare versions</Link></Button>
          )}
        </div>
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="content">Content</TabsTrigger>
          <TabsTrigger value="versions">Versions ({doc.versions.length})</TabsTrigger>
          <TabsTrigger value="related">Related ({doc.relationships.length})</TabsTrigger>
          {can("graph.read") && <TabsTrigger value="graph">Graph</TabsTrigger>}
        </TabsList>

        <TabsContent value="overview" className="mt-4">
          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader><CardTitle className="text-sm font-medium">Document details</CardTitle></CardHeader>
              <CardContent>
                <dl className="grid gap-4 sm:grid-cols-2">
                  <Meta label="Issuing authority">{doc.authority_name}</Meta>
                  <Meta label="Document number">{doc.document_number ?? "—"}</Meta>
                  <Meta label="Publication date">{formatDate(doc.publication_date)}</Meta>
                  <Meta label="Effective date">
                    {doc.effective_date ? formatDate(doc.effective_date) : <span className="text-muted-foreground">Not explicitly stated</span>}
                  </Meta>
                  <Meta label="Current version">v{current?.version_number ?? "—"} · {current?.page_count ?? "?"} pages</Meta>
                  <Meta label="Last updated">{formatDateTime(doc.updated_at)}</Meta>
                </dl>
                {doc.effective_date_evidence && (
                  <blockquote className="mt-4 border-l-2 border-primary/50 pl-3 text-xs italic text-muted-foreground">
                    Effective date evidence: “{doc.effective_date_evidence}”
                  </blockquote>
                )}
                {doc.topics.length > 0 && (
                  <div className="mt-4 flex flex-wrap gap-1.5">{doc.topics.map((t) => <Link key={t} href={`/app/explorer?topic=${t}`}><Tag>{humanize(t)}</Tag></Link>)}</div>
                )}
              </CardContent>
            </Card>
            <Card>
              <CardHeader><CardTitle className="text-sm font-medium">At a glance</CardTitle></CardHeader>
              <CardContent className="space-y-3 text-sm">
                <div className="flex justify-between"><span className="text-muted-foreground">Relationships</span><span className="tabular">{doc.relationships.length}</span></div>
                <div className="flex justify-between"><span className="text-muted-foreground">Detected changes</span>
                  <Link href={`/app/changes?document_id=${doc.id}`} className="tabular text-primary hover:underline">{doc.change_count}</Link></div>
                <div className="flex justify-between"><span className="text-muted-foreground">Versions</span><span className="tabular">{doc.versions.length}</span></div>
                {Array.isArray(doc.metadata?.deadlines) && (doc.metadata.deadlines as unknown[]).length > 0 && (
                  <div className="flex justify-between"><span className="text-muted-foreground">Dated statements</span><span className="tabular">{(doc.metadata.deadlines as unknown[]).length}</span></div>
                )}
              </CardContent>
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="content" className="mt-4">
          {doc.versions.length > 1 && (
            <div className="mb-3 flex items-center gap-2">
              <span className="text-sm text-muted-foreground">Version</span>
              <Select value={versionId ?? undefined} onValueChange={setVersionId}>
                <SelectTrigger className="h-8 w-56" aria-label="Version"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {doc.versions.map((v) => <SelectItem key={v.id} value={v.id}>v{v.version_number} · {formatDate(v.created_at)}{v.is_current ? " (current)" : ""}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
          )}
          {versionId ? <ChunkViewer doc={doc} versionId={versionId} highlight={highlight} /> : <EmptyState title="No versions" />}
        </TabsContent>

        <TabsContent value="versions" className="mt-4">
          <div className="overflow-x-auto rounded-lg border bg-card">
            <table className="w-full text-sm">
              <thead className="border-b bg-muted/40 text-left text-xs text-muted-foreground">
                <tr>
                  <th className="px-4 py-2 font-medium">Version</th><th className="px-4 py-2 font-medium">Ingested</th><th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Size</th><th className="px-4 py-2 font-medium">Extraction</th><th className="px-4 py-2 font-medium">SHA-256</th><th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y">
                {doc.versions.map((v) => (
                  <tr key={v.id}>
                    <td className="px-4 py-2.5 font-medium">v{v.version_number} {v.is_current && <Tag tone="success">Current</Tag>}</td>
                    <td className="px-4 py-2.5 text-muted-foreground">{formatDateTime(v.created_at)}</td>
                    <td className="px-4 py-2.5"><StatusBadge status={v.status} />{v.security_flags.length > 0 && <Tag tone="warning" className="ml-1">{v.security_flags.length} security flag(s)</Tag>}</td>
                    <td className="px-4 py-2.5 tabular text-muted-foreground">{formatBytes(v.file_size)}</td>
                    <td className="px-4 py-2.5 text-muted-foreground">{humanize(v.extraction_method)}</td>
                    <td className="px-4 py-2.5 font-mono text-xs text-muted-foreground" title={v.content_hash}>{v.content_hash.slice(0, 12)}…</td>
                    <td className="px-4 py-2.5 text-right">
                      <Button variant="ghost" size="sm" onClick={() => download(v.id, v.version_number)} aria-label={`Download version ${v.version_number}`}><Download className="size-3.5" /></Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-muted-foreground">Older versions are never overwritten; each ingestion with different content creates a new version.</p>
        </TabsContent>

        <TabsContent value="related" className="mt-4"><RelationshipList rels={doc.relationships} /></TabsContent>
        {can("graph.read") && <TabsContent value="graph" className="mt-4"><DocGraph docId={doc.id} /></TabsContent>}
      </Tabs>
      <UploadDialog open={uploadOpen} onOpenChange={setUploadOpen} onUploaded={() => mutate()}
        target={{ id: doc.id, title: doc.title, authority: doc.authority, visibility: doc.visibility }} />
    </div>
  );
}
