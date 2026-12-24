/**
 * Static interface previews for the landing page. They mirror the real application UI.
 * The text in them is illustrative and labelled as such; it is not presented as real regulatory content.
 */
import { CheckCircle2, FileText, Quote, Sparkles } from "lucide-react";

function Frame({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="surface overflow-hidden shadow-xl shadow-slate-900/5">
      <div className="flex items-center gap-1.5 border-b bg-muted/50 px-3 py-2">
        <span className="size-2.5 rounded-full bg-slate-300 dark:bg-slate-600" />
        <span className="size-2.5 rounded-full bg-slate-300 dark:bg-slate-600" />
        <span className="size-2.5 rounded-full bg-slate-300 dark:bg-slate-600" />
        <span className="ml-3 text-[11px] text-muted-foreground">{title}</span>
        <span className="ml-auto rounded bg-background px-1.5 py-0.5 text-[10px] text-muted-foreground">Illustrative preview</span>
      </div>
      <div className="p-4">{children}</div>
    </div>
  );
}

export function AssistantPreview() {
  return (
    <Frame title="Assistant">
      <div className="ml-auto max-w-[80%] rounded-lg bg-primary px-3 py-2 text-xs text-primary-foreground">
        Which requirements apply to escrow accounts for payment aggregators?
      </div>
      <div className="mt-3 space-y-2 rounded-lg border p-3 text-xs">
        <div className="flex items-center gap-1.5 text-[11px] font-medium text-success">
          <CheckCircle2 className="size-3.5" /> Verified against 3 sources
        </div>
        <p className="leading-relaxed text-foreground/90">
          The cited direction requires settlement funds to be held in an escrow account with a scheduled commercial bank
          <sup className="ml-0.5 rounded bg-accent px-1 text-[9px] font-semibold text-accent-foreground">S1</sup>.
        </p>
        <div className="flex gap-2 rounded-md border-l-2 border-primary bg-accent/40 p-2 text-[11px] italic text-foreground/80">
          <Quote className="size-3 shrink-0 text-primary" /> Direct quotation shown verbatim from the source clause, with page reference.
        </div>
        <p className="text-[11px] text-muted-foreground">
          <Sparkles className="mr-1 inline size-3" />Explanation — generated interpretation, labelled separately from quotations.
        </p>
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2">
        {["S1 · Clause 8.1 · p. 6", "S2 · Para 4 · p. 2"].map((s) => (
          <div key={s} className="flex items-center gap-2 rounded-md border p-2 text-[11px]">
            <FileText className="size-3.5 text-muted-foreground" /> {s}
          </div>
        ))}
      </div>
    </Frame>
  );
}

export function DiffPreview() {
  return (
    <Frame title="Change Intelligence — side-by-side">
      <div className="mb-2 flex items-center gap-2 text-[11px]">
        <span className="rounded bg-warning/10 px-1.5 py-0.5 font-medium text-warning">Modified requirement</span>
        <span className="text-muted-foreground">Clause 5.2 · confidence 86%</span>
      </div>
      <div className="grid grid-cols-2 gap-2 font-mono text-[11px] leading-relaxed">
        <div className="rounded-md border p-2">
          <div className="mb-1 font-sans text-[10px] uppercase tracking-wide text-muted-foreground">Previous</div>
          Entities shall report incidents within{" "}
          <span className="rounded bg-diff-del px-0.5 text-diff-del-fg line-through">six hours</span> of detection.
        </div>
        <div className="rounded-md border p-2">
          <div className="mb-1 font-sans text-[10px] uppercase tracking-wide text-muted-foreground">Updated</div>
          Entities shall report incidents within{" "}
          <span className="rounded bg-diff-add px-0.5 text-diff-add-fg">two hours</span> of detection{" "}
          <span className="rounded bg-diff-add px-0.5 text-diff-add-fg">to the designated authority</span>.
        </div>
      </div>
    </Frame>
  );
}

export function GraphPreview() {
  const nodes = [
    { x: 150, y: 90, r: 22, l: "Direction", c: "#4F46E5" },
    { x: 50, y: 40, r: 13, l: "Circular", c: "#0EA5E9" },
    { x: 255, y: 40, r: 13, l: "Amendment", c: "#D97706" },
    { x: 45, y: 150, r: 12, l: "Clause", c: "#14B8A6" },
    { x: 255, y: 150, r: 12, l: "Entity", c: "#64748B" },
    { x: 150, y: 168, r: 12, l: "Topic", c: "#14B8A6" },
  ];
  return (
    <Frame title="Knowledge graph">
      <svg viewBox="0 0 300 190" className="h-44 w-full" role="img" aria-label="Illustrative regulatory graph">
        {nodes.slice(1).map((n) => (
          <line key={n.l} x1={150} y1={90} x2={n.x} y2={n.y} stroke="currentColor" className="text-border" strokeWidth={1.5} />
        ))}
        {nodes.map((n) => (
          <g key={n.l}>
            <circle cx={n.x} cy={n.y} r={n.r} fill={n.c} opacity={0.9} />
            <text x={n.x} y={n.y + n.r + 11} textAnchor="middle" className="fill-muted-foreground text-[9px]">
              {n.l}
            </text>
          </g>
        ))}
      </svg>
    </Frame>
  );
}
