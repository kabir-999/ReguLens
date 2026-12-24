import Link from "next/link";

import { cn } from "@/lib/utils";

export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className={cn("size-7", className)}>
      <rect width="32" height="32" rx="8" fill="#007AFF" />
      <circle cx="14" cy="14" r="6.5" fill="none" stroke="white" strokeWidth="2.4" />
      <path d="M19 19l5.5 5.5" stroke="white" strokeWidth="2.6" strokeLinecap="round" />
      <path d="M11 14h6M14 11v6" stroke="white" strokeWidth="1.6" strokeLinecap="round" opacity="0.85" />
    </svg>
  );
}

export function Logo({ href = "/", className, inverted }: { href?: string; className?: string; inverted?: boolean }) {
  return (
    <Link href={href} className={cn("flex items-center gap-2 font-semibold tracking-tight", className)} aria-label="ReguLens home">
      <LogoMark />
      <span className={cn("text-[15px]", inverted ? "text-white" : "text-foreground")}>ReguLens</span>
    </Link>
  );
}
