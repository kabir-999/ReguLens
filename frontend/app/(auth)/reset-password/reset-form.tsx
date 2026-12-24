"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { FieldError } from "@/components/shared/field-error";
import { PasswordInput, PasswordStrength, passwordProblems } from "@/components/shared/password-input";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { api, ApiError } from "@/lib/api";

const schema = z
  .object({ password: z.string().max(256), confirm: z.string() })
  .superRefine((v, ctx) => {
    const p = passwordProblems(v.password);
    if (p.length) ctx.addIssue({ code: "custom", path: ["password"], message: p.join(" · ") });
    if (v.password !== v.confirm) ctx.addIssue({ code: "custom", path: ["confirm"], message: "Passwords do not match" });
  });

export function ResetForm() {
  const token = useSearchParams().get("token") || "";
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState, watch } = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema) });

  if (token.length < 20) {
    return (
      <div>
        <h1 className="text-xl font-semibold">Invalid reset link</h1>
        <p className="mt-2 text-sm text-muted-foreground">This link is incomplete or malformed. Request a new one.</p>
        <Button asChild className="mt-6"><Link href="/forgot-password">Request a new link</Link></Button>
      </div>
    );
  }

  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Choose a new password</h1>
      <p className="mt-1 text-sm text-muted-foreground">All existing sessions will be signed out.</p>
      <form
        className="mt-8 space-y-4"
        noValidate
        onSubmit={handleSubmit(async (v) => {
          setError(null);
          try {
            await api("/api/auth/reset-password", { method: "POST", body: { token, password: v.password } });
            router.replace("/login?reset=1");
          } catch (e) {
            setError(e instanceof ApiError ? e.message : "Unable to reset password.");
          }
        })}
      >
        <div className="space-y-1.5">
          <Label htmlFor="password">New password</Label>
          <PasswordInput id="password" autoComplete="new-password" autoFocus {...register("password")} />
          <PasswordStrength password={watch("password") || ""} />
          <FieldError message={formState.errors.password?.message} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="confirm">Confirm password</Label>
          <PasswordInput id="confirm" autoComplete="new-password" {...register("confirm")} />
          <FieldError message={formState.errors.confirm?.message} />
        </div>
        {error && (
          <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm">
            {error} <Link href="/forgot-password" className="text-primary hover:underline">Request a new link</Link>
          </p>
        )}
        <Button type="submit" className="w-full" disabled={formState.isSubmitting}>
          {formState.isSubmitting && <Loader2 className="size-4 animate-spin" />} Update password
        </Button>
      </form>
    </div>
  );
}
