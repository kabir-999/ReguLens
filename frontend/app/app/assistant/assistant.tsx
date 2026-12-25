"use client";

import { ArrowUp, Loader2, MoreHorizontal, Paperclip, Pencil, SquarePen, Trash2 } from "lucide-react";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { AnswerView } from "@/components/app/answer";
import { useCan } from "@/components/app/me-context";
import { Confirm } from "@/components/shared/confirm";
import { ErrorState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { api, ApiError } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AssistantAnswer, Citation } from "@/types";

// Loaded on first use: the viewer is not needed until a source is opened.
const DocumentViewer = dynamic(() => import("@/components/app/document-viewer").then((m) => m.DocumentViewer), { ssr: false });

type Msg = { id: string; role: "user" | "assistant"; content: string; structured?: AssistantAnswer | null; created_at: string; pending?: boolean };
type Conv = { id: string; title: string; created_at: string; messages: Msg[] };
type Job = { status: string; error: string | null; document_id: string | null };

const AUTHORITIES = ["RBI", "SEBI", "IRDAI"];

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
        if (job.status === "succeeded" || job.status === "duplicate") { toast.success(`${file.name} is ready. Ask away.`, { id }); return; }
        if (job.status === "failed") throw new Error(job.error || "Indexing failed");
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
          <Button type="button" variant="ghost" size="icon" className="size-8 rounded-full text-muted-foreground" disabled={busy} aria-label="Upload PDF">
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

/** True on screens where the viewer sits beside the chat (Tailwind's lg breakpoint). */
function useWide() {
  const [wide, setWide] = useState(true);
  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1024px)");
    const on = () => setWide(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return wide;
}

export function Assistant() {
  const can = useCan();
  const router = useRouter();
  const params = useSearchParams();
  const convId = params.get("c");
  const initialQ = params.get("q");
  const { data: list, mutate: mutateList } = useSWR<{ items: { id: string; title: string; updated_at: string }[] }>("/api/assistant/conversations?page_size=50");
  const { data: conv, error: convError, mutate: mutateConv } = useSWR<Conv>(convId ? `/api/assistant/conversations/${convId}` : null);
  const [local, setLocal] = useState<Msg[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [authorities, setAuthorities] = useState<string[]>([]);
  const [viewing, setViewing] = useState<Citation | null>(null);
  const [rename, setRename] = useState<{ id: string; title: string } | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const askedInitial = useRef(false);
  const wide = useWide();

  useEffect(() => {
    setLocal([]);
    setViewing(null);
  }, [convId]);
  const messages = useMemo(() => [...(conv?.messages ?? []), ...local], [conv, local]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  // Grow the composer with its content, up to a limit.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [question]);

  const ask = async (q: string) => {
    const text = q.trim();
    if (text.length < 3 || busy) return;
    setBusy(true);
    setQuestion("");
    const now = new Date().toISOString();
    setLocal((l) => [...l, { id: `u-${now}`, role: "user", content: text, created_at: now }, { id: "pending", role: "assistant", content: "", created_at: now, pending: true }]);
    if (convId) {
      void mutateList((cur) => {
        const hit = cur?.items.find((c) => c.id === convId);
        return cur && hit ? { ...cur, items: [{ ...hit, updated_at: now }, ...cur.items.filter((c) => c.id !== convId)] } : cur;
      }, { revalidate: false });
    }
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

  // A topic picked on the home page arrives as ?q=...
  useEffect(() => {
    if (initialQ && !convId && !askedInitial.current) {
      askedInitial.current = true;
      void ask(initialQ);
    }
  });

  const remove = async (id: string) => {
    if (id === convId) router.replace("/app/assistant");
    try {
      await mutateList(async (cur) => {
        await api(`/api/assistant/conversations/${id}`, { method: "DELETE" });
        return cur && { ...cur, items: cur.items.filter((c) => c.id !== id) };
      }, {
        optimisticData: (cur) => cur ? { ...cur, items: cur.items.filter((c) => c.id !== id) } : { items: [] },
        rollbackOnError: true, revalidate: false,
      });
      toast.success("Conversation deleted");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Delete failed");
    }
  };

  // Rename: the new title shows in the sidebar and header immediately; rolled back if the server refuses.
  const saveRename = async (id: string, title: string) => {
    setRename(null);
    const retitle = <T extends { id: string; title: string }>(c: T) => (c.id === id ? { ...c, title } : c);
    if (conv?.id === id) void mutateConv((cur) => cur && { ...cur, title }, { revalidate: false });
    try {
      await mutateList(async (cur) => {
        await api(`/api/assistant/conversations/${id}`, { method: "PATCH", body: { title } });
        return cur && { ...cur, items: cur.items.map(retitle) };
      }, {
        optimisticData: (cur) => cur ? { ...cur, items: cur.items.map(retitle) } : { items: [] },
        rollbackOnError: true, revalidate: false,
      });
    } catch (e) {
      if (conv?.id === id) void mutateConv();
      toast.error(e instanceof Error ? e.message : "Rename failed");
    }
  };

  if (!can("assistant.use")) return <ErrorState error={new ApiError(403, "forbidden")} />;

  return (
    <div className={cn("grid h-full min-h-0 grid-cols-1", viewing ? "lg:grid-cols-[248px_minmax(0,1fr)_minmax(0,1fr)]" : "lg:grid-cols-[248px_minmax(0,1fr)]")}>
      {/* Conversations */}
      <aside className="hidden min-h-0 flex-col border-r bg-card/50 lg:flex" aria-label="Conversations">
        <div className="flex items-center justify-between px-3 pt-3 pb-2">
          <p className="text-xs font-medium text-muted-foreground">Chats</p>
          <Button variant="ghost" size="icon" className="size-7" onClick={() => router.push("/app/assistant")} aria-label="New conversation" title="New chat">
            <SquarePen className="size-4" />
          </Button>
        </div>
        <nav className="flex-1 overflow-y-auto px-2 pb-3">
          {!list && <div className="space-y-1.5 px-1">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-9 rounded-lg" />)}</div>}
          {list?.items.length === 0 && <p className="px-2 py-1 text-xs text-muted-foreground">No chats yet.</p>}
          {list?.items.map((c) => (
            <div key={c.id} className={cn("group flex items-center rounded-lg", c.id === convId ? "bg-accent text-accent-foreground" : "hover:bg-muted")}>
              <button onClick={() => router.push(`/app/assistant?c=${c.id}`)} className="min-w-0 flex-1 px-2.5 py-1.5 text-left">
                <span className="block truncate text-[13px]">{c.title}</span>
                <span className="block text-[11px] text-muted-foreground">{relativeTime(c.updated_at)}</span>
              </button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button className="mr-1 rounded-md p-1 opacity-0 group-hover:opacity-100 focus:opacity-100 hover:bg-background/60" aria-label={`Options for ${c.title}`}><MoreHorizontal className="size-4" /></button>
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

      {/* Chat */}
      <section className="flex min-h-0 flex-col">
        <div className="flex-1 overflow-y-auto px-4 py-8">
          <div className="mx-auto max-w-[720px] space-y-8">
            {convError && <ErrorState error={convError} />}
            {!convId && messages.length === 0 && !initialQ && (
              <div className="pt-16 text-center">
                <h1 className="text-2xl font-semibold tracking-tight">What would you like to know?</h1>
                <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
                  Ask about RBI or SEBI rules. Every answer lists its sources; click one to open the page it came from.
                </p>
              </div>
            )}
            {messages.map((m) =>
              m.role === "user" ? (
                <div key={m.id} className="flex justify-end">
                  <p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-primary px-4 py-2.5 text-[15px] text-primary-foreground">{m.content}</p>
                </div>
              ) : (
                <div key={m.id}>
                  {m.pending ? (
                    <div className="flex items-center gap-2 text-sm text-muted-foreground" aria-live="polite">
                      <span className="flex gap-1">
                        {[0, 1, 2].map((i) => <span key={i} className="size-1.5 animate-pulse rounded-full bg-muted-foreground/60" style={{ animationDelay: `${i * 150}ms` }} />)}
                      </span>
                      Reading the regulations…
                    </div>
                  ) : m.structured ? (
                    <AnswerView a={m.structured} onOpen={(s) => setViewing(s)} />
                  ) : (
                    <p className="whitespace-pre-wrap text-[15px] leading-7">{m.content}</p>
                  )}
                </div>
              ),
            )}
            <div ref={bottom} />
          </div>
        </div>

        <div className="px-4 pb-4">
          <form className="mx-auto max-w-[720px]" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
            <div className="rounded-2xl border bg-card shadow-[0_2px_12px_rgba(0,0,0,0.05)] focus-within:border-primary/50">
              <textarea
                ref={box}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(question); } }}
                placeholder="Ask a question about RBI or SEBI regulations…"
                maxLength={2000}
                rows={1}
                className="block w-full resize-none bg-transparent px-4 pt-3.5 pb-1 text-[15px] outline-none placeholder:text-muted-foreground"
                aria-label="Your question"
              />
              <div className="flex items-center gap-1 px-2 pb-2">
                {can("documents.upload") && <UploadPdf />}
                <div className="ml-1 flex gap-1" role="group" aria-label="Limit to regulator">
                  {AUTHORITIES.map((a) => (
                    <button key={a} type="button" onClick={() => setAuthorities((s) => (s.includes(a) ? s.filter((x) => x !== a) : [...s, a]))}
                      aria-pressed={authorities.includes(a)}
                      className={cn("rounded-full px-2.5 py-0.5 text-[11px] font-medium transition-colors",
                        authorities.includes(a) ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground hover:text-foreground")}>
                      {a}
                    </button>
                  ))}
                </div>
                <Button type="submit" size="icon" className="ml-auto size-8 rounded-full" disabled={busy || question.trim().length < 3} aria-label="Send">
                  {busy ? <Loader2 className="size-4 animate-spin" /> : <ArrowUp className="size-4" />}
                </Button>
              </div>
            </div>
            <p className="mt-2 text-center text-[11px] text-muted-foreground">AI-assisted research, not legal advice. Check the cited pages before relying on an answer.</p>
          </form>
        </div>
      </section>

      {/* Document viewer: beside the chat on large screens, a sheet on small ones */}
      {viewing && wide && (
        <aside className="min-h-0 border-l">
          <DocumentViewer source={viewing} onClose={() => setViewing(null)} />
        </aside>
      )}
      <Sheet open={!!viewing && !wide} onOpenChange={(o) => !o && setViewing(null)}>
        <SheetContent side="right" className="w-full p-0 sm:max-w-xl">
          <SheetTitle className="sr-only">Document</SheetTitle>
          {viewing && <DocumentViewer source={viewing} onClose={() => setViewing(null)} />}
        </SheetContent>
      </Sheet>

      <Dialog open={!!rename} onOpenChange={(o) => !o && setRename(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>Rename conversation</DialogTitle></DialogHeader>
          <Input value={rename?.title ?? ""} maxLength={200} onChange={(e) => setRename((r) => (r ? { ...r, title: e.target.value } : r))} aria-label="Title" />
          <DialogFooter>
            <Button variant="outline" onClick={() => setRename(null)}>Cancel</Button>
            <Button disabled={!rename?.title.trim()} onClick={() => rename && void saveRename(rename.id, rename.title.trim())}>Save</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
