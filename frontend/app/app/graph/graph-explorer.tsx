"use client";

import { ArrowLeft, Crosshair, ExternalLink, Network, Search, Table2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";

import { GraphCanvas, GraphLegend, GraphTable, nodeText, type GEdge, type GNode } from "@/components/app/graph-canvas";
import { AuthorityBadge, StatusBadge } from "@/components/shared/badges";
import { PageHeader } from "@/components/shared/page-header";
import { EmptyState, ErrorState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { qs } from "@/lib/api";
import { humanize } from "@/lib/format";
import { useQueryState } from "@/lib/use-query-state";
import type { DocumentSummary, Paged } from "@/types";

const HIDDEN = new Set(["id", "label", "uid", "org"]);

export function GraphExplorer() {
  const { get, set } = useQueryState();
  const uid = get("uid");
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const [selected, setSelected] = useState<GNode | null>(null);
  const [asTable, setAsTable] = useState(false);
  const [trail, setTrail] = useState<string[]>([]);
  const { data: status } = useSWR<{ available: boolean; nodes: Record<string, number>; edges: Record<string, number> }>("/api/graph/status");
  const { data: results } = useSWR<Paged<DocumentSummary>>(term.length >= 2 ? `/api/documents${qs({ q: term, page_size: 8, sort: "relevance" })}` : null);
  const { data: recent } = useSWR<Paged<DocumentSummary>>(!uid ? "/api/documents?page_size=6&sort=updated_desc" : null);
  const { data, error, isLoading, mutate } = useSWR<{ nodes: GNode[]; edges: GEdge[] }>(uid ? `/api/graph/node${qs({ uid })}` : null);

  const go = (next: string) => {
    if (uid) setTrail((t) => [...t.slice(-9), uid]);
    setSelected(null);
    set({ uid: next });
  };
  const back = () => {
    const prev = trail[trail.length - 1];
    setTrail((t) => t.slice(0, -1));
    setSelected(null);
    set({ uid: prev ?? null });
  };
  const nodeTotal = status ? Object.values(status.nodes).reduce((a, b) => a + b, 0) : 0;
  const edgeTotal = status ? Object.values(status.edges).reduce((a, b) => a + b, 0) : 0;

  return (
    <div>
      <PageHeader title="Knowledge Graph" description="Explore regulations and their amendments, clauses, obligations, topics and entities. Each relationship carries evidence and a confidence score."
        actions={status && <p className="text-xs text-muted-foreground tabular">{status.available ? `${nodeTotal.toLocaleString("en-IN")} nodes · ${edgeTotal.toLocaleString("en-IN")} relationships` : "Graph unavailable"}</p>} />
      <div className="mb-4 flex flex-col gap-2 sm:flex-row">
        <form className="relative flex-1" onSubmit={(e) => { e.preventDefault(); setTerm(q); }} role="search">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} className="pl-9" placeholder="Find a regulation to start from (title or circular number)" aria-label="Find a regulation" />
        </form>
        {uid && trail.length > 0 && <Button variant="outline" onClick={back}><ArrowLeft className="size-4" />Back</Button>}
        {uid && <Button variant="outline" onClick={() => setAsTable((t) => !t)}><Table2 className="size-4" />{asTable ? "Diagram" : "Table"}</Button>}
      </div>
      {results && term && (
        <ul className="mb-4 divide-y rounded-lg border bg-card">
          {results.items.length === 0 && <li className="p-3 text-sm text-muted-foreground">No matching documents.</li>}
          {results.items.map((d) => (
            <li key={d.id}><button className="flex w-full items-center gap-2 p-3 text-left text-sm hover:bg-muted" onClick={() => { setTerm(""); go(`doc:${d.id}`); }}>
              <AuthorityBadge code={d.authority} /><span className="truncate">{d.title}</span></button></li>
          ))}
        </ul>
      )}
      {status && !status.available && <ErrorState error={new Error("The knowledge graph is temporarily unavailable. Document relationships are still visible on each document page.")} />}
      {!uid ? (
        <EmptyState icon={Network} title="Choose a starting point"
          description="Search for a regulation above, or open one of the recently updated documents."
          action={recent?.items.length ? (
            <div className="flex max-w-xl flex-col gap-1.5 text-left">
              {recent.items.map((d) => <button key={d.id} onClick={() => go(`doc:${d.id}`)} className="truncate rounded-md border bg-card px-3 py-2 text-sm hover:border-primary/40">{d.title}</button>)}
            </div>
          ) : undefined} />
      ) : error ? <ErrorState error={error} onRetry={() => mutate()} /> : isLoading || !data ? <Skeleton className="h-[520px]" /> : (
        <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
          <Card>
            <CardContent className="pt-6">
              {asTable ? <GraphTable nodes={data.nodes} edges={data.edges} /> : (
                <>
                  <GraphCanvas nodes={data.nodes} edges={data.edges} centerUid={uid} selectedId={selected?.id} onSelect={setSelected} height={520} />
                  <GraphLegend className="mt-2" />
                  <p className="mt-1 text-xs text-muted-foreground">Solid lines: AMENDS / SUPERSEDES and structural edges. Dashed: REFERENCES / RELATED_TO. Hover a line for evidence.</p>
                </>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-sm font-medium">{selected ? "Selected node" : "Node details"}</CardTitle></CardHeader>
            <CardContent>
              {!selected ? <p className="text-sm text-muted-foreground">Select a node to inspect it. Use “Explore from here” to move through the graph.</p> : (
                <div className="space-y-3 text-sm">
                  <p className="font-mono text-xs text-muted-foreground">{selected.label}</p>
                  <p className="font-medium">{nodeText(selected)}</p>
                  {selected.status && <StatusBadge status={String(selected.status)} />}
                  <dl className="space-y-1.5 text-xs">
                    {Object.entries(selected).filter(([k, v]) => !HIDDEN.has(k) && v !== null && v !== "" && k !== "title" && k !== "name").map(([k, v]) => (
                      <div key={k}><dt className="text-muted-foreground">{humanize(k)}</dt><dd className="break-words">{String(v).slice(0, 400)}</dd></div>
                    ))}
                  </dl>
                  <div className="flex flex-col gap-2 pt-2">
                    {selected.uid && selected.uid !== uid && <Button size="sm" onClick={() => go(String(selected.uid))}><Crosshair className="size-4" />Explore from here</Button>}
                    {typeof selected.document_id === "string" && (
                      <Button asChild size="sm" variant="outline"><Link href={`/app/explorer/${selected.document_id}`}><ExternalLink className="size-4" />Open document</Link></Button>
                    )}
                    {selected.uid?.startsWith("doc:") && typeof selected.document_id !== "string" && (
                      <Button asChild size="sm" variant="outline"><Link href={`/app/explorer/${selected.uid.slice(4)}`}><ExternalLink className="size-4" />Open document</Link></Button>
                    )}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
