"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2, MailCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { FieldError } from "@/components/shared/field-error";
import { PasswordInput, PasswordStrength, passwordProblems } from "@/components/shared/password-input";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, ApiError } from "@/lib/api";

const schema = z
  .object({
    full_name: z.string().trim().min(1, "Enter your name").max(200),
    email: z.email("Enter a valid email address"),
    organization_name: z.string().trim().min(2, "Enter your organization name").max(200),
    password: z.string().max(256),
    confirm: z.string(),
  })
  .superRefine((v, ctx) => {
    const p = passwordProblems(v.password, v.email);
    if (p.length) ctx.addIssue({ code: "custom", path: ["password"], message: p.join(" · ") });
    if (v.password !== v.confirm) ctx.addIssue({ code: "custom", path: ["confirm"], message: "Passwords do not match" });
  });
type Values = z.infer<typeof schema>;

export default function SignupPage() {
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState, watch } = useForm<Values>({ resolver: zodResolver(schema) });

  const onSubmit = async (values: Values) => {
    const { full_name, email, organization_name, password } = values;
    const v = { full_name, email, organization_name, password };
    setError(null);
    try {
      const r = await api<{ message: string; verification_required?: boolean }>("/api/auth/signup", { method: "POST", body: v });
      if (r.verification_required === false) {
        window.location.href = `/login?created=1`;
        return;
      }
      setDone(r.message);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Unable to create account.");
    }
  };

  if (done) {
    return (
      <div className="text-center">
        <div className="mx-auto mb-4 flex size-12 items-center justify-center rounded-full bg-accent">
          <MailCheck className="size-6 text-primary" />
        </div>
        <h1 className="text-xl font-semibold">Check your email</h1>
        <p className="mt-2 text-sm text-muted-foreground">{done} The link expires in 24 hours.</p>
        <Button asChild variant="outline" className="mt-6">
          <Link href="/login">Back to sign in</Link>
        </Button>
      </div>
    );
  }

  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">Create your workspace</h1>
      <p className="mt-1 text-sm text-muted-foreground">You&apos;ll be the administrator of your organization.</p>
      <form onSubmit={handleSubmit(onSubmit)} className="mt-8 space-y-4" noValidate>
        <div className="space-y-1.5">
          <Label htmlFor="full_name">Full name</Label>
          <Input id="full_name" autoComplete="name" {...register("full_name")} />
          <FieldError message={formState.errors.full_name?.message} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="email">Work email</Label>
          <Input id="email" type="email" autoComplete="email" {...register("email")} />
          <FieldError message={formState.errors.email?.message} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="organization_name">Organization</Label>
          <Input id="organization_name" autoComplete="organization" {...register("organization_name")} />
          <FieldError message={formState.errors.organization_name?.message} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="password">Password</Label>
          <PasswordInput id="password" autoComplete="new-password" {...register("password")} />
          <PasswordStrength password={watch("password") || ""} email={watch("email")} />
          <FieldError message={formState.errors.password?.message} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="confirm">Confirm password</Label>
          <PasswordInput id="confirm" autoComplete="new-password" {...register("confirm")} />
          <FieldError message={formState.errors.confirm?.message} />
        </div>
        {error && <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm">{error}</p>}
        <Button type="submit" className="w-full" disabled={formState.isSubmitting}>
          {formState.isSubmitting && <Loader2 className="size-4 animate-spin" />} Create account
        </Button>
      </form>
      <p className="mt-6 text-center text-sm text-muted-foreground">
        Already have an account?{" "}
        <Link href="/login" className="font-medium text-primary hover:underline">Sign in</Link>
      </p>
    </div>
  );
}
