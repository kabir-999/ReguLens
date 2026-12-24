"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { formatDate } from "@/lib/format";

/** Single-series weekly bar chart. One hue, no legend, hover tooltip, accessible table fallback. */
export function WeeklyBars({ data, label }: { data: { week: string; count: number }[]; label: string }) {
  return (
    <figure>
      <div className="h-48 w-full" aria-hidden>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 4, bottom: 0, left: -24 }} barCategoryGap={2}>
            <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="0" />
            <XAxis
              dataKey="week"
              tickLine={false}
              axisLine={false}
              tick={{ fontSize: 11, fill: "var(--muted-foreground)" }}
              tickFormatter={(w: string) => formatDate(w, { year: undefined })}
              minTickGap={16}
            />
            <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} />
            <Tooltip
              cursor={{ fill: "var(--muted)" }}
              contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12, color: "var(--foreground)" }}
              labelFormatter={(w) => `Week of ${formatDate(String(w))}`}
              formatter={(v) => [v as number, label]}
            />
            <Bar dataKey="count" fill="var(--chart-1)" radius={[4, 4, 0, 0]} maxBarSize={28} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <table className="sr-only">
        <caption>{label} by week</caption>
        <thead><tr><th>Week</th><th>{label}</th></tr></thead>
        <tbody>{data.map((d) => <tr key={d.week}><td>{d.week}</td><td>{d.count}</td></tr>)}</tbody>
      </table>
    </figure>
  );
}

/** Horizontal magnitude bars rendered in HTML (few categories; values labelled directly). */
export function MagnitudeBars({ data }: { data: { label: string; value: number; sub?: string }[] }) {
  const max = Math.max(1, ...data.map((d) => d.value));
  return (
    <ul className="space-y-3">
      {data.map((d) => (
        <li key={d.label} title={`${d.label}: ${d.value}`}>
          <div className="mb-1 flex items-baseline justify-between text-sm">
            <span className="font-medium">{d.label}{d.sub && <span className="ml-1.5 text-xs font-normal text-muted-foreground">{d.sub}</span>}</span>
            <span className="tabular text-muted-foreground">{d.value.toLocaleString("en-IN")}</span>
          </div>
          <div className="h-2 rounded-full bg-muted" aria-hidden>
            <div className="h-full rounded-full bg-chart-1" style={{ width: `${(d.value / max) * 100}%`, minWidth: d.value ? 4 : 0 }} />
          </div>
        </li>
      ))}
    </ul>
  );
}
