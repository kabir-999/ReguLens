"use client";

import { CheckCircle2, FileUp, Loader2, XCircle } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { useCan } from "@/components/app/me-context";
import { StatusBadge } from "@/components/shared/badges";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, ApiError } from "@/lib/api";
import { DOC_TYPES, formatBytes, humanize } from "@/lib/format";

const MAX = 25 * 1024 * 1024;

export type UploadTarget = { id: string; title: string; authority: string; visibility: "public" | "organization" };

export function UploadDialog({ open, onOpenChange, onUploaded, target }: { open: boolean; onOpenChange: (o: boolean) => void; onUploaded?: () => void; target?: UploadTarget }) {
  const can = useCan();
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [authority, setAuthority] = useState("RBI");
  const [visibility, setVisibility] = useState("organization");
  const [docType, setDocType] = useState("");
  const [title, setTitle] = useState("");
  const [number, setNumber] = useState("");
  const [pubDate, setPubDate] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const { data: job } = useSWR<{ status: string; error: string | null; document_id: string | null; attempts: number }>(jobId ? `/api/documents/jobs/${jobId}` : null, {
    refreshInterval: (d) => (d && ["succeeded", "failed", "duplicate"].includes(d.status) ? 0 : 2000),
  });
  const targetAuthority = target?.authority;
  const targetVisibility = target?.visibility;
  useEffect(() => {
    if (open && targetAuthority && targetVisibility) { setAuthority(targetAuthority); setVisibility(targetVisibility); }
    if (!open) { setFile(null); setJobId(null); setTitle(""); setNumber(""); setPubDate(""); setSourceUrl(""); setDocType(""); }
  }, [open, targetAuthority, targetVisibility]);
  useEffect(() => { if (job && ["succeeded", "duplicate"].includes(job.status)) onUploaded?.(); }, [job, onUploaded]);

  const pick = (f: File | undefined) => {
    if (!f) return;
    if (!/\.pdf$/i.test(f.name) || (f.type && f.type !== "application/pdf")) return toast.error("Only PDF files are accepted");
    if (f.size > MAX) return toast.error(`File is ${formatBytes(f.size)}; the limit is 25 MB`);
    setFile(f);
  };
  const submit = async () => {
    if (!file) return;
    if (sourceUrl && !sourceUrl.startsWith("https://")) return toast.error("Source URL must start with https://");
    setBusy(true);
    const fd = new FormData();
    fd.append("file", file);
    fd.append("authority", authority);
    fd.append("visibility", visibility);
    if (target) fd.append("target_document_id", target.id);
    if (title.trim()) fd.append("title", title.trim());
    if (number.trim()) fd.append("document_number", number.trim());
    if (docType) fd.append("document_type", docType);
    if (pubDate) fd.append("publication_date", pubDate);
    if (sourceUrl.trim()) fd.append("source_url", sourceUrl.trim());
    try {
      const r = await api<{ job_id: string; message: string }>("/api/documents/upload", { method: "POST", body: fd });
      setJobId(r.job_id);
      toast.success(r.message);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{target ? "Upload new version" : "Upload regulatory document"}</DialogTitle>
          <DialogDescription>PDFs are validated (type, size, active content), then extracted, chunked, indexed and linked in the graph by the ingestion worker.</DialogDescription>
        </DialogHeader>
        {jobId ? (
          <div className="space-y-4 py-4 text-center" aria-live="polite">
            {!job || ["queued", "running"].includes(job.status) ? <Loader2 className="mx-auto size-8 animate-spin text-primary" />
              : job.status === "failed" ? <XCircle className="mx-auto size-8 text-destructive" /> : <CheckCircle2 className="mx-auto size-8 text-success" />}
            <div className="flex justify-center"><StatusBadge status={job?.status ?? "queued"} /></div>
            {job?.status === "duplicate" && <p className="text-sm text-muted-foreground">This exact content is already indexed; no new version was created.</p>}
            {job?.error && <p className="text-sm text-destructive">{job.error}</p>}
            {(job?.status === "queued") && <p className="text-xs text-muted-foreground">Waiting for an ingestion worker. Processing continues if you close this dialog.</p>}
            {job?.document_id && <Button asChild><Link href={`/app/explorer/${job.document_id}`}>Open document</Link></Button>}
          </div>
        ) : (
          <div className="space-y-4">
            <button type="button" onClick={() => fileRef.current?.click()}
              onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); pick(e.dataTransfer.files[0]); }}
              className="flex w-full flex-col items-center rounded-lg border-2 border-dashed px-4 py-8 text-sm hover:border-primary/50 hover:bg-muted/40">
              <FileUp className="mb-2 size-6 text-muted-foreground" />
              {file ? <span className="font-medium">{file.name} <span className="text-muted-foreground">({formatBytes(file.size)})</span></span> : <span>Drop a PDF here or <span className="text-primary">browse</span> (max 25 MB)</span>}
            </button>
            <input ref={fileRef} type="file" accept="application/pdf,.pdf" className="hidden" onChange={(e) => pick(e.target.files?.[0])} />
            {target && <p className="rounded-md bg-muted px-3 py-2 text-xs">New version of <span className="font-medium">{target.title}</span>. The previous version is kept; changes between them are detected automatically.</p>}
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1.5"><Label htmlFor="u-auth">Authority</Label>
                <Select value={authority} onValueChange={setAuthority} disabled={!!target}><SelectTrigger id="u-auth"><SelectValue /></SelectTrigger>
                  <SelectContent>{["RBI", "SEBI", "IRDAI"].map((a) => <SelectItem key={a} value={a}>{a}</SelectItem>)}</SelectContent></Select></div>
              <div className="space-y-1.5"><Label htmlFor="u-vis">Visibility</Label>
                <Select value={visibility} onValueChange={setVisibility} disabled={!!target}><SelectTrigger id="u-vis"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="organization">Private to my organization</SelectItem>
                    {(can("documents.manage_global") || target?.visibility === "public") && <SelectItem value="public">Shared public corpus</SelectItem>}
                  </SelectContent></Select></div>
              <div className="space-y-1.5"><Label htmlFor="u-type">Document type</Label>
                <Select value={docType || "auto"} onValueChange={(v) => setDocType(v === "auto" ? "" : v)}><SelectTrigger id="u-type"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="auto">Detect automatically</SelectItem>{DOC_TYPES.map((t) => <SelectItem key={t} value={t}>{humanize(t)}</SelectItem>)}</SelectContent></Select></div>
              <div className="space-y-1.5"><Label htmlFor="u-date">Publication date</Label><Input id="u-date" type="date" value={pubDate} onChange={(e) => setPubDate(e.target.value)} /></div>
            </div>
            <div className="space-y-1.5"><Label htmlFor="u-title">Title <span className="font-normal text-muted-foreground">(optional — extracted if blank)</span></Label><Input id="u-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={500} /></div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1.5"><Label htmlFor="u-num">Document number</Label><Input id="u-num" value={number} onChange={(e) => setNumber(e.target.value)} maxLength={200} /></div>
              <div className="space-y-1.5"><Label htmlFor="u-src">Official source URL</Label><Input id="u-src" type="url" value={sourceUrl} onChange={(e) => setSourceUrl(e.target.value)} placeholder="https://" maxLength={2000} /></div>
            </div>
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>{jobId ? "Close" : "Cancel"}</Button>
          {!jobId && <Button onClick={submit} disabled={!file || busy}>{busy && <Loader2 className="size-4 animate-spin" />}Upload</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
