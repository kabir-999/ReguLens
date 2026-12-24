"use client";

import { AlertTriangle, ArrowLeft, Download, ExternalLink, Loader2, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { useCan, useMe } from "@/components/app/me-context";
import { AuthorityBadge, CategoryBadge, ConfidenceMeter, StatusBadge, Tag } from "@/components/shared/badges";
import { Confirm } from "@/components/shared/confirm";
import { ErrorState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, downloadFile } from "@/lib/api";
import { formatDate, formatDateTime, humanize, pct } from "@/lib/format";

type Cite = { source_id?: string; document_id: string | null; title: string | null; document_number: string | null; authority: string | null; version_number: number | null; clause_ref: string | null; page: number | null; source_url: string | null };
type Item = Record<string, unknown> & { source_id?: string; citation?: Cite; confidence?: number };
type Section = { heading: string; kind: "evidence" | "recommendation" | "context" | string; body?: string; items?: Item[] };
type Report = {
  id: string; title: string; report_type: string; created_at: string;
  content: {
    title: string; generated_at: string;
    executive_summary: { text: string | null; source: string; label: string; verification?: { status: string } | null };
    sections: Section[]; sources: Cite[]; confidence: { average_finding_confidence: number | null; summary_verification: string | null };
    warnings: string[]; disclaimer: string;
  };
};

const str = (v: unknown) => (typeof v === "string" && v ? v : null);

function ItemView({ it, kind }: { it: Item; kind: string }) {
  const quote = str(it.quote) ?? str(it.updated_clause);
  const main = str(it.obligation) ?? str(it.title) ?? str(it.action) ?? str(it.statement) ?? str(it.answer) ?? str(it.text);
  const ver = (it.verification as { status?: string } | undefined)?.status;
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        {it.source_id && <span className="rounded bg-accent px-1 font-semibold text-accent-foreground">{it.source_id}</span>}
        {str(it.category) && <CategoryBadge category={String(it.category)} />}
        {str(it.business_function) && <Tag tone="accent">{String(it.business_function)}</Tag>}
        {str(it.verification_status) && <StatusBadge status={String(it.verification_status)} />}
        {str(it.review_status) && <StatusBadge status={String(it.review_status)} />}
        {kind === "recommendation" && <Tag tone="warning">Recommendation (AI-assisted)</Tag>}
        {ver && <StatusBadge status={ver} />}
        {str(it.mode) && it.mode !== "generative" && <Tag>{humanize(String(it.mode))}</Tag>}
        {typeof it.confidence === "number" && <ConfidenceMeter value={it.confidence} className="ml-auto" />}
      </div>
      {main && <p className="mt-1.5 whitespace-pre-wrap text-sm">{main}</p>}
      {str(it.previous_clause) && (
        <p className="mt-1.5 text-xs text-muted-foreground"><span className="font-medium">Previous:</span> {String(it.previous_clause).slice(0, 600)}</p>
      )}
      {quote && <blockquote className="mt-1.5 rounded-md bg-muted/60 px-3 py-2 text-[13px] italic">“{quote.slice(0, 900)}”</blockquote>}
      {str(it.explanation) && <p className="mt-1.5 text-xs"><span className="font-medium">{it.explanation_source === "llm" ? "AI-generated explanation" : "Rule-based note"}:</span> {String(it.explanation)}</p>}
      {str(it.rationale) && <p className="mt-1.5 text-xs text-muted-foreground">Rationale: {String(it.rationale)}</p>}
      {str(it.effective_date) && <p className="mt-1 text-xs text-muted-foreground">Effective {formatDate(String(it.effective_date))}</p>}
    </li>
  );
}

export function ReportView({ id }: { id: string }) {
  const can = useCan();
  const me = useMe();
  const router = useRouter();
  const { data: r, error, mutate } = useSWR<Report>(`/api/reports/${id}`);
  const [exporting, setExporting] = useState(false);
  if (error) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (!r) return <div className="space-y-4"><Skeleton className="h-24" /><Skeleton className="h-96" /></div>;
  const c = r.content;
  const exportPdf = async () => {
    setExporting(true);
    try {
      await downloadFile(`/api/reports/${id}/pdf`, "report.pdf");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Export failed");
    } finally {
      setExporting(false);
    }
  };
  return (
    <div className="mx-auto max-w-4xl">
      <Link href="/app/reports" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" /> Reports</Link>
      <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <p className="text-xs text-muted-foreground">{humanize(r.report_type)} · Generated {formatDateTime(c.generated_at)}</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">{c.title}</h1>
        </div>
        <div className="flex gap-2">
          {can("reports.export") && <Button onClick={exportPdf} disabled={exporting}>{exporting ? <Loader2 className="size-4 animate-spin" /> : <Download className="size-4" />}Export PDF</Button>}
          {can("reports.generate") && me.active_organization?.role === "org_admin" && (
            <Confirm title="Delete report?" description="The report will be permanently deleted." destructive confirmLabel="Delete"
              onConfirm={async () => { try { await api(`/api/reports/${id}`, { method: "DELETE" }); toast.success("Report deleted"); router.push("/app/reports"); } catch (e) { toast.error(e instanceof Error ? e.message : "Delete failed"); } }}
              trigger={<Button variant="ghost" size="icon" aria-label="Delete report"><Trash2 className="size-4" /></Button>} />
          )}
        </div>
      </div>

      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <div className="surface p-3"><p className="text-xs text-muted-foreground">Sources</p><p className="mt-1 text-lg font-semibold tabular">{c.sources.length}</p></div>
        <div className="surface p-3"><p className="text-xs text-muted-foreground">Average finding confidence</p><p className="mt-1 text-lg font-semibold tabular">{pct(c.confidence.average_finding_confidence)}</p></div>
        <div className="surface p-3"><p className="text-xs text-muted-foreground">Summary verification</p><div className="mt-1.5">{c.confidence.summary_verification ? <StatusBadge status={c.confidence.summary_verification} /> : <span className="text-sm text-muted-foreground">Not applicable</span>}</div></div>
      </div>

      <Card className="mb-4">
        <CardHeader><CardTitle className="flex items-center gap-2 text-sm font-medium">Executive summary <Tag tone={c.executive_summary.source === "llm" ? "info" : "neutral"}>{c.executive_summary.label}</Tag></CardTitle></CardHeader>
        <CardContent><p className="whitespace-pre-wrap text-sm leading-relaxed">{c.executive_summary.text ?? "—"}</p></CardContent>
      </Card>

      {c.warnings.length > 0 && (
        <div className="mb-4 flex gap-2 rounded-lg border border-warning/30 bg-warning/5 p-3 text-sm"><AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" /><ul>{c.warnings.map((w) => <li key={w}>{w}</li>)}</ul></div>
      )}

      {c.sections.map((s, i) => (
        <Card key={i} className="mb-4">
          <CardHeader><CardTitle className="flex items-center gap-2 text-sm font-medium">{s.heading}
            <Tag tone={s.kind === "evidence" ? "success" : s.kind === "recommendation" || s.kind === "uncertainty" ? "warning" : "neutral"}>{s.kind === "evidence" ? "Evidence from sources" : s.kind === "recommendation" ? "Recommendations" : s.kind === "uncertainty" ? "Open questions" : "Context"}</Tag></CardTitle></CardHeader>
          <CardContent>
            {s.body && <p className="text-sm">{s.body}</p>}
            {s.items && (s.items.length ? <ul className="divide-y">{s.items.map((it, j) => <ItemView key={j} it={it} kind={s.kind} />)}</ul> : <p className="text-sm text-muted-foreground">No items.</p>)}
          </CardContent>
        </Card>
      ))}

      <Card className="mb-4">
        <CardHeader><CardTitle className="text-sm font-medium">Sources</CardTitle></CardHeader>
        <CardContent>
          {!c.sources.length ? <p className="text-sm text-muted-foreground">No sources.</p> : (
            <ol className="space-y-2 text-sm">
              {c.sources.map((s, i) => (
                <li key={s.source_id ?? i} className="flex flex-wrap items-baseline gap-2">
                  <span className="rounded bg-accent px-1 text-xs font-semibold text-accent-foreground">{s.source_id}</span>
                  {s.authority && <AuthorityBadge code={s.authority} />}
                  {s.document_id ? <Link href={`/app/explorer/${s.document_id}`} className="hover:text-primary">{s.title}</Link> : <span>{s.title ?? "Unavailable"}</span>}
                  <span className="text-xs text-muted-foreground">{[s.document_number, s.version_number && `v${s.version_number}`, s.clause_ref && `Clause ${s.clause_ref}`, s.page && `p. ${s.page}`].filter(Boolean).join(" · ")}</span>
                  {s.source_url && <a href={s.source_url} target="_blank" rel="noopener noreferrer nofollow" className="text-xs text-muted-foreground hover:text-foreground"><ExternalLink className="inline size-3" /></a>}
                </li>
              ))}
            </ol>
          )}
        </CardContent>
      </Card>
      <p className="rounded-lg border bg-muted/40 p-4 text-xs leading-relaxed text-muted-foreground">{c.disclaimer}</p>
    </div>
  );
}
