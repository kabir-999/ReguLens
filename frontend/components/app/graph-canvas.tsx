"use client";

import { useMemo, useState } from "react";

import { cn } from "@/lib/utils";

export type GNode = { id: string; label: string; uid?: string; title?: string; name?: string; number?: string; ref?: string; heading?: string; status?: string; [k: string]: unknown };
export type GEdge = { id: string; type: string; source: string; target: string; confidence?: number | null; evidence?: string | null };

/**
 * Node-type groups. A network diagram compares every pair of colors, so only three
 * categorical hues are used (validated all-pairs); every other type is neutral gray.
 * Shape + text label also encode type, so identity is never color-alone.
 */
export const GROUPS: Record<string, { group: string; color: string; shape: "circle" | "square" | "diamond" | "dot" }> = {
  Regulation: { group: "Document", color: "var(--g-1)", shape: "circle" },
  Circular: { group: "Document", color: "var(--g-1)", shape: "circle" },
  MasterDirection: { group: "Document", color: "var(--g-1)", shape: "circle" },
  Section: { group: "Section / clause", color: "var(--g-2)", shape: "square" },
  Clause: { group: "Section / clause", color: "var(--g-2)", shape: "square" },
  Obligation: { group: "Obligation / deadline", color: "var(--g-3)", shape: "diamond" },
  Deadline: { group: "Obligation / deadline", color: "var(--g-3)", shape: "diamond" },
  Amendment: { group: "Other", color: "var(--g-other)", shape: "dot" },
  RegulatoryAuthority: { group: "Other", color: "var(--g-other)", shape: "dot" },
  RegulatedEntity: { group: "Other", color: "var(--g-other)", shape: "dot" },
  BusinessFunction: { group: "Other", color: "var(--g-other)", shape: "dot" },
  RegulatoryTopic: { group: "Other", color: "var(--g-other)", shape: "dot" },
};

const LEGEND = [
  { group: "Document", color: "var(--g-1)", shape: "circle" },
  { group: "Section / clause", color: "var(--g-2)", shape: "square" },
  { group: "Obligation / deadline", color: "var(--g-3)", shape: "diamond" },
  { group: "Other (entity, topic, authority, amendment)", color: "var(--g-other)", shape: "dot" },
] as const;

export function nodeText(n: GNode): string {
  return String(n.title || n.name || n.heading || (n.ref ? `Clause ${n.ref}` : "") || n.number || n.uid || n.label);
}

function Shape({ shape, r, color, ring }: { shape: string; r: number; color: string; ring?: boolean }) {
  const stroke = ring ? "var(--foreground)" : "var(--card)";
  const sw = ring ? 2.5 : 2;
  if (shape === "square") return <rect x={-r} y={-r} width={r * 2} height={r * 2} rx={3} fill={color} stroke={stroke} strokeWidth={sw} />;
  if (shape === "diamond") return <path d={`M0 ${-r * 1.2} L${r * 1.2} 0 L0 ${r * 1.2} L${-r * 1.2} 0Z`} fill={color} stroke={stroke} strokeWidth={sw} />;
  return <circle r={shape === "dot" ? r * 0.8 : r} fill={color} stroke={stroke} strokeWidth={sw} />;
}

export function GraphLegend({ className }: { className?: string }) {
  return (
    <ul className={cn("flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground", className)}>
      {LEGEND.map((l) => (
        <li key={l.group} className="flex items-center gap-1.5">
          <svg width="14" height="14" viewBox="-8 -8 16 16" aria-hidden><Shape shape={l.shape} r={5} color={l.color} /></svg>
          {l.group}
        </li>
      ))}
    </ul>
  );
}

/** Radial 1-hop layout: centre node in the middle, neighbours grouped by type around it. */
export function GraphCanvas({
  nodes,
  edges,
  centerUid,
  selectedId,
  onSelect,
  height = 460,
}: {
  nodes: GNode[];
  edges: GEdge[];
  centerUid?: string;
  selectedId?: string | null;
  onSelect?: (n: GNode) => void;
  height?: number;
}) {
  const [hoverEdge, setHoverEdge] = useState<GEdge | null>(null);
  const W = 800;
  const H = height;
  const layout = useMemo(() => {
    const center = nodes.find((n) => n.uid === centerUid) ?? nodes[0];
    const others = nodes.filter((n) => n !== center).sort((a, b) => (GROUPS[a.label]?.group ?? "z").localeCompare(GROUPS[b.label]?.group ?? "z") || a.label.localeCompare(b.label));
    const pos = new Map<string, { x: number; y: number }>();
    if (center) pos.set(center.id, { x: W / 2, y: H / 2 });
    const rings = others.length > 28 ? 2 : 1;
    const perRing = Math.ceil(others.length / rings);
    others.forEach((n, i) => {
      const ring = Math.floor(i / perRing);
      const idx = i % perRing;
      const count = Math.min(perRing, others.length - ring * perRing);
      const angle = (idx / count) * Math.PI * 2 - Math.PI / 2 + ring * 0.15;
      const rx = (W / 2 - 90) * (rings === 2 ? (ring === 0 ? 0.55 : 1) : 0.9);
      const ry = (H / 2 - 40) * (rings === 2 ? (ring === 0 ? 0.55 : 1) : 0.9);
      pos.set(n.id, { x: W / 2 + Math.cos(angle) * rx, y: H / 2 + Math.sin(angle) * ry });
    });
    return { center, pos };
  }, [nodes, centerUid, H]);

  if (!nodes.length) return null;
  return (
    <div className="graph-viz relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" style={{ height }} role="img" aria-label={`Knowledge graph around ${layout.center ? nodeText(layout.center) : "node"}: ${nodes.length} nodes, ${edges.length} relationships`}>
        <g>
          {edges.map((e) => {
            const a = layout.pos.get(e.source);
            const b = layout.pos.get(e.target);
            if (!a || !b) return null;
            const strong = ["AMENDS", "SUPERSEDES"].includes(e.type);
            return (
              <g key={e.id} onMouseEnter={() => setHoverEdge(e)} onMouseLeave={() => setHoverEdge(null)}>
                <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="transparent" strokeWidth={12} />
                <line x1={a.x} y1={a.y} x2={b.x} y2={b.y}
                  stroke={hoverEdge?.id === e.id ? "var(--foreground)" : "var(--muted-foreground)"}
                  strokeOpacity={hoverEdge?.id === e.id ? 0.9 : strong ? 0.6 : 0.3}
                  strokeWidth={strong ? 2 : 1.25} strokeDasharray={e.type === "REFERENCES" || e.type === "RELATED_TO" ? "4 3" : undefined} />
              </g>
            );
          })}
        </g>
        {nodes.map((n) => {
          const p = layout.pos.get(n.id);
          if (!p) return null;
          const g = GROUPS[n.label] ?? { color: "var(--g-other)", shape: "dot" };
          const isCenter = n === layout.center;
          const r = isCenter ? 16 : 9;
          const text = nodeText(n);
          return (
            <g key={n.id} transform={`translate(${p.x},${p.y})`} className="cursor-pointer" tabIndex={0} role="button"
              aria-label={`${n.label}: ${text}`} onClick={() => onSelect?.(n)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect?.(n)}>
              <circle r={22} fill="transparent" />
              <Shape shape={g.shape} r={r} color={g.color} ring={selectedId === n.id} />
              <text y={r + 13} textAnchor="middle" className="pointer-events-none fill-foreground text-[11px]" style={{ fontWeight: isCenter ? 600 : 400 }}>
                {text.length > 30 ? `${text.slice(0, 28)}…` : text}
              </text>
              <title>{`${n.label}: ${text}`}</title>
            </g>
          );
        })}
      </svg>
      {hoverEdge && (
        <div className="pointer-events-none absolute top-2 left-2 max-w-xs rounded-md border bg-popover px-2.5 py-1.5 text-xs shadow-md">
          <p className="font-mono font-medium">{hoverEdge.type}</p>
          {typeof hoverEdge.confidence === "number" && <p className="text-muted-foreground">Confidence {Math.round(hoverEdge.confidence * 100)}%</p>}
          {hoverEdge.evidence && <p className="mt-1 line-clamp-3 text-muted-foreground">“{hoverEdge.evidence}”</p>}
        </div>
      )}
    </div>
  );
}

/** Accessible table view of the same graph data. */
export function GraphTable({ nodes, edges }: { nodes: GNode[]; edges: GEdge[] }) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-xs text-muted-foreground">
        <tr><th className="py-2 font-medium">From</th><th className="font-medium">Relationship</th><th className="font-medium">To</th><th className="font-medium">Confidence</th></tr>
      </thead>
      <tbody className="divide-y">
        {edges.map((e) => (
          <tr key={e.id}>
            <td className="py-2 pr-2">{byId.get(e.source) ? nodeText(byId.get(e.source)!) : "—"}</td>
            <td className="pr-2 font-mono text-xs">{e.type}</td>
            <td className="pr-2">{byId.get(e.target) ? nodeText(byId.get(e.target)!) : "—"}</td>
            <td className="tabular">{typeof e.confidence === "number" ? `${Math.round(e.confidence * 100)}%` : "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
