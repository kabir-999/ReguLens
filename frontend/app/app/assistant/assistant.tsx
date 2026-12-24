"use client";

import { ArrowUp, Bot, Loader2, MessageSquarePlus, MoreHorizontal, Pencil, PanelRight, Trash2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { AnswerCard, SourceCard } from "@/components/app/answer";
import { useCan } from "@/components/app/me-context";
import { Confirm } from "@/components/shared/confirm";
import { ErrorState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AssistantAnswer, Citation } from "@/types";

type Msg = { id: string; role: "user" | "assistant"; content: string; structured?: AssistantAnswer | null; created_at: string; pending?: boolean };
type Conv = { id: string; title: string; created_at: string; messages: Msg[] };

const EXAMPLES = [
  "What are the relevant RBI requirements for payment aggregators?",
  "Which regulations discuss escrow account requirements?",
  "Compare the previous and current requirements for cyber incident reporting.",
];

const AUTHORITIES = ["RBI", "SEBI", "IRDAI"];

export function Assistant() {
  const can = useCan();
  const router = useRouter();
  const params = useSearchParams();
  const convId = params.get("c");
  const { data: list, mutate: mutateList } = useSWR<{ items: { id: string; title: string; updated_at: string }[] }>("/api/assistant/conversations?page_size=50");
  const { data: conv, error: convError, mutate: mutateConv } = useSWR<Conv>(convId ? `/api/assistant/conversations/${convId}` : null);
  const [local, setLocal] = useState<Msg[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [authorities, setAuthorities] = useState<string[]>([]);
  const [activeSource, setActiveSource] = useState<{ msg: string; sid: string } | null>(null);
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [rename, setRename] = useState<{ id: string; title: string } | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setLocal([]);
  }, [convId]);
  const messages = useMemo(() => [...(conv?.messages ?? []), ...local], [conv, local]);
  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant" && m.structured);
  const focusMsg = messages.find((m) => m.id === activeSource?.msg) ?? lastAssistant;
  const sources: Citation[] = focusMsg?.structured?.sources ?? [];

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  const cite = (msgId: string, sid: string) => {
    setActiveSource({ msg: msgId, sid });
    setSourcesOpen(true);
    setTimeout(() => document.getElementById(`src-${msgId}-${sid}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" }), 50);
  };

  const ask = async (q: string) => {
    const text = q.trim();
    if (text.length < 3 || busy) return;
    setBusy(true);
    setQuestion("");
    const now = new Date().toISOString();
    setLocal((l) => [...l, { id: `u-${now}`, role: "user", content: text, created_at: now }, { id: "pending", role: "assistant", content: "", created_at: now, pending: true }]);
    try {
      const res = await api<AssistantAnswer & { investigation_id: string; message_id: string }>("/api/assistant/ask", {
        method: "POST",
        body: { question: text, investigation_id: convId ?? undefined, authorities },
      });
      if (!convId) {
        router.replace(`/app/assistant?c=${res.investigation_id}`, { scroll: false });
      } else {
        await mutateConv();
        setLocal([]);
      }
      mutateList();
    } catch (e) {
      setLocal((l) => l.filter((m) => m.id !== "pending"));
      setQuestion(text);
      toast.error(e instanceof ApiError ? e.message : "The assistant could not answer. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: string) => {
    try {
      await api(`/api/assistant/conversations/${id}`, { method: "DELETE" });
      toast.success("Conversation deleted");
      mutateList();
      if (id === convId) router.replace("/app/assistant");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Delete failed");
    }
  };

  if (!can("assistant.use")) return <ErrorState error={new ApiError(403, "forbidden")} />;

  const SourcesPanel = (
    <div className="space-y-2">
      <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Sources {sources.length ? `(${sources.length})` : ""}</p>
      {!sources.length && <p className="text-sm text-muted-foreground">Sources for the selected answer appear here.</p>}
      {sources.map((s) => (
        <SourceCard key={s.source_id} s={s} id={`src-${focusMsg?.id}-${s.source_id}`} active={activeSource?.sid === s.source_id && activeSource.msg === focusMsg?.id} />
      ))}
    </div>
  );

  return (
    <div className="-mx-4 -my-6 grid h-[calc(100vh-3.5rem)] grid-cols-1 sm:-mx-6 lg:-mx-8 lg:grid-cols-[230px_1fr] xl:grid-cols-[230px_1fr_340px]">
      <aside className="hidden flex-col border-r bg-card/40 lg:flex" aria-label="Conversations">
        <div className="p-3">
          <Button variant="outline" className="w-full justify-start" onClick={() => router.push("/app/assistant")}><MessageSquarePlus className="size-4" />New conversation</Button>
        </div>
        <nav className="flex-1 overflow-y-auto px-2 pb-3">
          {!list && <div className="space-y-2 px-1">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-8" />)}</div>}
          {list?.items.length === 0 && <p className="px-2 text-xs text-muted-foreground">No conversations yet.</p>}
          {list?.items.map((c) => (
            <div key={c.id} className={cn("group flex items-center rounded-md", c.id === convId ? "bg-muted" : "hover:bg-muted/60")}>
              <button onClick={() => router.push(`/app/assistant?c=${c.id}`)} className="min-w-0 flex-1 px-2 py-1.5 text-left">
                <span className="block truncate text-sm">{c.title}</span>
                <span className="block text-[11px] text-muted-foreground">{relativeTime(c.updated_at)}</span>
              </button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button className="mr-1 rounded p-1 opacity-0 group-hover:opacity-100 focus:opacity-100 hover:bg-background" aria-label={`Options for ${c.title}`}><MoreHorizontal className="size-4" /></button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onClick={() => setRename({ id: c.id, title: c.title })}><Pencil className="size-4" />Rename</DropdownMenuItem>
                  <Confirm title="Delete this conversation?" description="The conversation and its answers will be permanently deleted." destructive confirmLabel="Delete"
                    onConfirm={() => remove(c.id)} trigger={<DropdownMenuItem className="text-destructive" onSelect={(e) => e.preventDefault()}><Trash2 className="size-4" />Delete</DropdownMenuItem>} />
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          ))}
        </nav>
      </aside>

      <section className="flex min-h-0 flex-col">
        <div className="flex items-center justify-between border-b px-4 py-2.5">
          <h1 className="truncate text-sm font-medium">{conv?.title ?? "Regulatory Intelligence Assistant"}</h1>
          <Button variant="ghost" size="sm" className="xl:hidden" onClick={() => setSourcesOpen(true)}><PanelRight className="size-4" />Sources</Button>
        </div>
        <div className="flex-1 overflow-y-auto px-4 py-6">
          <div className="mx-auto max-w-3xl space-y-8">
            {convError && <ErrorState error={convError} />}
            {!convId && messages.length === 0 && (
              <div className="pt-10 text-center">
                <div className="mx-auto mb-4 flex size-12 items-center justify-center rounded-xl bg-accent"><Bot className="size-6 text-primary" /></div>
                <h2 className="text-lg font-semibold">Ask about RBI, SEBI or IRDAI regulations</h2>
                <p className="mx-auto mt-1 max-w-md text-sm text-muted-foreground">
                  Answers are built only from indexed regulatory text. Quotations are verified; interpretations are labelled. If the sources don&apos;t cover it, the assistant says so.
                </p>
                <div className="mx-auto mt-6 grid max-w-xl gap-2">
                  {EXAMPLES.map((e) => (
                    <button key={e} onClick={() => ask(e)} disabled={busy} className="rounded-lg border bg-card px-4 py-3 text-left text-sm hover:border-primary/40">{e}</button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m) =>
              m.role === "user" ? (
                <div key={m.id} className="flex justify-end">
                  <p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-primary px-4 py-2.5 text-sm text-primary-foreground">{m.content}</p>
                </div>
              ) : (
                <div key={m.id} className="flex gap-3">
                  <div className="flex size-7 shrink-0 items-center justify-center rounded-md bg-accent"><Bot className="size-4 text-primary" /></div>
                  <div className="min-w-0 flex-1">
                    {m.pending ? (
                      <div className="flex items-center gap-2 pt-1 text-sm text-muted-foreground" aria-live="polite">
                        <Loader2 className="size-4 animate-spin" /> Retrieving sources, generating and verifying the answer…
                      </div>
                    ) : m.structured ? (
                      <div onClick={() => setActiveSource((s) => (s?.msg === m.id ? s : { msg: m.id, sid: "" }))}>
                        <AnswerCard a={m.structured} onCite={(sid) => cite(m.id, sid)} />
                      </div>
                    ) : (
                      <p className="whitespace-pre-wrap text-sm">{m.content}</p>
                    )}
                  </div>
                </div>
              ),
            )}
            <div ref={bottom} />
          </div>
        </div>
        <div className="border-t bg-background px-4 py-3">
          <form className="mx-auto max-w-3xl" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
            <div className="rounded-xl border bg-card p-2 focus-within:ring-2 focus-within:ring-ring/30">
              <Textarea
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(question); } }}
                placeholder="Ask a regulatory question…"
                maxLength={2000}
                rows={2}
                className="min-h-0 resize-none border-0 bg-transparent shadow-none focus-visible:ring-0"
                aria-label="Your question"
              />
              <div className="flex items-center gap-1.5 px-1">
                {AUTHORITIES.map((a) => (
                  <button key={a} type="button" onClick={() => setAuthorities((s) => (s.includes(a) ? s.filter((x) => x !== a) : [...s, a]))}
                    aria-pressed={authorities.includes(a)}
                    className={cn("rounded-md border px-2 py-0.5 font-mono text-[11px]", authorities.includes(a) ? "border-primary bg-accent text-accent-foreground" : "text-muted-foreground hover:bg-muted")}>
                    {a}
                  </button>
                ))}
                <span className="ml-1 text-[11px] text-muted-foreground">{authorities.length ? "Filtered" : "All authorities"}</span>
                <Button type="submit" size="icon" className="ml-auto size-8" disabled={busy || question.trim().length < 3} aria-label="Send">
                  {busy ? <Loader2 className="size-4 animate-spin" /> : <ArrowUp className="size-4" />}
                </Button>
              </div>
            </div>
            <p className="mt-1.5 text-center text-[11px] text-muted-foreground">AI-assisted research, not legal advice. Verify against the cited sources.</p>
          </form>
        </div>
      </section>

      <aside className="hidden overflow-y-auto border-l bg-card/40 p-4 xl:block" aria-label="Sources">{SourcesPanel}</aside>
      <Sheet open={sourcesOpen} onOpenChange={setSourcesOpen}>
        <SheetContent side="right" className="w-[360px] overflow-y-auto p-4 xl:hidden">
          <SheetTitle className="sr-only">Sources</SheetTitle>
          {SourcesPanel}
        </SheetContent>
      </Sheet>

      <Dialog open={!!rename} onOpenChange={(o) => !o && setRename(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>Rename conversation</DialogTitle></DialogHeader>
          <Input value={rename?.title ?? ""} maxLength={200} onChange={(e) => setRename((r) => (r ? { ...r, title: e.target.value } : r))} aria-label="Title" />
          <DialogFooter>
            <Button variant="outline" onClick={() => setRename(null)}>Cancel</Button>
            <Button disabled={!rename?.title.trim()} onClick={async () => {
              if (!rename) return;
              try {
                await api(`/api/assistant/conversations/${rename.id}`, { method: "PATCH", body: { title: rename.title.trim() } });
                mutateList(); mutateConv(); setRename(null);
              } catch (e) { toast.error(e instanceof Error ? e.message : "Rename failed"); }
            }}>Save</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
