"use client";

import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api";

export function Verify() {
  const token = useSearchParams().get("token") || "";
  const [state, setState] = useState<{ status: "loading" | "ok" | "error"; message: string }>({ status: "loading", message: "" });
  const ran = useRef(false);

  useEffect(() => {
    if (ran.current) return;
    ran.current = true;
    if (token.length < 20) {
      setState({ status: "error", message: "This verification link is incomplete." });
      return;
    }
    api<{ message: string }>("/api/auth/verify-email", { method: "POST", body: { token } })
      .then((r) => setState({ status: "ok", message: r.message }))
      .catch((e) => setState({ status: "error", message: e instanceof ApiError ? e.message : "Verification failed." }));
  }, [token]);

  return (
    <div className="text-center" aria-live="polite">
      {state.status === "loading" && (
        <>
          <Loader2 className="mx-auto size-8 animate-spin text-muted-foreground" />
          <p className="mt-4 text-sm text-muted-foreground">Verifying your email…</p>
        </>
      )}
      {state.status === "ok" && (
        <>
          <CheckCircle2 className="mx-auto size-10 text-success" />
          <h1 className="mt-4 text-xl font-semibold">Email verified</h1>
          <p className="mt-2 text-sm text-muted-foreground">{state.message}</p>
          <Button asChild className="mt-6"><Link href="/login">Sign in</Link></Button>
        </>
      )}
      {state.status === "error" && (
        <>
          <XCircle className="mx-auto size-10 text-destructive" />
          <h1 className="mt-4 text-xl font-semibold">Verification failed</h1>
          <p className="mt-2 text-sm text-muted-foreground">{state.message}</p>
          <p className="mt-1 text-sm text-muted-foreground">Sign in to request a new verification link.</p>
          <Button asChild variant="outline" className="mt-6"><Link href="/login">Go to sign in</Link></Button>
        </>
      )}
    </div>
  );
}
