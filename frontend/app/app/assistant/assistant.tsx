"use client";

import { ArrowUp, Bell, Bot, Download, Loader2, MessageSquarePlus, MoreHorizontal, Paperclip, Pencil, PanelRight, Trash2 } from "lucide-react";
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


const AUTHORITIES = ["RBI", "SEBI", "IRDAI"];

type Topic = { topic: string; label: string; documents: number; authorities: Record<string, number>; examples: string[]; question: string };
type CoverageData = { documents: number; authorities: Record<string, number>; topics: Topic[] };

/** Home: what the library covers, by regulator and topic. Click a topic to ask about it. */
function Coverage({ onAsk, busy }: { onAsk: (q: string) => void; busy: boolean }) {
  const { data } = useSWR<CoverageData>("/api/assistant/coverage", { refreshInterval: 60_000 });
  if (!data) return <div className="mx-auto mt-6 grid max-w-2xl gap-2 sm:grid-cols-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-20" />)}</div>;
  if (data.documents === 0) {
    return <p className="mx-auto mt-6 max-w-md text-sm text-muted-foreground">No documents are indexed yet. Upload a PDF with the paperclip below to get started.</p>;
  }
  return (
    <div className="mx-auto mt-6 max-w-2xl text-left">
      <p className="text-center text-xs text-muted-foreground">
        {data.documents} documents indexed ·{" "}
        {Object.entries(data.authorities).sort((a, b) => b[1] - a[1]).map(([a, n]) => `${a} ${n}`).join(" · ")}
      </p>
      <h3 className="mt-5 text-sm font-medium">Topics I can answer</h3>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        {data.topics.map((t) => (
          <button key={t.topic} onClick={() => onAsk(t.question)} disabled={busy} title={t.examples.join("\n")}
            className="rounded-lg border bg-card px-3 py-2.5 text-left hover:border-primary/40 disabled:opacity-60">
            <span className="flex items-baseline justify-between gap-2">
              <span className="text-sm font-medium">{t.label}</span>
              <span className="shrink-0 font-mono text-[11px] text-muted-foreground">{Object.keys(t.authorities).join("/")} · {t.documents}</span>
            </span>
            <span className="mt-0.5 line-clamp-1 block text-xs text-muted-foreground">{t.examples[0]}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

type Job = { status: string; error: string | null; document_id: string | null };
type RbiAlert = { id: string; title: string; published: string | null; page_url: string; pdf_url: string | null; file_name: string | null };

/**
 * New RBI circulars not yet in the library. RBI blocks automated PDF downloads, so each links to
 * the official PDF for a normal browser download; saving it into the watch folder indexes it.
 */
function RbiAlerts() {
  const { data } = useSWR<{ items: RbiAlert[]; watch_folder: string | null }>("/api/alerts/rbi", { refreshInterval: 30_000 });
  if (!data?.items.length) return null;
  return (
    <div className="border-t px-2 py-3" aria-label="New RBI circulars">
      <p className="flex items-center gap-1.5 px-2 pb-1.5 text-xs font-medium"><Bell className="size-3.5 text-primary" />New RBI circulars ({data.items.length})</p>
      {data.watch_folder && <p className="px-2 pb-2 text-[11px] leading-snug text-muted-foreground">Download, then save into <span className="break-all font-mono">{data.watch_folder}</span></p>}
      <ul className="max-h-64 space-y-0.5 overflow-y-auto">
        {data.items.map((a) => (
          <li key={a.id}>
            <a href={a.pdf_url ?? a.page_url} target="_blank" rel="noopener noreferrer" className="flex gap-2 rounded-md px-2 py-1.5 hover:bg-muted/60">
              <Download className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" />
              <span className="min-w-0">
                <span className="line-clamp-2 text-xs">{a.title}</span>
                {a.published && <span className="block text-[11px] text-muted-foreground">{a.published}</span>}
              </span>
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Paperclip in the composer: pick the issuing authority, then a PDF; it is indexed for this organization. */
function UploadPdf() {
  const input = useRef<HTMLInputElement>(null);
  const [authority, setAuthority] = useState("RBI");
  const [busy, setBusy] = useState(false);

  const upload = async (file: File) => {
    setBusy(true);
    const id = toast.loading(`Uploading ${file.name}…`);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("authority", authority);
      const { job_id } = await api<{ job_id: string }>("/api/documents/upload", { method: "POST", body: form });
      toast.loading(`Indexing ${file.name}… this can take a minute`, { id });
      for (let i = 0; i < 300; i++) {
        await new Promise((r) => setTimeout(r, 2000));
        const job = await api<Job>(`/api/documents/jobs/${job_id}`);
        if (job.status === "succeeded") { toast.success(`${file.name} is ready. Ask away.`, { id }); return; }
        if (job.status === "failed" || job.status === "dead") throw new Error(job.error || "Indexing failed");
      }
      toast.message(`${file.name} is still indexing. It will be searchable once done.`, { id });
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Upload failed", { id });
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  };

  return (
    <>
      <input ref={input} type="file" accept="application/pdf,.pdf" hidden aria-label="PDF file"
        onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); }} />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button type="button" variant="ghost" size="icon" className="size-8" disabled={busy} aria-label="Upload PDF">
            {busy ? <Loader2 className="size-4 animate-spin" /> : <Paperclip className="size-4" />}
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          {AUTHORITIES.map((a) => (
            <DropdownMenuItem key={a} onSelect={() => { setAuthority(a); setTimeout(() => input.current?.click(), 0); }}>
              Upload {a} PDF
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  );
}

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
        <RbiAlerts />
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
                <Coverage onAsk={ask} busy={busy} />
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
                {can("documents.upload") && <UploadPdf />}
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
