"use client";

import { ArrowLeft, ArrowRight, GitCompareArrows, Loader2, Search } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { DiffLegend, SideBySide } from "@/components/app/diff-view";
import { useCan } from "@/components/app/me-context";
import { AuthorityBadge, CategoryBadge, ConfidenceMeter, Tag } from "@/components/shared/badges";
import { PageHeader } from "@/components/shared/page-header";
import { EmptyState, ErrorState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { api, ApiError, qs } from "@/lib/api";
import { CHANGE_CATEGORIES, formatDate, humanize } from "@/lib/format";
import type { DiffOp, DocumentDetail, DocumentSummary, Paged } from "@/types";

type ClauseRef = { clause_ref: string | null; text: string; page: number | null; chunk_id: string | null } | null;
type ChangeResult = {
  category: string; title: string; similarity: number; confidence: number; rationale: string; diff: DiffOp[];
  affected_entities: string[]; related_obligations: string[]; previous: ClauseRef; updated: ClauseRef;
  explanation: string | null; explanation_source: string; explanation_verified: boolean | null; explanation_quote?: string; uncertainty?: string; practical_impact?: string;
};
type CompareResult = { changes: ChangeResult[]; warnings: string[]; relation?: { type: string; confidence: number; evidence: string } | null; meta?: Record<string, unknown> };

function DocPicker({ label, docId, setDocId, versionId, setVersionId }: { label: string; docId: string; setDocId: (v: string) => void; versionId: string; setVersionId: (v: string) => void }) {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const { data: results } = useSWR<Paged<DocumentSummary>>(term.length >= 2 ? `/api/documents${qs({ q: term, page_size: 8, sort: "relevance" })}` : null);
  const { data: doc } = useSWR<DocumentDetail>(docId ? `/api/documents/${docId}` : null);
  useEffect(() => {
    if (doc && !doc.versions.some((v) => v.id === versionId)) setVersionId(doc.current_version_id ?? doc.versions[0]?.id ?? "");
  }, [doc, versionId, setVersionId]);
  return (
    <div className="space-y-2">
      <Label>{label}</Label>
      {doc ? (
        <div className="rounded-md border bg-card p-3">
          <div className="flex items-start gap-2">
            <AuthorityBadge code={doc.authority} />
            <p className="flex-1 text-sm font-medium leading-snug">{doc.title}</p>
            <button className="text-xs text-primary hover:underline" onClick={() => { setDocId(""); setVersionId(""); }}>Change</button>
          </div>
          <Select value={versionId} onValueChange={setVersionId}>
            <SelectTrigger className="mt-2 h-8" aria-label={`${label} version`}><SelectValue placeholder="Version" /></SelectTrigger>
            <SelectContent>{doc.versions.map((v) => <SelectItem key={v.id} value={v.id}>v{v.version_number} · {formatDate(v.created_at)}{v.is_current ? " (current)" : ""}</SelectItem>)}</SelectContent>
          </Select>
        </div>
      ) : (
        <div>
          <form className="relative" onSubmit={(e) => { e.preventDefault(); setTerm(q); }}>
            <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-8" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by title or circular number, press Enter" aria-label={`Search ${label}`} />
          </form>
          {results && (
            <ul className="mt-2 max-h-56 divide-y overflow-y-auto rounded-md border bg-card">
              {results.items.length === 0 && <li className="p-3 text-sm text-muted-foreground">No matches</li>}
              {results.items.map((d) => (
                <li key={d.id}><button className="w-full p-2.5 text-left text-sm hover:bg-muted" onClick={() => setDocId(d.id)}>
                  <span className="font-mono text-[11px] text-muted-foreground">{d.authority} {d.document_number}</span>
                  <span className="block truncate">{d.title}</span>
                </button></li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

export function Compare() {
  const can = useCan();
  const params = useSearchParams();
  const initialDoc = params.get("document") ?? "";
  const [prevDoc, setPrevDoc] = useState(initialDoc);
  const [prevVer, setPrevVer] = useState("");
  const [newDoc, setNewDoc] = useState(initialDoc);
  const [newVer, setNewVer] = useState("");
  const [explain, setExplain] = useState(true);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CompareResult | null>(null);
  const [filter, setFilter] = useState<string>("all");
  const { data: initial } = useSWR<DocumentDetail>(initialDoc ? `/api/documents/${initialDoc}` : null);

  useEffect(() => {
    // Same-document default: previous = second newest, updated = newest.
    if (initial && initial.versions.length > 1 && !prevVer && !newVer) {
      setNewVer(initial.versions[0].id);
      setPrevVer(initial.versions[1].id);
    }
  }, [initial, prevVer, newVer]);

  if (!can("changes.analyze")) return <ErrorState error={new ApiError(403, "forbidden")} />;

  const run = async () => {
    setBusy(true);
    setResult(null);
    try {
      const r = await api<CompareResult>("/api/changes/compare", { method: "POST", body: { previous_version_id: prevVer, updated_version_id: newVer, explain } });
      setResult(r);
      r.warnings?.forEach((w) => toast.warning(w));
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Comparison failed");
    } finally {
      setBusy(false);
    }
  };
  const shown = result?.changes.filter((c) => filter === "all" || c.category === filter) ?? [];

  return (
    <div>
      <Link href="/app/changes" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" /> Change Intelligence</Link>
      <PageHeader title="Compare versions" description="Compare two versions of a document, or an amending circular against the instruction it amends." />
      <Card className="mb-6">
        <CardContent className="grid items-end gap-4 pt-6 md:grid-cols-[1fr_auto_1fr]">
          <DocPicker label="Previous" docId={prevDoc} setDocId={setPrevDoc} versionId={prevVer} setVersionId={setPrevVer} />
          <ArrowRight className="mx-auto mb-3 hidden size-5 text-muted-foreground md:block" />
          <DocPicker label="Updated" docId={newDoc} setDocId={setNewDoc} versionId={newVer} setVersionId={setNewVer} />
          <div className="flex items-center gap-4 md:col-span-3">
            <label className="flex items-center gap-2 text-sm"><Switch checked={explain} onCheckedChange={setExplain} /> Generate AI explanations (verified against the text)</label>
            <Button className="ml-auto" onClick={run} disabled={busy || !prevVer || !newVer || prevVer === newVer}>
              {busy ? <Loader2 className="size-4 animate-spin" /> : <GitCompareArrows className="size-4" />}Compare
            </Button>
          </div>
          {prevVer && prevVer === newVer && <p className="text-xs text-destructive md:col-span-3">Choose two different versions.</p>}
        </CardContent>
      </Card>

      {busy && <p className="flex items-center gap-2 text-sm text-muted-foreground" aria-live="polite"><Loader2 className="size-4 animate-spin" />Aligning clauses and classifying changes…</p>}
      {result && (
        <div className="space-y-4">
          {result.relation && (
            <p className="rounded-md border bg-card px-3 py-2 text-sm">
              Recorded relationship: <span className="font-mono text-xs font-semibold">{result.relation.type}</span> ({Math.round(result.relation.confidence * 100)}% confidence)
              {result.relation.evidence && <span className="mt-1 block text-xs italic text-muted-foreground">“{result.relation.evidence}”</span>}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-sm font-medium tabular">{result.changes.length} change{result.changes.length === 1 ? "" : "s"} detected</p>
            <Select value={filter} onValueChange={setFilter}>
              <SelectTrigger className="h-8 w-56" aria-label="Filter category"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All categories</SelectItem>
                {CHANGE_CATEGORIES.map((c) => <SelectItem key={c} value={c}>{humanize(c)} ({result.changes.filter((x) => x.category === c).length})</SelectItem>)}
              </SelectContent>
            </Select>
            <div className="ml-auto"><DiffLegend /></div>
          </div>
          {!shown.length && <EmptyState title="No clause-level changes" description="The two versions have equivalent clause text, or no clauses could be aligned." />}
          {shown.map((c, i) => (
            <Card key={i}>
              <CardHeader className="space-y-2">
                <div className="flex flex-wrap items-center gap-2"><CategoryBadge category={c.category} /><ConfidenceMeter value={c.confidence} />
                  {c.explanation_source === "llm" && <Tag tone="info">AI explanation</Tag>}</div>
                <CardTitle className="text-sm font-medium">{c.title}</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                <SideBySide ops={c.diff}
                  previousMeta={[c.previous?.clause_ref && `Clause ${c.previous.clause_ref}`, c.previous?.page && `p. ${c.previous.page}`].filter(Boolean).join(" · ")}
                  updatedMeta={[c.updated?.clause_ref && `Clause ${c.updated.clause_ref}`, c.updated?.page && `p. ${c.updated.page}`].filter(Boolean).join(" · ")} />
                <p className="text-xs text-muted-foreground"><span className="font-medium">Classification rationale:</span> {c.rationale}</p>
                {c.explanation && (
                  <div className="rounded-md border border-sky-500/30 bg-sky-500/5 p-3 text-sm">
                    <p className="mb-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">AI-generated explanation {c.explanation_verified ? "· quote verified" : "· quote not verified"}</p>
                    <p>{c.explanation}</p>
                    {c.practical_impact && <p className="mt-1 text-muted-foreground">Practical impact: {c.practical_impact}</p>}
                    {c.uncertainty && <p className="mt-1 text-xs text-warning">Uncertainty: {c.uncertainty}</p>}
                  </div>
                )}
                {c.affected_entities.length > 0 && <div className="flex flex-wrap gap-1">{c.affected_entities.map((e) => <Tag key={e}>{humanize(e)}</Tag>)}</div>}
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
