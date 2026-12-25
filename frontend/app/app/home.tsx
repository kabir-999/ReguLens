"use client";

import { ArrowRight, MessageSquareText, ShieldCheck } from "lucide-react";
import Link from "next/link";
import useSWR from "swr";

import { useMe } from "@/components/app/me-context";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

type Topic = { topic: string; label: string; documents: number; authorities: Record<string, number>; examples: string[]; question: string };
type Coverage = { documents: number; authorities: Record<string, number>; topics: Topic[] };

const REGULATOR = { RBI: "Reserve Bank of India", SEBI: "Securities and Exchange Board of India", IRDAI: "Insurance Regulatory and Development Authority" } as Record<string, string>;

/** Home: what the assistant can answer from, and the way into the chat. */
export function Home() {
  const me = useMe();
  const { data } = useSWR<Coverage>("/api/assistant/coverage", { dedupingInterval: 5 * 60_000 });
  const first = me.full_name.split(/\s+/)[0];

  return (
    <div className="mx-auto w-full max-w-5xl px-6 py-12 sm:py-16">
      <section className="text-center">
        <p className="text-sm font-medium text-primary">Hi {first}</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">Ask about Indian financial regulation</h1>
        <p className="mx-auto mt-3 max-w-xl text-[15px] text-muted-foreground">
          Answers come only from official RBI and SEBI documents, with every source linked to the exact page.
        </p>
        <Button asChild size="lg" className="mt-7 h-11 rounded-full px-6 text-[15px]">
          <Link href="/app/assistant"><MessageSquareText className="size-4" /> Begin chat</Link>
        </Button>
      </section>

      <section className="mt-14 grid gap-3 sm:grid-cols-3">
        {!data && [0, 1, 2].map((i) => <Skeleton key={i} className="h-20 rounded-2xl" />)}
        {data && (
          <div className="rounded-2xl border bg-card p-4">
            <p className="text-2xl font-semibold tabular-nums">{data.documents}</p>
            <p className="text-xs text-muted-foreground">documents indexed</p>
          </div>
        )}
        {data && Object.entries(data.authorities).sort((a, b) => b[1] - a[1]).slice(0, 2).map(([code, n]) => (
          <div key={code} className="rounded-2xl border bg-card p-4">
            <p className="text-2xl font-semibold tabular-nums">{n}</p>
            <p className="truncate text-xs text-muted-foreground">{code} · {REGULATOR[code] ?? code}</p>
          </div>
        ))}
      </section>

      <section className="mt-12">
        <div className="mb-4 flex items-end justify-between">
          <div>
            <h2 className="text-lg font-semibold tracking-tight">What I can answer</h2>
            <p className="text-sm text-muted-foreground">Topics covered by the indexed documents. Pick one to start.</p>
          </div>
        </div>
        {!data && <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{[0, 1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-28 rounded-2xl" />)}</div>}
        {data?.documents === 0 && (
          <p className="rounded-2xl border border-dashed p-6 text-center text-sm text-muted-foreground">
            No documents are indexed yet. Add PDFs to the watch folder or upload one from the chat.
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {data?.topics.map((t) => (
            <Link
              key={t.topic}
              href={`/app/assistant?q=${encodeURIComponent(t.question)}`}
              className="group flex flex-col rounded-2xl border bg-card p-4 transition-all hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-[0_6px_20px_rgba(0,0,0,0.06)]"
            >
              <div className="flex items-start justify-between gap-2">
                <p className="font-medium leading-snug">{t.label}</p>
                <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-[11px] tabular-nums text-muted-foreground">{t.documents} docs</span>
              </div>
              <p className="mt-1.5 line-clamp-2 text-xs leading-relaxed text-muted-foreground">{t.examples.join(" · ")}</p>
              <p className="mt-auto flex items-center gap-1 pt-3 text-xs font-medium text-primary opacity-0 transition-opacity group-hover:opacity-100">
                Ask about this <ArrowRight className="size-3" />
              </p>
            </Link>
          ))}
        </div>
      </section>

      <section className="mt-12 rounded-2xl border bg-card p-5 sm:p-6">
        <div className="flex items-center gap-2">
          <ShieldCheck className="size-5 text-primary" />
          <h2 className="text-lg font-semibold tracking-tight">Built-in security guardrails</h2>
        </div>
        <p className="mt-1 text-sm text-muted-foreground">Every question and answer passes through layered checks.</p>
        <ul className="mt-4 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
          {GUARDRAILS.map(([title, text]) => (
            <li key={title} className="flex gap-2.5">
              <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-primary" />
              <span><span className="font-medium">{title}.</span> <span className="text-muted-foreground">{text}</span></span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

const GUARDRAILS: [string, string][] = [
  ["Prompt-injection & jailbreak blocking", "Attempts to override instructions or extract the system prompt are refused before any model call."],
  ["Personal-data redaction", "PAN, Aadhaar, card and account numbers, phone numbers and emails are removed before a question is stored or sent to the model."],
  ["Poisoned-document quarantine", "Retrieved passages that contain hidden instructions are withheld from the model."],
  ["Tenant isolation", "Search only covers public regulations and your organization's own uploads."],
  ["Prompt-leak detection", "A secret marker in every request; any answer that reveals it is withheld."],
  ["Grounded answers", "Every statement cites its source page, and quotes are checked against the original text."],
];
