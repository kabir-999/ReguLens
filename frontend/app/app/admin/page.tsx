"use client";

import useSWR from "swr";

import { useCan } from "@/components/app/me-context";
import { StatusBadge, Tag } from "@/components/shared/badges";
import { PageHeader } from "@/components/shared/page-header";
import { CardsSkeleton, ErrorState } from "@/components/shared/states";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError } from "@/lib/api";
import { humanize } from "@/lib/format";

type System = {
  environment: string;
  llm: { provider: string; model: string };
  embedding: { backend: string; model: string };
  reranker: { backend: string; model: string };
  vector_count: number | null;
  failed_jobs: number;
  agents_24h: { agent: string; status: string; runs: number; avg_ms: number; prompt_tokens: number; completion_tokens: number }[];
  metrics: Record<string, unknown>;
};

export default function AdminPage() {
  const can = useCan();
  const { data, error, mutate } = useSWR<System>(can("admin.system") ? "/api/admin/system" : null, { refreshInterval: 30000 });
  const { data: ready } = useSWR<{ status: string; checks: Record<string, string> }>("/api/health/ready", { refreshInterval: 30000 });
  if (!can("admin.system")) return <ErrorState error={new ApiError(403, "forbidden")} />;
  return (
    <div>
      <PageHeader title="System" description="Platform health, model configuration and agent activity. Visible to platform administrators only." />
      {error ? <ErrorState error={error} onRetry={() => mutate()} /> : !data ? <CardsSkeleton /> : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card><CardHeader className="pb-2"><CardTitle className="text-xs font-medium text-muted-foreground">Environment</CardTitle></CardHeader><CardContent><Tag tone={data.environment === "production" ? "success" : "warning"}>{data.environment}</Tag></CardContent></Card>
            <Card><CardHeader className="pb-2"><CardTitle className="text-xs font-medium text-muted-foreground">Indexed vectors</CardTitle></CardHeader><CardContent className="text-2xl font-semibold tabular">{data.vector_count?.toLocaleString("en-IN") ?? "Unavailable"}</CardContent></Card>
            <Card><CardHeader className="pb-2"><CardTitle className="text-xs font-medium text-muted-foreground">Failed jobs</CardTitle></CardHeader><CardContent className="text-2xl font-semibold tabular">{data.failed_jobs}</CardContent></Card>
            <Card><CardHeader className="pb-2"><CardTitle className="text-xs font-medium text-muted-foreground">Readiness</CardTitle></CardHeader>
              <CardContent className="flex flex-wrap gap-1.5">{ready ? Object.entries(ready.checks).map(([k, v]) => <Tag key={k} tone={v === "ok" ? "success" : v === "degraded" ? "warning" : "critical"}>{humanize(k)}: {v}</Tag>) : "…"}</CardContent></Card>
          </div>
          <Card>
            <CardHeader><CardTitle className="text-sm font-medium">Model configuration</CardTitle></CardHeader>
            <CardContent>
              <dl className="grid gap-4 text-sm sm:grid-cols-3">
                <div><dt className="text-xs text-muted-foreground">LLM</dt><dd>{data.llm.provider} · <span className="font-mono text-xs">{data.llm.model}</span></dd></div>
                <div><dt className="text-xs text-muted-foreground">Embeddings</dt><dd>{data.embedding.backend} · <span className="font-mono text-xs">{data.embedding.model}</span></dd></div>
                <div><dt className="text-xs text-muted-foreground">Reranker</dt><dd>{data.reranker.backend} · <span className="font-mono text-xs">{data.reranker.model}</span></dd></div>
              </dl>
              <p className="mt-3 text-xs text-muted-foreground">Configured through environment variables. Credentials are never shown here.</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-sm font-medium">Agent runs (last 24 hours)</CardTitle></CardHeader>
            <CardContent className="p-0">
              {!data.agents_24h.length ? <p className="p-6 text-center text-sm text-muted-foreground">No agent runs in the last 24 hours.</p> : (
                <table className="w-full text-sm">
                  <thead className="border-y bg-muted/40 text-left text-xs text-muted-foreground"><tr><th className="px-4 py-2 font-medium">Agent</th><th className="px-4 py-2 font-medium">Status</th><th className="px-4 py-2 text-right font-medium">Runs</th><th className="px-4 py-2 text-right font-medium">Avg duration</th><th className="px-4 py-2 text-right font-medium">Tokens (in / out)</th></tr></thead>
                  <tbody className="divide-y">
                    {data.agents_24h.map((a) => (
                      <tr key={`${a.agent}-${a.status}`}>
                        <td className="px-4 py-2 font-medium">{humanize(a.agent)}</td><td className="px-4 py-2"><StatusBadge status={a.status} /></td>
                        <td className="px-4 py-2 text-right tabular">{a.runs}</td><td className="px-4 py-2 text-right tabular">{(a.avg_ms / 1000).toFixed(1)} s</td>
                        <td className="px-4 py-2 text-right tabular text-muted-foreground">{a.prompt_tokens.toLocaleString("en-IN")} / {a.completion_tokens.toLocaleString("en-IN")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
