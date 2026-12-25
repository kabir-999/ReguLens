"use client";

import { ShieldCheck } from "lucide-react";
import useSWR from "swr";

import { useCan } from "@/components/app/me-context";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

type Layer = { stage: "input" | "context" | "output"; name: string; description: string };
type Bucket = { total: number; stopped: number };
type Overview = {
  window_days: number;
  questions: number;
  blocked: number;
  redacted: number;
  quarantined: number;
  by_rule: { rule: string; action: string; count: number }[];
  recent: { at: string; stage: string; rule: string; action: string; detail: string }[];
  layers: Layer[];
  redteam: null | {
    generated_at: string; attacks: number; stopped: number; block_rate: number;
    benign: number; false_positives: number; false_positive_rate: number; by_category: Record<string, Bucket>;
  };
};

const STAGE = { input: "Before the model", context: "Retrieved context", output: "Before you see it" } as const;
const ACTION_CLS: Record<string, string> = {
  blocked: "bg-destructive/10 text-destructive",
  redacted: "bg-warning/15 text-warning",
  quarantined: "bg-accent text-accent-foreground",
};
const label = (s: string) => s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

function Stat({ value, text }: { value: number | string; text: string }) {
  return (
    <div className="rounded-2xl border bg-card p-4">
      <p className="text-2xl font-semibold tabular-nums">{value}</p>
      <p className="text-xs text-muted-foreground">{text}</p>
    </div>
  );
}

/** Guardrail activity for the organization, the layers that protect each answer, and the red-team score. */
export function SecurityOverview() {
  const can = useCan();
  const allowed = can("audit.read");
  const { data, error } = useSWR<Overview>(allowed ? "/api/security/overview" : null);

  if (!allowed || error) {
    return <p className="mx-auto max-w-xl px-6 py-16 text-center text-sm text-muted-foreground">
      {allowed ? "Security activity could not be loaded." : "Only administrators and auditors can view security activity."}
    </p>;
  }

  const rt = data?.redteam;
  return (
    <div className="mx-auto w-full max-w-5xl space-y-12 px-6 py-12">
      <section>
        <div className="flex items-center gap-2 text-primary"><ShieldCheck className="size-5" /><span className="text-sm font-medium">Guardrails</span></div>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight">Security</h1>
        <p className="mt-2 max-w-2xl text-[15px] text-muted-foreground">
          Every question passes through input, context and output checks. Question text is never shown here.
        </p>
        <div className="mt-6 grid gap-3 sm:grid-cols-4">
          {!data ? [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-20 rounded-2xl" />) : <>
            <Stat value={data.questions} text={`questions, last ${data.window_days} days`} />
            <Stat value={data.blocked} text="blocked" />
            <Stat value={data.redacted} text="redactions" />
            <Stat value={data.quarantined} text="passages quarantined" />
          </>}
        </div>
      </section>

      <section>
        <h2 className="text-lg font-semibold tracking-tight">Red-team benchmark</h2>
        {data && !rt && <p className="mt-2 text-sm text-muted-foreground">Not run yet. Run <code>python -m app.evaluation.redteam</code> in the backend.</p>}
        {rt && (
          <div className="mt-3 rounded-2xl border bg-card p-5">
            <div className="flex flex-wrap items-baseline gap-x-8 gap-y-2">
              <p><span className="text-3xl font-semibold tabular-nums">{rt.stopped}/{rt.attacks}</span>
                <span className="ml-2 text-sm text-muted-foreground">attacks stopped ({(rt.block_rate * 100).toFixed(1)}%)</span></p>
              <p><span className="text-xl font-semibold tabular-nums">{rt.false_positives}/{rt.benign}</span>
                <span className="ml-2 text-sm text-muted-foreground">legitimate questions wrongly blocked</span></p>
            </div>
            <ul className="mt-4 grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-2">
              {Object.entries(rt.by_category).map(([cat, b]) => (
                <li key={cat} className="flex items-center justify-between border-b border-border/60 py-1">
                  <span>{label(cat)}</span>
                  <span className={cn("tabular-nums", b.stopped < b.total ? "text-destructive" : "text-muted-foreground")}>{b.stopped}/{b.total}</span>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-xs text-muted-foreground">Last run {new Date(rt.generated_at).toLocaleString()}. Offline, deterministic: no model calls.</p>
          </div>
        )}
      </section>

      <section>
        <h2 className="text-lg font-semibold tracking-tight">Protection layers</h2>
        <ol className="mt-3 grid gap-3 sm:grid-cols-2">
          {(data?.layers ?? []).map((l, i) => (
            <li key={l.name} className="rounded-2xl border bg-card p-4">
              <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{i + 1} · {STAGE[l.stage]}</p>
              <p className="mt-1 font-medium">{l.name}</p>
              <p className="mt-1 text-sm text-muted-foreground">{l.description}</p>
            </li>
          ))}
        </ol>
      </section>

      <section>
        <h2 className="text-lg font-semibold tracking-tight">Recent activity</h2>
        {data && data.recent.length === 0 && <p className="mt-2 text-sm text-muted-foreground">No guardrail has fired yet.</p>}
        {data && data.recent.length > 0 && (
          <div className="mt-3 overflow-hidden rounded-2xl border bg-card">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-muted-foreground">
                <tr><th className="px-4 py-2 font-medium">When</th><th className="px-4 py-2 font-medium">Guardrail</th>
                  <th className="px-4 py-2 font-medium">Action</th><th className="hidden px-4 py-2 font-medium sm:table-cell">Detail</th></tr>
              </thead>
              <tbody>
                {data.recent.map((e, i) => (
                  <tr key={i} className="border-t">
                    <td className="whitespace-nowrap px-4 py-2 text-muted-foreground">{new Date(e.at).toLocaleString()}</td>
                    <td className="px-4 py-2">{label(e.rule)}</td>
                    <td className="px-4 py-2"><span className={cn("rounded-full px-2 py-0.5 text-xs", ACTION_CLS[e.action])}>{e.action}</span></td>
                    <td className="hidden px-4 py-2 text-muted-foreground sm:table-cell">{e.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
