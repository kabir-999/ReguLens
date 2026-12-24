"use client";

import { ArrowLeft, Check, ExternalLink, ListPlus, Loader2, Sparkles, X } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { DiffLegend, SideBySide } from "@/components/app/diff-view";
import { useCan } from "@/components/app/me-context";
import { CreateTaskDialog } from "@/components/app/task-dialog";
import { AuthorityBadge, CategoryBadge, ConfidenceMeter, StatusBadge, Tag } from "@/components/shared/badges";
import { ErrorState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { wordDiff } from "@/lib/diff";
import { formatDate, humanize } from "@/lib/format";
import type { ChangeDetail } from "@/types";

export function ChangeDetailView({ id }: { id: string }) {
  const can = useCan();
  const { data: c, error, mutate } = useSWR<ChangeDetail>(`/api/changes/${id}`);
  const [explaining, setExplaining] = useState(false);
  const ops = useMemo(() => (c ? wordDiff(c.previous_clause_text ?? "", c.updated_clause_text ?? "") : []), [c]);

  if (error) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (!c) return <div className="space-y-4"><Skeleton className="h-24" /><Skeleton className="h-64" /></div>;

  const aiEvidence = c.evidence.find((e) => e.type === "ai_explanation") as { quote?: string; verified?: boolean; uncertainty?: string } | undefined;
  const otherEvidence = c.evidence.filter((e) => e.type !== "ai_explanation");

  const review = async (status: "confirmed" | "dismissed") => {
    try {
      await api(`/api/changes/${id}/review`, { method: "POST", body: { review_status: status } });
      toast.success(`Change ${status}`);
      mutate();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Review failed");
    }
  };
  const explain = async () => {
    setExplaining(true);
    try {
      const r = await api<{ explanation: string | null; warnings: string[] }>(`/api/changes/${id}/explain`, { method: "POST" });
      r.warnings?.forEach((w) => toast.warning(w));
      mutate();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Explanation failed");
    } finally {
      setExplaining(false);
    }
  };

  return (
    <div>
      <Link href="/app/changes" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" /> Change Intelligence</Link>
      <div className="mb-6 flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <AuthorityBadge code={c.authority} /><CategoryBadge category={c.category} /><StatusBadge status={c.review_status} />
            <ConfidenceMeter value={c.confidence} />
          </div>
          <h1 className="mt-2 text-xl font-semibold tracking-tight sm:text-2xl">{c.title}</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          {can("tasks.create") && (
            <CreateTaskDialog defaults={{ title: `Review: ${c.title}`.slice(0, 300), change_id: c.id, description: `Regulatory change (${humanize(c.category)}) detected in ${c.document?.document_number ?? c.document?.title ?? "source document"}.` }}
              trigger={<Button variant="outline" size="sm"><ListPlus className="size-4" />Create task</Button>} />
          )}
          {can("changes.review") && c.review_status !== "confirmed" && <Button variant="outline" size="sm" onClick={() => review("confirmed")}><Check className="size-4" />Confirm</Button>}
          {can("changes.review") && c.review_status !== "dismissed" && <Button variant="ghost" size="sm" onClick={() => review("dismissed")}><X className="size-4" />Dismiss</Button>}
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0">
              <CardTitle className="text-sm font-medium">Clause comparison</CardTitle><DiffLegend />
            </CardHeader>
            <CardContent>
              <SideBySide ops={ops}
                previousLabel={c.previous_document && c.previous_document.id !== c.document?.id ? "Previous instruction" : "Previous version"}
                previousMeta={[c.previous_clause_ref && `Clause ${c.previous_clause_ref}`, c.previous_document?.version_number && `v${c.previous_document.version_number}`].filter(Boolean).join(" · ")}
                updatedMeta={[c.updated_clause_ref && `Clause ${c.updated_clause_ref}`, c.document?.version_number && `v${c.document.version_number}`].filter(Boolean).join(" · ")} />
              <div className="mt-3 flex flex-wrap gap-4 text-xs">
                {c.previous_document?.version_id && <Link className="text-primary hover:underline" href={`/app/explorer/${c.previous_document.id}`}>Inspect previous original text</Link>}
                {c.document && <Link className="text-primary hover:underline" href={`/app/explorer/${c.document.id}`}>Inspect updated original text</Link>}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0">
              <CardTitle className="text-sm font-medium">Explanation</CardTitle>
              {can("changes.analyze") && c.explanation_source !== "llm" && c.previous_clause_text && c.updated_clause_text && (
                <Button size="sm" variant="outline" onClick={explain} disabled={explaining}>
                  {explaining ? <Loader2 className="size-4 animate-spin" /> : <Sparkles className="size-4" />}Generate AI explanation
                </Button>
              )}
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <Tag tone={c.explanation_source === "llm" ? "info" : "neutral"}>{c.explanation_source === "llm" ? "AI-generated explanation" : "Rule-based classification"}</Tag>
              <p className="whitespace-pre-wrap leading-relaxed">{c.explanation || "No explanation recorded."}</p>
              {aiEvidence && (
                <div className="space-y-1 text-xs text-muted-foreground">
                  {aiEvidence.quote && <blockquote className="border-l-2 border-primary/50 pl-3 italic">“{aiEvidence.quote}”</blockquote>}
                  <p>{aiEvidence.verified ? "Supporting quote verified in the source text." : "Supporting quote could not be verified — treat the explanation with caution."}</p>
                  {aiEvidence.uncertainty && <p className="text-warning">Uncertainty: {aiEvidence.uncertainty}</p>}
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader><CardTitle className="text-sm font-medium">Details</CardTitle></CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div><p className="text-xs text-muted-foreground">Source circular</p>
                {c.document ? <Link href={`/app/explorer/${c.document.id}`} className="font-medium hover:text-primary">{c.document.title}</Link> : "—"}
                {c.document?.document_number && <p className="font-mono text-xs text-muted-foreground">{c.document.document_number}</p>}
              </div>
              {c.previous_document && c.previous_document.id !== c.document?.id && (
                <div><p className="text-xs text-muted-foreground">Affected instruction</p>
                  <Link href={`/app/explorer/${c.previous_document.id}`} className="hover:text-primary">{c.previous_document.title}</Link></div>
              )}
              <div className="grid grid-cols-2 gap-3">
                <div><p className="text-xs text-muted-foreground">Published</p>{formatDate(c.publication_date)}</div>
                <div><p className="text-xs text-muted-foreground">Effective</p>{c.effective_date ? formatDate(c.effective_date) : <span className="text-muted-foreground">Not explicitly stated</span>}</div>
              </div>
              <div><p className="mb-1 text-xs text-muted-foreground">Affected entities</p>
                {c.affected_entities.length ? <div className="flex flex-wrap gap-1">{c.affected_entities.map((e) => <Tag key={e}>{humanize(e)}</Tag>)}</div> : <span className="text-muted-foreground">None identified</span>}
              </div>
              {c.document?.source_url && (
                <a href={c.document.source_url} target="_blank" rel="noopener noreferrer nofollow" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">Official source <ExternalLink className="size-3" /></a>
              )}
            </CardContent>
          </Card>
          {c.related_obligations.length > 0 && (
            <Card>
              <CardHeader><CardTitle className="text-sm font-medium">Related obligations (from text)</CardTitle></CardHeader>
              <CardContent><ul className="list-disc space-y-1.5 pl-4 text-sm">{c.related_obligations.map((o, i) => <li key={i}>{o}</li>)}</ul></CardContent>
            </Card>
          )}
          {otherEvidence.length > 0 && (
            <Card>
              <CardHeader><CardTitle className="text-sm font-medium">Evidence</CardTitle></CardHeader>
              <CardContent className="space-y-2 text-xs text-muted-foreground">
                {otherEvidence.map((e, i) => (
                  <div key={i}>
                    <span className="font-mono">{String(e.type ?? "evidence")}</span>
                    {typeof e.text === "string" && <blockquote className="mt-1 border-l-2 pl-2 italic">“{e.text}”</blockquote>}
                    {typeof e.rationale === "string" && <p className="mt-1">{e.rationale}</p>}
                  </div>
                ))}
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
