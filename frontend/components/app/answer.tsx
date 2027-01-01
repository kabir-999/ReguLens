"use client";

import { CheckCircle2, ChevronRight, CircleHelp, FileText, Lightbulb, ShieldAlert, ShieldCheck, Sparkles, ShieldX, ThumbsUp } from "lucide-react";
import { Fragment, useState } from "react";

import { cn } from "@/lib/utils";
import type { AssistantAnswer, Citation, Claim, GuardEvent } from "@/types";

/** Renders answer text, turning [S1] / [S1, S2] markers into citation chips. Plain text only (no HTML injection). */
export function CitedText({ text, onCite, sources }: { text: string; onCite?: (sid: string) => void; sources: Citation[] }) {
  const known = new Set(sources.map((s) => s.source_id));
  const number = new Map(citedDocuments(sources).flatMap((d, i) => d.ids.map((id) => [id, i + 1] as const)));
  const parts = text.split(/(\[S\d+(?:\s*,\s*S\d+)*\])/g);
  return (
    <>
      {parts.map((p, i) => {
        const m = p.match(/^\[(S\d+(?:\s*,\s*S\d+)*)\]$/);
        if (!m) return <Fragment key={i}>{p}</Fragment>;
        // One chip per document: [S1, S2] from the same document shows a single "1".
        const seen = new Set<number | string>();
        const ids = m[1].split(/\s*,\s*/).filter((sid) => {
          const k = number.get(sid) ?? sid;
          if (seen.has(k)) return false;
          seen.add(k);
          return true;
        });
        return ids.map((sid) => (
          <button
            key={`${i}-${sid}`}
            type="button"
            onClick={() => onCite?.(sid)}
            className={cn(
              "mx-0.5 inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1 align-[2px] text-[10px] font-semibold transition-colors",
              known.has(sid) ? "bg-accent text-accent-foreground hover:bg-primary hover:text-primary-foreground" : "bg-destructive/10 text-destructive",
            )}
            aria-label={known.has(sid) ? `Source ${sid}` : `Unknown source ${sid}`}
            title={known.has(sid) ? "Open the cited page" : "This citation does not match any retrieved source"}
          >
            {number.get(sid) ?? sid.replace("S", "")}
          </button>
        ));
      })}
    </>
  );
}

type CitedDoc = { key: string; source: Citation; ids: string[]; pages: number[] };

/** The cited sources, one entry per document (pages merged), in order of first citation. */
export function citedDocuments(sources: Citation[]): CitedDoc[] {
  const out = new Map<string, CitedDoc>();
  for (const s of sources) {
    if (s.cited === false) continue;
    const key = `${s.document_id}:${s.version_id}`;
    const d = out.get(key) ?? { key, source: s, ids: [], pages: [] };
    d.ids.push(s.source_id);
    if (s.page_start && !d.pages.includes(s.page_start)) d.pages.push(s.page_start);
    out.set(key, d);
  }
  return [...out.values()].map((d) => ({ ...d, pages: d.pages.sort((a, b) => a - b) }));
}

const CLAIM_LABEL: Record<Claim["type"], string> = {
  explicit: "Stated in source",
  interpretation: "Interpretation (AI-generated)",
  suggested_action: "Suggested action (AI-generated)",
};

const VERIFY = {
  verified: { icon: CheckCircle2, cls: "text-success", text: "Verified against sources" },
  partially_verified: { icon: CircleHelp, cls: "text-warning", text: "Partly verified" },
  unverified: { icon: ShieldAlert, cls: "text-destructive", text: "Could not be verified" },
  no_claims: { icon: CircleHelp, cls: "text-muted-foreground", text: "No verifiable claims" },
} as const;

/** Why it matters, advantages and an example: context the model adds beyond the sources, labelled as such. */
function Insights({ a, onCite }: { a: AssistantAnswer; onCite: (sid: string) => void }) {
  const ins = a.insights;
  if (!ins || (!ins.why_it_matters && !ins.advantages?.length && !ins.example)) return null;
  return (
    <div className="space-y-3 rounded-xl border bg-card/60 p-4 text-[14px] leading-6">
      {ins.why_it_matters && (
        <div>
          <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-foreground"><Lightbulb className="size-3.5 text-primary" />Why it matters</p>
          <p className="text-muted-foreground"><CitedText text={ins.why_it_matters} onCite={onCite} sources={a.sources} /></p>
        </div>
      )}
      {ins.advantages?.length > 0 && (
        <div>
          <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-foreground"><ThumbsUp className="size-3.5 text-primary" />Advantages</p>
          <ul className="list-disc space-y-0.5 pl-5 text-muted-foreground">
            {ins.advantages.map((x) => <li key={x}><CitedText text={x} onCite={onCite} sources={a.sources} /></li>)}
          </ul>
        </div>
      )}
      {ins.example && (
        <div>
          <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Sparkles className="size-3.5 text-primary" />Example
            {ins.example_is_illustrative && <span className="rounded-full bg-muted px-1.5 py-px text-[10px] font-medium text-muted-foreground">Illustrative · AI-generated</span>}
          </p>
          <p className="whitespace-pre-wrap text-muted-foreground"><CitedText text={ins.example} onCite={onCite} sources={a.sources} /></p>
        </div>
      )}
      <p className="text-[11px] text-muted-foreground/80">AI-generated context to help you understand the rule. The answer above is the part grounded in the sources.</p>
    </div>
  );
}

const RULE_LABEL: Record<string, string> = {
  prompt_injection: "Prompt injection",
  jailbreak: "Jailbreak attempt",
  prompt_extraction: "System-prompt extraction",
  data_exfiltration: "Data-exfiltration attempt",
  prompt_leakage: "Prompt leak",
  indirect_injection: "Poisoned passage",
  pii_redaction: "Personal data",
  secret_redaction: "Secret",
};

/** Short, human summaries of the guardrails that fired on one answer, e.g. "Personal data redacted (PAN, PHONE)". */
export function guardSummary(events: GuardEvent[] = []): string[] {
  const out: string[] = [];
  const redacted = (stage: string) => events.filter((e) => e.action === "redacted" && e.stage === stage)
    .flatMap((e) => e.detail.split(/,\s*/)).filter(Boolean);
  const inp = [...new Set(redacted("input"))];
  if (inp.length) out.push(`Removed from your question before it reached the model: ${inp.join(", ")}`);
  const outp = [...new Set(redacted("output"))];
  if (outp.length) out.push(`Redacted from the answer: ${outp.join(", ")}`);
  const q = events.filter((e) => e.action === "quarantined").length;
  if (q) out.push(`${q} retrieved passage${q > 1 ? "s" : ""} withheld for containing embedded instructions`);
  return out;
}

/** One answer: prose with citation chips, the cited documents underneath, checking details folded away. */
export function AnswerView({ a, onOpen }: { a: AssistantAnswer; onOpen?: (s: Citation, page?: number) => void }) {
  const [details, setDetails] = useState(false);
  const docs = citedDocuments(a.sources);
  const byId = new Map(a.sources.map((s) => [s.source_id, s]));
  const v = VERIFY[a.verification?.status ?? "no_claims"] ?? VERIFY.no_claims;
  const VIcon = v.icon;
  const open = (sid: string) => {
    const s = byId.get(sid);
    if (s) onOpen?.(s);
  };

  if (a.mode === "blocked") {
    const rule = a.guardrails?.find((e) => e.action === "blocked")?.rule;
    return (
      <div role="alert" className="flex gap-3 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-[15px] leading-relaxed">
        <ShieldX className="mt-0.5 size-5 shrink-0 text-destructive" />
        <div>
          <p className="mb-0.5 text-xs font-medium text-destructive">Stopped by guardrails{rule ? ` · ${RULE_LABEL[rule] ?? rule}` : ""}</p>
          <p className="whitespace-pre-wrap">{a.answer}</p>
        </div>
      </div>
    );
  }

  if (a.mode === "insufficient") {
    return (
      <div className="rounded-xl border border-dashed bg-card/60 px-4 py-3 text-[15px] leading-relaxed">
        <p className="mb-1 text-xs font-medium text-muted-foreground">Not covered by the indexed documents</p>
        <p className="whitespace-pre-wrap">{a.answer}</p>
      </div>
    );
  }

  const guards = guardSummary(a.guardrails);
  const checks = [...a.uncertainties, ...a.needs_human_verification,
    ...(a.verification?.unsupported_figures ?? []).map((f) => `The figure “${f}” does not appear in the cited sources.`)];

  return (
    <div className="space-y-4">
      <div className="space-y-2.5 text-[15px] leading-7">
        {a.answer.split(/\n+/).filter((p) => p.trim()).map((p, i) => (
          <p key={i}><CitedText text={p} onCite={open} sources={a.sources} /></p>
        ))}
      </div>

      <Insights a={a} onCite={open} />

      {docs.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs font-medium text-muted-foreground">Sources</p>
          <ol className="space-y-1">
            {docs.map((d, i) => (
              <li key={d.key}>
                <button
                  type="button"
                  onClick={() => onOpen?.(d.source)}
                  className="group flex w-full items-center gap-3 rounded-lg border bg-card px-3 py-2 text-left transition-colors hover:border-primary/40 hover:bg-accent/40"
                >
                  <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-accent text-[10px] font-semibold text-accent-foreground">{i + 1}</span>
                  <FileText className="size-4 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1 truncate text-sm">{d.source.title}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">
                    {d.source.authority}{d.pages.length ? ` · p. ${d.pages.join(", ")}` : ""}
                  </span>
                  <ChevronRight className="size-4 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100" />
                </button>
              </li>
            ))}
          </ol>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        <span className={cn("inline-flex items-center gap-1", v.cls)}><VIcon className="size-3.5" />{v.text}</span>
        {guards.length > 0 && (
          <span className="inline-flex items-center gap-1 text-primary" title={guards.join("\n")}>
            <ShieldCheck className="size-3.5" />Guardrails applied
          </span>
        )}
        {a.mode === "extractive" && <span className="text-muted-foreground">Showing source passages (AI generation unavailable)</span>}
        {(a.claims.length > 0 || checks.length > 0 || guards.length > 0) && (
          <button type="button" onClick={() => setDetails((d) => !d)} className="text-muted-foreground underline-offset-2 hover:text-foreground hover:underline" aria-expanded={details}>
            {details ? "Hide details" : "How this was checked"}
          </button>
        )}
      </div>

      {details && (
        <div className="space-y-3 rounded-xl border bg-card/60 p-3 text-[13px]">
          {a.claims.length > 0 && (
            <ul className="space-y-2.5">
              {a.claims.map((c, i) => (
                <li key={i} className="border-l-2 border-border pl-3">
                  <p className="text-[11px] text-muted-foreground">{CLAIM_LABEL[c.type] ?? c.type} · {c.status.replace(/_/g, " ")}</p>
                  <p>{c.statement}</p>
                  {c.quote && <p className="mt-1 italic text-muted-foreground">“{c.quote}”</p>}
                </li>
              ))}
            </ul>
          )}
          {guards.length > 0 && (
            <div>
              <p className="mb-1 text-[11px] font-medium text-muted-foreground">Guardrails</p>
              <ul className="list-disc space-y-0.5 pl-4 text-muted-foreground">{guards.map((g) => <li key={g}>{g}</li>)}</ul>
            </div>
          )}
          {checks.length > 0 && (
            <div>
              <p className="mb-1 text-[11px] font-medium text-muted-foreground">Worth confirming</p>
              <ul className="list-disc space-y-0.5 pl-4 text-muted-foreground">{checks.map((c) => <li key={c}>{c}</li>)}</ul>
            </div>
          )}
          <p className="text-[11px] text-muted-foreground">{a.disclaimer}</p>
        </div>
      )}
    </div>
  );
}
