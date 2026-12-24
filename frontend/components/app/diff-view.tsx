import { cn } from "@/lib/utils";
import type { DiffOp } from "@/types";

/** Side-by-side clause comparison: deletions highlighted on the left, additions on the right. */
export function SideBySide({
  ops,
  previousLabel = "Previous",
  updatedLabel = "Updated",
  previousMeta,
  updatedMeta,
}: {
  ops: DiffOp[];
  previousLabel?: string;
  updatedLabel?: string;
  previousMeta?: React.ReactNode;
  updatedMeta?: React.ReactNode;
}) {
  const left = ops.filter((o) => o.op !== "insert");
  const right = ops.filter((o) => o.op !== "delete");
  const hasLeft = left.some((o) => o.text.trim());
  const hasRight = right.some((o) => o.text.trim());
  const Col = ({ title, meta, parts, empty, side }: { title: string; meta?: React.ReactNode; parts: DiffOp[]; empty: boolean; side: "l" | "r" }) => (
    <div className="min-w-0 rounded-lg border bg-card">
      <div className="flex items-center justify-between border-b px-3 py-2 text-xs">
        <span className="font-medium uppercase tracking-wide text-muted-foreground">{title}</span>
        <span className="text-muted-foreground">{meta}</span>
      </div>
      <p className="whitespace-pre-wrap p-3 text-sm leading-relaxed">
        {empty ? (
          <span className="italic text-muted-foreground">{side === "l" ? "No corresponding clause in the previous text." : "Clause not present in the updated text."}</span>
        ) : (
          parts.map((p, i) => (
            <span key={i}>
              {p.op === "equal" ? (
                p.text
              ) : (
                <mark className={cn("rounded px-0.5", p.op === "delete" ? "bg-diff-del text-diff-del-fg line-through decoration-1" : "bg-diff-add text-diff-add-fg")}>
                  <span className="sr-only">{p.op === "delete" ? "[removed: " : "[added: "}</span>
                  {p.text}
                  <span className="sr-only">]</span>
                </mark>
              )}{" "}
            </span>
          ))
        )}
      </p>
    </div>
  );
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <Col title={previousLabel} meta={previousMeta} parts={left} empty={!hasLeft} side="l" />
      <Col title={updatedLabel} meta={updatedMeta} parts={right} empty={!hasRight} side="r" />
    </div>
  );
}

export function DiffLegend() {
  return (
    <div className="flex items-center gap-4 text-xs text-muted-foreground">
      <span className="flex items-center gap-1.5"><span className="rounded bg-diff-add px-1 text-diff-add-fg">added</span> Addition</span>
      <span className="flex items-center gap-1.5"><span className="rounded bg-diff-del px-1 text-diff-del-fg line-through">removed</span> Deletion</span>
    </div>
  );
}
