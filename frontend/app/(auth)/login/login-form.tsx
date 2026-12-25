"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { FieldError } from "@/components/shared/field-error";
import { PasswordInput } from "@/components/shared/password-input";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, ApiError, ensureCsrf } from "@/lib/api";

const schema = z.object({
  email: z.email("Enter a valid email address"),
  password: z.string().min(1, "Enter your password"),
});
type Values = z.infer<typeof schema>;

/** Only allow same-site relative redirects (prevents open redirects via ?next=). */
export function safeNext(next: string | null): string {
  const home = "/app";
  const chat = "/app/assistant";
  if (!next || next.includes("\\")) return home;
  const path = next.split("?")[0];
  return path === home || path === chat || path === "/app/security" || path.startsWith(`${chat}/`) ? next : home;
}

export function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const [unverified, setUnverified] = useState<string | null>(null);
  const { register, handleSubmit, formState } = useForm<Values>({ resolver: zodResolver(schema) });

  const onSubmit = async (v: Values) => {
    setError(null);
    setUnverified(null);
    try {
      await ensureCsrf(true);
      await api("/api/auth/login", { method: "POST", body: v });
      router.replace(safeNext(params.get("next")));
      router.refresh();
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "Unable to sign in. Please try again.";
      if (e instanceof ApiError && e.status === 403 && /verify/i.test(msg)) setUnverified(v.email);
      setError(msg);
    }
  };

  const resend = async () => {
    if (!unverified) return;
    try {
      const r = await api<{ message: string }>("/api/auth/resend-verification", { method: "POST", body: { email: unverified } });
      setError(r.message);
      setUnverified(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not resend verification email");
    }
  };

  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Welcome back</h1>
      <p className="mt-1 text-sm text-muted-foreground">Sign in to your ReguLens workspace.</p>
      <form onSubmit={handleSubmit(onSubmit)} className="mt-8 space-y-4" noValidate>
        {params.get("created") === "1" && (
          <p className="rounded-md border border-success/30 bg-success/5 px-3 py-2 text-sm text-success">
            Account created. Sign in to start chatting.
          </p>
        )}
        {params.get("reset") === "1" && (
          <p className="rounded-md border border-success/30 bg-success/5 px-3 py-2 text-sm text-success">
            Password updated. Sign in with your new password.
          </p>
        )}
        <div className="space-y-1.5">
          <Label htmlFor="email">Work email</Label>
          <Input id="email" type="email" autoComplete="email" autoFocus aria-invalid={!!formState.errors.email} {...register("email")} />
          <FieldError message={formState.errors.email?.message} />
        </div>
        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <Label htmlFor="password">Password</Label>
            <Link href="/forgot-password" className="text-xs text-primary hover:underline">
              Forgot password?
            </Link>
          </div>
          <PasswordInput id="password" autoComplete="current-password" aria-invalid={!!formState.errors.password} {...register("password")} />
          <FieldError message={formState.errors.password?.message} />
        </div>
        {error && (
          <div role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm">
            {error}
            {unverified && (
              <button type="button" onClick={resend} className="ml-1 font-medium text-primary hover:underline">
                Resend verification email
              </button>
            )}
          </div>
        )}
        <Button type="submit" className="w-full" disabled={formState.isSubmitting}>
          {formState.isSubmitting && <Loader2 className="size-4 animate-spin" />} Sign in
        </Button>
      </form>
      <p className="mt-6 text-center text-sm text-muted-foreground">
        New to ReguLens?{" "}
        <Link href="/signup" className="font-medium text-primary hover:underline">
          Create an account
        </Link>
      </p>
    </div>
  );
}
