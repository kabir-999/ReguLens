"use client";

import { FileText, Loader2, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { useCan } from "@/components/app/me-context";
import { StatusBadge, Tag } from "@/components/shared/badges";
import { PageHeader } from "@/components/shared/page-header";
import { Pagination } from "@/components/shared/pagination";
import { EmptyState, ErrorState, ListSkeleton } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, ApiError, qs } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useQueryState } from "@/lib/use-query-state";

const TYPES = [
  { v: "regulatory_change", label: "Regulatory change report", help: "Detected changes since a date, optionally for one document." },
  { v: "compliance_impact", label: "Compliance impact report", help: "Obligations and suggested actions from an impact assessment." },
  { v: "regulatory_comparison", label: "Regulatory comparison report", help: "Clause-level changes for one document's versions and amendments." },
  { v: "research", label: "Research report", help: "A research conversation with verified answers and sources." },
  { v: "investigation_summary", label: "Investigation summary", help: "A concise summary of a research conversation." },
] as const;

type ReportRow = { id: string; title: string; report_type: string; created_at: string; created_by: string | null; source_count: number; summary_verification: string | null };

function GenerateDialog({ open, onOpenChange, initialType, initialAssessment }: { open: boolean; onOpenChange: (o: boolean) => void; initialType?: string; initialAssessment?: string }) {
  const router = useRouter();
  const [type, setType] = useState<string>(initialType || "regulatory_change");
  const [title, setTitle] = useState("");
  const [assessment, setAssessment] = useState(initialAssessment || "");
  const [conversation, setConversation] = useState("");
  const [document, setDocument] = useState("");
  const [since, setSince] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (initialType) setType(initialType); if (initialAssessment) setAssessment(initialAssessment); }, [initialType, initialAssessment]);
  const { data: assessments } = useSWR<{ items: { id: string; profile: string; status: string; created_at: string }[] }>(open && type === "compliance_impact" ? "/api/impact/assessments?page_size=50" : null);
  const { data: convs } = useSWR<{ items: { id: string; title: string }[] }>(open && (type === "research" || type === "investigation_summary") ? "/api/assistant/conversations?page_size=50" : null);
  const { data: docs } = useSWR<{ items: { id: string; title: string; document_number: string | null; authority: string }[] }>(open && (type === "regulatory_comparison" || type === "regulatory_change") ? `/api/documents${qs({ page_size: 100, sort: "updated_desc" })}` : null);

  const missing = (type === "compliance_impact" && !assessment) || ((type === "research" || type === "investigation_summary") && !conversation) || (type === "regulatory_comparison" && !document);
  const generate = async () => {
    setBusy(true);
    try {
      const body: Record<string, unknown> = { report_type: type, title: title.trim() || null };
      if (type === "compliance_impact") body.assessment_id = assessment;
      if (type === "research" || type === "investigation_summary") body.investigation_id = conversation;
      if ((type === "regulatory_comparison" || type === "regulatory_change") && document) body.document_id = document;
      if (type === "regulatory_change" && since) body.since = since;
      const r = await api<{ id: string }>("/api/reports", { method: "POST", body });
      toast.success("Report generated");
      router.push(`/app/reports/${r.id}`);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Report generation failed");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader><DialogTitle>Generate report</DialogTitle><DialogDescription>Reports consolidate verified findings with citations. AI-generated analysis is labelled.</DialogDescription></DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5"><Label htmlFor="r-type">Report type</Label>
            <Select value={type} onValueChange={setType}><SelectTrigger id="r-type"><SelectValue /></SelectTrigger>
              <SelectContent>{TYPES.map((t) => <SelectItem key={t.v} value={t.v}>{t.label}</SelectItem>)}</SelectContent></Select>
            <p className="text-xs text-muted-foreground">{TYPES.find((t) => t.v === type)?.help}</p>
          </div>
          {type === "compliance_impact" && (
            <div className="space-y-1.5"><Label htmlFor="r-a">Impact assessment</Label>
              <Select value={assessment} onValueChange={setAssessment}><SelectTrigger id="r-a"><SelectValue placeholder="Select an assessment" /></SelectTrigger>
                <SelectContent>{assessments?.items.filter((a) => a.status !== "running" && a.status !== "failed").map((a) => <SelectItem key={a.id} value={a.id}>{a.profile} · {formatDateTime(a.created_at)}</SelectItem>)}</SelectContent></Select>
              {assessments && !assessments.items.length && <p className="text-xs text-muted-foreground">No assessments yet.</p>}
            </div>
          )}
          {(type === "research" || type === "investigation_summary") && (
            <div className="space-y-1.5"><Label htmlFor="r-c">Research conversation</Label>
              <Select value={conversation} onValueChange={setConversation}><SelectTrigger id="r-c"><SelectValue placeholder="Select a conversation" /></SelectTrigger>
                <SelectContent>{convs?.items.map((c) => <SelectItem key={c.id} value={c.id}>{c.title}</SelectItem>)}</SelectContent></Select>
              {convs && !convs.items.length && <p className="text-xs text-muted-foreground">No conversations yet — ask the assistant first.</p>}
            </div>
          )}
          {(type === "regulatory_comparison" || type === "regulatory_change") && (
            <div className="space-y-1.5"><Label htmlFor="r-d">Document {type === "regulatory_change" && <span className="font-normal text-muted-foreground">(optional)</span>}</Label>
              <Select value={document || "any"} onValueChange={(v) => setDocument(v === "any" ? "" : v)}><SelectTrigger id="r-d"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {type === "regulatory_change" && <SelectItem value="any">All documents</SelectItem>}
                  {type === "regulatory_comparison" && !document && <SelectItem value="any" disabled>Select a document</SelectItem>}
                  {docs?.items.map((d) => <SelectItem key={d.id} value={d.id}>{d.authority} · {(d.document_number ?? d.title).slice(0, 70)}</SelectItem>)}
                </SelectContent></Select>
            </div>
          )}
          {type === "regulatory_change" && (
            <div className="space-y-1.5"><Label htmlFor="r-since">Changes detected since <span className="font-normal text-muted-foreground">(optional)</span></Label><Input id="r-since" type="date" value={since} onChange={(e) => setSince(e.target.value)} /></div>
          )}
          <div className="space-y-1.5"><Label htmlFor="r-title">Title <span className="font-normal text-muted-foreground">(optional)</span></Label><Input id="r-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} /></div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button onClick={generate} disabled={busy || missing}>{busy && <Loader2 className="size-4 animate-spin" />}{busy ? "Generating…" : "Generate"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function ReportList() {
  const can = useCan();
  const { get, set } = useQueryState();
  const [open, setOpen] = useState(!!get("new"));
  const page = Number(get("page") || 1);
  const { data, error, isLoading, mutate } = useSWR<{ items: ReportRow[]; total: number }>(`/api/reports${qs({ report_type: get("type"), page, page_size: 20 })}`, { keepPreviousData: true });
  return (
    <div>
      <PageHeader title="Reports" description="Generated reports include a timestamp, sources, relevant clauses, confidence indicators and a disclaimer."
        actions={can("reports.generate") && <Button onClick={() => setOpen(true)}><Plus className="size-4" />Generate report</Button>} />
      <div className="mb-4">
        <Select value={get("type") || "all"} onValueChange={(v) => set({ type: v === "all" ? null : v })}>
          <SelectTrigger className="h-8 w-60" aria-label="Report type"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="all">All report types</SelectItem>{TYPES.map((t) => <SelectItem key={t.v} value={t.v}>{t.label}</SelectItem>)}</SelectContent>
        </Select>
      </div>
      {error ? <ErrorState error={error} onRetry={() => mutate()} /> : isLoading && !data ? <ListSkeleton /> : !data?.items.length ? (
        <EmptyState icon={FileText} title="No reports yet" description="Generate a report from changes, an impact assessment or a research conversation."
          action={can("reports.generate") && <Button size="sm" onClick={() => setOpen(true)}>Generate report</Button>} />
      ) : (
        <>
          <ul className="divide-y rounded-lg border bg-card">
            {data.items.map((r) => (
              <li key={r.id}>
                <Link href={`/app/reports/${r.id}`} className="flex items-center gap-3 p-4 hover:bg-muted/40">
                  <FileText className="size-4 shrink-0 text-muted-foreground" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{r.title}</p>
                    <p className="text-xs text-muted-foreground">{humanize(r.report_type)} · {r.created_by ?? "—"} · {formatDateTime(r.created_at)}</p>
                  </div>
                  <Tag>{r.source_count} sources</Tag>
                  {r.summary_verification && <StatusBadge status={r.summary_verification} />}
                </Link>
              </li>
            ))}
          </ul>
          <Pagination page={page} pageSize={20} total={data.total} onPage={(p) => set({ page: String(p) }, false)} />
        </>
      )}
      <GenerateDialog open={open} onOpenChange={(o) => { setOpen(o); if (!o && get("new")) set({ new: null, assessment: null }); }} initialType={get("new") || undefined} initialAssessment={get("assessment") || undefined} />
    </div>
  );
}
