"use client";

import { ArrowLeft, Download, FileUp, Loader2, Lock, Paperclip, Send, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { MemberSelect } from "@/components/app/member-select";
import { useCan, useMe } from "@/components/app/me-context";
import { PriorityBadge, StatusBadge, Tag } from "@/components/shared/badges";
import { Confirm } from "@/components/shared/confirm";
import { ErrorState } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError, downloadFile } from "@/lib/api";
import { formatBytes, formatDate, formatDateTime, humanize, relativeTime } from "@/lib/format";
import { isApproverOnly, TRANSITION_LABEL, TRANSITIONS } from "@/lib/tasks";
import type { Task, TaskStatus } from "@/types";

function TransitionButtons({ t, onDone }: { t: Task; onDone: (t: Task) => void }) {
  const can = useCan();
  const me = useMe();
  const [pending, setPending] = useState<TaskStatus | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const targets = TRANSITIONS[t.status].filter((to) => !isApproverOnly(t.status, to) || can("tasks.approve"));
  const selfApproval = (to: TaskStatus) => to === "completed" && t.assignee?.id === me.id;
  const submit = async () => {
    if (!pending) return;
    setBusy(true);
    try {
      const r = await api<Task>(`/api/tasks/${t.id}/transition`, { method: "POST", body: { status: pending, comment: comment.trim() || null } });
      toast.success(`Moved to ${humanize(pending)}`);
      onDone(r);
      setPending(null);
      setComment("");
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Transition failed");
    } finally {
      setBusy(false);
    }
  };
  if (!can("tasks.update")) return null;
  return (
    <>
      <div className="flex flex-wrap gap-2">
        {targets.map((to) => (
          <Button key={to} size="sm" variant={to === "completed" ? "default" : to === "rejected" ? "outline" : "secondary"}
            disabled={selfApproval(to)} title={selfApproval(to) ? "Segregation of duties: assignees cannot approve their own task" : undefined}
            onClick={() => setPending(to)}>
            {TRANSITION_LABEL[`${t.status}>${to}`] ?? humanize(to)}
          </Button>
        ))}
      </div>
      {t.status === "awaiting_approval" && !can("tasks.approve") && (
        <p className="mt-2 flex items-center gap-1.5 text-xs text-muted-foreground"><Lock className="size-3" />Only Reviewers and Organization Admins can approve or reject.</p>
      )}
      <Dialog open={!!pending} onOpenChange={(o) => !o && setPending(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{pending && (TRANSITION_LABEL[`${t.status}>${pending}`] ?? humanize(pending))}</DialogTitle>
            <DialogDescription>Status will change from {humanize(t.status)} to {pending && humanize(pending)}. This is recorded in the activity history and audit log.</DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="tr-comment">{pending === "rejected" ? "Reason (required)" : "Comment (optional)"}</Label>
            <Textarea id="tr-comment" value={comment} onChange={(e) => setComment(e.target.value)} maxLength={4000} rows={3} />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setPending(null)}>Cancel</Button>
            <Button onClick={submit} disabled={busy || (pending === "rejected" && !comment.trim())} variant={pending === "rejected" ? "destructive" : "default"}>
              {busy && <Loader2 className="size-4 animate-spin" />}Confirm
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

export function TaskDetail({ id }: { id: string }) {
  const can = useCan();
  const me = useMe();
  const router = useRouter();
  const { data: t, error, mutate } = useSWR<Task>(`/api/tasks/${id}`);
  const [comment, setComment] = useState("");
  const [posting, setPosting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [note, setNote] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  if (error) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (!t) return <div className="space-y-4"><Skeleton className="h-24" /><Skeleton className="h-64" /></div>;
  const closed = t.status === "completed" || t.status === "rejected";
  const editable = can("tasks.update") && !closed;

  const patch = async (body: Record<string, unknown>) => {
    try {
      mutate(await api<Task>(`/api/tasks/${id}`, { method: "PATCH", body }), false);
      toast.success("Task updated");
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Update failed");
    }
  };
  const postComment = async () => {
    if (!comment.trim()) return;
    setPosting(true);
    try {
      mutate(await api<Task>(`/api/tasks/${id}/comments`, { method: "POST", body: { body: comment.trim() } }), false);
      setComment("");
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Could not post comment");
    } finally {
      setPosting(false);
    }
  };
  const upload = async (file: File) => {
    if (file.size > 25 * 1024 * 1024) return toast.error("File is larger than 25 MB");
    setUploading(true);
    const fd = new FormData();
    fd.append("file", file);
    if (note.trim()) fd.append("note", note.trim());
    try {
      mutate(await api<Task>(`/api/tasks/${id}/evidence`, { method: "POST", body: fd }), false);
      setNote("");
      toast.success("Evidence attached");
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Upload failed");
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };
  const canDelete = me.active_organization?.role === "org_admin" || (t.created_by?.id === me.id && t.status === "open");

  return (
    <div>
      <Link href="/app/tasks" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" /> Action Centre</Link>
      <div className="mb-6 flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2"><StatusBadge status={t.status} /><PriorityBadge priority={t.priority} />{t.overdue && <Tag tone="critical">Overdue</Tag>}{t.source === "ai_plan" && <Tag tone="info">From approved AI plan</Tag>}</div>
          <h1 className="mt-2 text-xl font-semibold tracking-tight sm:text-2xl">{t.title}</h1>
          <p className="mt-1 text-xs text-muted-foreground">Created by {t.created_by?.full_name ?? "system"} · {formatDateTime(t.created_at)}</p>
        </div>
        <TransitionButtons t={t} onDone={(n) => mutate(n, false)} />
      </div>

      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <div className="space-y-4">
          <Card>
            <CardHeader><CardTitle className="text-sm font-medium">Description</CardTitle></CardHeader>
            <CardContent><p className="whitespace-pre-wrap text-sm leading-relaxed">{t.description || <span className="text-muted-foreground">No description.</span>}</p></CardContent>
          </Card>
          {(t.obligation || t.change) && (
            <Card>
              <CardHeader><CardTitle className="text-sm font-medium">Linked finding</CardTitle></CardHeader>
              <CardContent className="space-y-2 text-sm">
                {t.change && <p>Regulatory change: <Link href={`/app/changes/${t.change.id}`} className="text-primary hover:underline">{t.change.title}</Link></p>}
                {t.obligation && (
                  <div>
                    <p>{t.obligation.description}</p>
                    <blockquote className="mt-1.5 rounded-md bg-muted/60 px-3 py-2 text-[13px] italic">“{t.obligation.source_quote}”
                      <Link href={`/app/explorer/${t.obligation.document_id}`} className="mt-1 block text-[11px] not-italic text-primary hover:underline">Open source document{t.obligation.clause_ref ? ` · Clause ${t.obligation.clause_ref}` : ""}</Link>
                    </blockquote>
                  </div>
                )}
              </CardContent>
            </Card>
          )}
          <Card>
            <CardHeader><CardTitle className="text-sm font-medium">Evidence ({t.evidence?.length ?? 0})</CardTitle></CardHeader>
            <CardContent className="space-y-3">
              {t.evidence?.length ? (
                <ul className="divide-y rounded-md border">
                  {t.evidence.map((e) => (
                    <li key={e.id} className="flex items-center gap-3 p-3 text-sm">
                      <Paperclip className="size-4 shrink-0 text-muted-foreground" />
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-medium">{e.filename}</p>
                        <p className="text-xs text-muted-foreground">{formatBytes(e.file_size)} · {e.uploaded_by?.full_name} · {relativeTime(e.created_at)} · <span className="font-mono" title={e.sha256}>sha256 {e.sha256.slice(0, 10)}…</span></p>
                        {e.note && <p className="mt-0.5 text-xs">{e.note}</p>}
                      </div>
                      <Button variant="ghost" size="icon" aria-label={`Download ${e.filename}`}
                        onClick={() => downloadFile(`/api/tasks/${t.id}/evidence/${e.id}`, e.filename).catch((err) => toast.error(err.message))}><Download className="size-4" /></Button>
                    </li>
                  ))}
                </ul>
              ) : <p className="text-sm text-muted-foreground">No evidence attached.</p>}
              {can("tasks.update") && (
                <div className="flex flex-col gap-2 sm:flex-row">
                  <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note for this file (optional)" maxLength={1000} aria-label="Evidence note" />
                  <input ref={fileRef} type="file" className="hidden" accept=".pdf,.png,.jpg,.jpeg,.txt,.csv" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
                  <Button variant="outline" onClick={() => fileRef.current?.click()} disabled={uploading}>{uploading ? <Loader2 className="size-4 animate-spin" /> : <FileUp className="size-4" />}Attach file</Button>
                </div>
              )}
              <p className="text-[11px] text-muted-foreground">PDF, PNG, JPEG, plain text or CSV up to 25 MB. Files are content-checked and stored privately.</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-sm font-medium">Comments & activity</CardTitle></CardHeader>
            <CardContent>
              <ol className="space-y-4">
                {[...(t.comments ?? []).map((c) => ({ kind: "c" as const, at: c.created_at, c })), ...(t.activity ?? []).filter((a) => a.action !== "commented").map((a) => ({ kind: "a" as const, at: a.created_at, a }))]
                  .sort((x, y) => x.at.localeCompare(y.at))
                  .map((item) => item.kind === "c" ? (
                    <li key={`c${item.c.id}`} className="rounded-lg border bg-card p-3">
                      <p className="text-xs"><span className="font-medium">{item.c.author?.full_name ?? "Unknown"}</span> <span className="text-muted-foreground">· {relativeTime(item.c.created_at)}</span></p>
                      <p className="mt-1 whitespace-pre-wrap text-sm">{item.c.body}</p>
                    </li>
                  ) : (
                    <li key={`a${item.a.id}`} className="flex gap-2 pl-3 text-xs text-muted-foreground">
                      <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-border" />
                      <span>
                        <span className="font-medium text-foreground">{item.a.actor?.full_name ?? "System"}</span>{" "}
                        {item.a.action === "status_changed" ? `moved this from ${humanize(String(item.a.details.from))} to ${humanize(String(item.a.details.to))}` : item.a.action === "evidence_attached" ? `attached ${String(item.a.details.filename)}` : humanize(item.a.action).toLowerCase()}
                        {" · "}{formatDateTime(item.a.created_at)}
                      </span>
                    </li>
                  ))}
              </ol>
              {can("tasks.update") && (
                <div className="mt-4 flex gap-2">
                  <Textarea value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Add a comment…" rows={2} maxLength={4000} aria-label="Comment" />
                  <Button onClick={postComment} disabled={posting || !comment.trim()} size="icon" className="shrink-0 self-end" aria-label="Post comment">
                    {posting ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
                  </Button>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
        <aside className="space-y-4">
          <Card>
            <CardContent className="space-y-4 pt-6 text-sm">
              <div className="space-y-1.5"><Label>Assignee</Label>
                {editable ? <MemberSelect value={t.assignee?.id ?? ""} onChange={(v) => patch({ assignee_id: v })} /> : <p>{t.assignee?.full_name ?? "Unassigned"}</p>}</div>
              <div className="space-y-1.5"><Label htmlFor="due">Internal deadline</Label>
                {editable ? (
                  <Input id="due" type="date" defaultValue={t.due_date ?? ""} onBlur={(e) => e.target.value !== (t.due_date ?? "") && patch(e.target.value ? { due_date: e.target.value } : { clear_due_date: true })} />
                ) : <p>{formatDate(t.due_date)}</p>}</div>
              <div className="space-y-1.5"><Label>Priority</Label>
                {editable ? (
                  <Select value={t.priority} onValueChange={(v) => patch({ priority: v })}>
                    <SelectTrigger aria-label="Priority"><SelectValue /></SelectTrigger>
                    <SelectContent>{["low", "medium", "high", "critical"].map((p) => <SelectItem key={p} value={p}>{humanize(p)}</SelectItem>)}</SelectContent>
                  </Select>
                ) : <p>{humanize(t.priority)}</p>}</div>
              {t.approved_by && <div><Label>Approved by</Label><p className="mt-1">{t.approved_by.full_name} · {formatDateTime(t.approved_at)}</p></div>}
              {closed && <p className="text-xs text-muted-foreground">Closed tasks are read-only. Reopen to edit.</p>}
            </CardContent>
          </Card>
          {canDelete && (
            <Confirm title="Delete this task?" description="The task, its comments and evidence will be permanently deleted. The deletion is recorded in the audit log." destructive confirmLabel="Delete task"
              onConfirm={async () => { try { await api(`/api/tasks/${id}`, { method: "DELETE" }); toast.success("Task deleted"); router.push("/app/tasks"); } catch (e) { toast.error(e instanceof Error ? e.message : "Delete failed"); } }}
              trigger={<Button variant="ghost" className="w-full text-destructive hover:text-destructive"><Trash2 className="size-4" />Delete task</Button>} />
          )}
        </aside>
      </div>
    </div>
  );
}
