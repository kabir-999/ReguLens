"use client";

import { ChevronLeft, ChevronRight, Download, ExternalLink, Loader2, Minus, Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import useSWR from "swr";

import { Button } from "@/components/ui/button";
import type { Citation } from "@/types";

type ViewerInfo = { title: string; authority: string; page_count: number; source_url: string | null; download_url: string };

/** On-screen width as a percentage of the panel (the image itself is rendered once, at high resolution). */
const ZOOMS = [75, 100, 125, 150, 200];

/**
 * In-app document viewer: renders the cited page (server-side, as an image) with the cited passage
 * highlighted, and lets the reader page through the document. The PDF never runs in the browser.
 */
export function DocumentViewer({ source, onClose }: { source: Citation; onClose: () => void }) {
  const base = `/api/documents/${source.document_id}/versions/${source.version_id}`;
  // A stored version never changes, so its page count is fetched once.
  const { data: info } = useSWR<ViewerInfo>(`${base}/viewer`, { revalidateIfStale: false, revalidateOnReconnect: false });
  const [page, setPage] = useState(source.page_start ?? 1);
  const [zoom, setZoom] = useState(1);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setPage(source.page_start ?? 1);
  }, [source.chunk_id, source.page_start]);
  useEffect(() => {
    setLoading(true);
  }, [page, source.chunk_id]);

  const pages = info?.page_count ?? 0;
  const go = (p: number) => setPage((cur) => (pages ? Math.min(Math.max(1, p), pages) : cur));
  const cited = source.page_start != null && page >= source.page_start && page <= (source.page_end ?? source.page_start);
  const src = `${base}/pages/${page}.png?zoom=2${cited ? `&chunk=${source.chunk_id}` : ""}`;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest("input, textarea")) return;
      if (e.key === "ArrowLeft") go(page - 1);
      if (e.key === "ArrowRight") go(page + 1);
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <div className="flex h-full min-h-0 flex-col bg-muted/60" aria-label="Document viewer">
      <div className="flex items-center gap-2 border-b bg-card/90 px-3 py-2 backdrop-blur">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium" title={source.title}>{source.title}</p>
          <p className="text-[11px] text-muted-foreground">
            {source.authority}
            {source.clause_ref ? ` · Clause ${source.clause_ref}` : ""}
            {source.page_start ? ` · cited on p. ${source.page_start}${source.page_end && source.page_end !== source.page_start ? `–${source.page_end}` : ""}` : ""}
          </p>
        </div>
        <Button variant="ghost" size="icon" className="size-8" onClick={onClose} aria-label="Close document"><X className="size-4" /></Button>
      </div>

      <div className="flex items-center justify-between gap-2 border-b bg-card/70 px-3 py-1.5 text-xs">
        <div className="flex items-center gap-1">
          <Button variant="ghost" size="icon" className="size-7" disabled={page <= 1} onClick={() => go(page - 1)} aria-label="Previous page"><ChevronLeft className="size-4" /></Button>
          <span className="min-w-[88px] text-center tabular-nums text-muted-foreground" aria-live="polite">
            Page {page}{pages ? ` of ${pages}` : ""}
          </span>
          <Button variant="ghost" size="icon" className="size-7" disabled={!!pages && page >= pages} onClick={() => go(page + 1)} aria-label="Next page"><ChevronRight className="size-4" /></Button>
          {!cited && source.page_start && (
            <Button variant="ghost" size="sm" className="h-7 text-xs text-primary" onClick={() => setPage(source.page_start!)}>Back to cited page</Button>
          )}
        </div>
        <div className="flex items-center gap-1">
          <Button variant="ghost" size="icon" className="size-7" disabled={zoom === 0} onClick={() => setZoom((z) => z - 1)} aria-label="Zoom out"><Minus className="size-3.5" /></Button>
          <span className="w-10 text-center tabular-nums text-muted-foreground">{ZOOMS[zoom]}%</span>
          <Button variant="ghost" size="icon" className="size-7" disabled={zoom === ZOOMS.length - 1} onClick={() => setZoom((z) => z + 1)} aria-label="Zoom in"><Plus className="size-3.5" /></Button>
          <a href={info?.download_url ?? `${base}/download`} className="ml-1 inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Download PDF" title="Download PDF">
            <Download className="size-3.5" />
          </a>
          {source.source_url && (
            <a href={source.source_url} target="_blank" rel="noopener noreferrer nofollow" className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Official source" title="Open on the regulator's website">
              <ExternalLink className="size-3.5" />
            </a>
          )}
        </div>
      </div>

      <div className="relative flex-1 overflow-auto p-4">
        {loading && <div className="absolute inset-x-0 top-10 flex justify-center"><Loader2 className="size-5 animate-spin text-muted-foreground" /></div>}
        {/* eslint-disable-next-line @next/next/no-img-element -- authenticated, server-rendered page image */}
        <img
          key={src}
          src={src}
          alt={`Page ${page} of ${source.title}`}
          loading="eager"
          fetchPriority="high"
          decoding="async"
          onLoad={() => {
            setLoading(false);
            // Warm the browser cache for the next page so paging forward is instant.
            if (pages && page < pages) new Image().src = `${base}/pages/${page + 1}.png?zoom=2`;
          }}
          onError={() => setLoading(false)}
          className="mx-auto h-auto max-w-none rounded-sm bg-white shadow-[0_2px_12px_rgba(0,0,0,0.12)] transition-opacity"
          style={{ width: `${ZOOMS[zoom]}%`, opacity: loading ? 0.4 : 1 }}
        />
      </div>
    </div>
  );
}
