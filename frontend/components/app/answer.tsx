"use client";

import { AlertTriangle, CheckCircle2, CircleHelp, ExternalLink, FileText, Lightbulb, Quote, ShieldAlert, Sparkles } from "lucide-react";
import { Fragment } from "react";

import { AuthorityBadge, StatusBadge, Tag } from "@/components/shared/badges";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AssistantAnswer, Citation, Claim } from "@/types";

/** Renders answer text, turning [S1] / [S1, S2] markers into citation chips. Plain text only (no HTML injection). */
export function CitedText({ text, onCite, sources }: { text: string; onCite?: (sid: string) => void; sources: Citation[] }) {
  const known = new Set(sources.map((s) => s.source_id));
  const parts = text.split(/(\[S\d+(?:\s*,\s*S\d+)*\])/g);
  return (
    <>
      {parts.map((p, i) => {
        const m = p.match(/^\[(S\d+(?:\s*,\s*S\d+)*)\]$/);
        if (!m) return <Fragment key={i}>{p}</Fragment>;
        return m[1].split(/\s*,\s*/).map((sid) => (
          <button
            key={`${i}-${sid}`}
            type="button"
            onClick={() => onCite?.(sid)}
            className={cn(
              "mx-0.5 inline-flex h-4 items-center rounded px-1 align-super text-[10px] font-semibold",
              known.has(sid) ? "bg-accent text-accent-foreground hover:bg-primary hover:text-primary-foreground" : "bg-destructive/10 text-destructive",
            )}
            aria-label={known.has(sid) ? `Source ${sid}` : `Unknown source ${sid}`}
            title={known.has(sid) ? undefined : "This citation does not match any retrieved source"}
          >
            {sid}
          </button>
        ));
      })}
    </>
  );
}

const CLAIM_META: Record<Claim["type"], { label: string; icon: typeof Quote; tone: string }> = {
  explicit: { label: "Stated in source", icon: Quote, tone: "border-primary/60" },
  interpretation: { label: "Interpretation (AI-generated)", icon: Sparkles, tone: "border-sky-500/50" },
  suggested_action: { label: "Suggested action (AI-generated)", icon: Lightbulb, tone: "border-warning/60" },
};

function ClaimItem({ claim, onCite }: { claim: Claim; onCite?: (sid: string) => void }) {
  const meta = CLAIM_META[claim.type] ?? CLAIM_META.interpretation;
  const Icon = meta.icon;
  return (
    <li className={cn("border-l-2 pl-3", meta.tone)}>
      <div className="mb-1 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
        <Icon className="size-3" aria-hidden /> {meta.label}
        <StatusBadge status={claim.status} />
        {claim.citations.map((c) => (
          <button key={c} type="button" onClick={() => onCite?.(c)} className="rounded bg-muted px-1 font-semibold hover:bg-accent">{c}</button>
        ))}
      </div>
      <p className="text-sm">{claim.statement}</p>
      {claim.quote && (
        <blockquote className="mt-1.5 rounded-md bg-muted/60 px-3 py-2 text-[13px] italic text-foreground/80">
          “{claim.quote}”
          {claim.type === "explicit" && claim.quote_match < 0.9 && (
            <span className="mt-1 block text-[11px] not-italic text-warning">Quote could not be matched exactly in the source text.</span>
          )}
        </blockquote>
      )}
      {claim.flags.length > 0 && <p className="mt-1 text-[11px] text-warning">{claim.flags.join(" · ")}</p>}
    </li>
  );
}

const VERIFY_META = {
  verified: { icon: CheckCircle2, cls: "text-success", text: "All explicit claims verified against sources" },
  partially_verified: { icon: AlertTriangle, cls: "text-warning", text: "Some claims could not be verified" },
  unverified: { icon: ShieldAlert, cls: "text-destructive", text: "Claims could not be verified — treat with caution" },
  no_claims: { icon: CircleHelp, cls: "text-muted-foreground", text: "No verifiable claims" },
} as const;

export function AnswerCard({ a, onCite }: { a: AssistantAnswer; onCite?: (sid: string) => void }) {
  const v = VERIFY_META[a.verification?.status ?? "no_claims"] ?? VERIFY_META.no_claims;
  const VIcon = v.icon;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        {a.mode === "insufficient" ? (
          <span className="inline-flex items-center gap-1 font-medium text-warning"><CircleHelp className="size-3.5" /> Insufficient evidence</span>
        ) : (
          <span className={cn("inline-flex items-center gap-1 font-medium", v.cls)}><VIcon className="size-3.5" />{v.text}</span>
        )}
        {a.mode === "extractive" && <Tag tone="info">Extractive mode — showing source passages (AI generation unavailable)</Tag>}
        {a.verification && a.verification.explicit_claims > 0 && (
          <span className="text-muted-foreground tabular">{a.verification.verified_explicit_claims}/{a.verification.explicit_claims} explicit claims verified</span>
        )}
      </div>

      <div className="text-[15px] leading-relaxed">
        <p className="mb-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
          {a.mode === "generative" ? "AI-generated summary" : a.mode === "extractive" ? "Retrieved passages" : "Response"}
        </p>
        <p className="whitespace-pre-wrap"><CitedText text={a.answer} onCite={onCite} sources={a.sources} /></p>
      </div>

      {a.claims.length > 0 && (
        <details className="group rounded-lg border bg-muted/20 p-3" open={a.claims.length <= 4}>
          <summary className="cursor-pointer text-xs font-medium text-muted-foreground">Claims, quotations and interpretations ({a.claims.length})</summary>
          <ul className="mt-3 space-y-3">{a.claims.map((c, i) => <ClaimItem key={i} claim={c} onCite={onCite} />)}</ul>
        </details>
      )}

      {(a.uncertainties.length > 0 || a.needs_human_verification.length > 0 || (a.verification?.unsupported_figures?.length ?? 0) > 0) && (
        <div className="rounded-lg border border-warning/30 bg-warning/5 p-3 text-sm">
          <p className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-warning"><AlertTriangle className="size-3.5" /> Uncertainty & items needing human verification</p>
          <ul className="list-disc space-y-1 pl-5 text-[13px] text-foreground/80">
            {a.uncertainties.map((u, i) => <li key={`u${i}`}>{u}</li>)}
            {a.needs_human_verification.map((u, i) => <li key={`h${i}`}>{u}</li>)}
            {a.verification?.unsupported_figures?.map((f) => <li key={f}>The figure “{f}” does not appear in the cited sources.</li>)}
          </ul>
        </div>
      )}
      {a.warnings.length > 0 && <p className="text-xs text-muted-foreground">{a.warnings.join(" ")}</p>}
      <p className="text-[11px] text-muted-foreground">{a.disclaimer}</p>
    </div>
  );
}

export function SourceCard({ s, active, id }: { s: Citation; active?: boolean; id?: string }) {
  return (
    <div id={id} className={cn("rounded-lg border bg-card p-3 transition-shadow scroll-mt-4", active && "border-primary ring-2 ring-primary/20", s.cited === false && "opacity-70")}>
      <div className="mb-1.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
        <span className="rounded bg-accent px-1 font-semibold text-accent-foreground">{s.source_id}</span>
        <AuthorityBadge code={s.authority} />
        {s.clause_ref && <span>Clause {s.clause_ref}</span>}
        {s.page_start && <span>· p. {s.page_start}{s.page_end && s.page_end !== s.page_start ? `–${s.page_end}` : ""}</span>}
        {s.via === "graph" && <Tag tone="info">via graph</Tag>}
        {s.cited === false && <Tag>Retrieved, not cited</Tag>}
      </div>
      <p className="line-clamp-2 text-sm font-medium leading-snug">{s.title}</p>
      {s.document_number && <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">{s.document_number} · v{s.version_number} · {formatDate(s.publication_date)}</p>}
      <p className="mt-2 line-clamp-4 text-xs leading-relaxed text-foreground/75">{s.excerpt}</p>
      {s.injection_flag && <p className="mt-1.5 text-[11px] text-warning">Contains instruction-like text; treated as data only.</p>}
      <div className="mt-2 flex gap-3 text-xs">
        <a href={`/api/documents/${s.document_id}/versions/${s.version_id}/download`} className="inline-flex items-center gap-1 text-primary hover:underline">
          <FileText className="size-3" /> Download PDF{s.page_start ? ` (p. ${s.page_start})` : ""}
        </a>
        {s.source_url && (
          <a href={s.source_url} target="_blank" rel="noopener noreferrer nofollow" className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground">
            Official source <ExternalLink className="size-3" />
          </a>
        )}
      </div>
    </div>
  );
}
