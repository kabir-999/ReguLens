"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Briefcase, Loader2, MoreHorizontal, Pencil, Play, Plus, Target, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import useSWR from "swr";
import { z } from "zod";

import { useCan } from "@/components/app/me-context";
import { StatusBadge, Tag } from "@/components/shared/badges";
import { Confirm } from "@/components/shared/confirm";
import { FieldError } from "@/components/shared/field-error";
import { PageHeader } from "@/components/shared/page-header";
import { EmptyState, ErrorState, ListSkeleton } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";

type Profile = { id: string; name: string; entity_type: string; business_functions: string[]; description: string; created_at: string };
type AssessmentRow = { id: string; status: string; profile: string; entity_type: string; summary: string | null; created_at: string };

const ENTITY_LABEL: Record<string, string> = {
  payment_aggregator: "Payment aggregator", nbfc: "NBFC", bank: "Bank", fintech_lender: "FinTech lending platform",
  investment_platform: "Investment platform", insurance_intermediary: "Insurance intermediary",
};

const schema = z.object({
  name: z.string().trim().min(2, "At least 2 characters").max(200),
  entity_type: z.enum(["payment_aggregator", "nbfc", "bank", "fintech_lender", "investment_platform", "insurance_intermediary"]),
  functions: z.string().max(1200),
  description: z.string().max(3000),
});
type Values = z.infer<typeof schema>;

function ProfileDialog({ open, onOpenChange, profile, onSaved }: { open: boolean; onOpenChange: (o: boolean) => void; profile?: Profile | null; onSaved: () => void }) {
  const { data: types } = useSWR<{ items: { value: string; default_functions: string[] }[] }>("/api/impact/entity-types");
  const { register, handleSubmit, control, formState, reset, watch, setValue } = useForm<Values>({ resolver: zodResolver(schema) });
  useEffect(() => {
    if (open) reset(profile
      ? { name: profile.name, entity_type: profile.entity_type as Values["entity_type"], functions: profile.business_functions.join(", "), description: profile.description }
      : { name: "", entity_type: "payment_aggregator", functions: "", description: "" });
  }, [open, profile, reset]);
  const et = watch("entity_type");
  const defaults = types?.items.find((t) => t.value === et)?.default_functions ?? [];
  const submit = async (v: Values) => {
    const body = { name: v.name, entity_type: v.entity_type, description: v.description,
      business_functions: v.functions.split(",").map((s) => s.trim()).filter(Boolean).slice(0, 12) };
    try {
      await api(profile ? `/api/impact/profiles/${profile.id}` : "/api/impact/profiles", { method: profile ? "PUT" : "POST", body });
      toast.success(profile ? "Profile updated" : "Profile created");
      onOpenChange(false);
      onSaved();
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Could not save profile");
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{profile ? "Edit business profile" : "New business profile"}</DialogTitle>
          <DialogDescription>A hypothetical profile used to identify potentially relevant obligations. It is not a legal determination.</DialogDescription>
        </DialogHeader>
        <form id="profile-form" className="space-y-4" onSubmit={handleSubmit(submit)} noValidate>
          <div className="space-y-1.5"><Label htmlFor="p-name">Profile name</Label><Input id="p-name" {...register("name")} placeholder="e.g. Online PA — domestic" /><FieldError message={formState.errors.name?.message} /></div>
          <div className="space-y-1.5">
            <Label htmlFor="p-type">Entity type</Label>
            <Controller control={control} name="entity_type" render={({ field }) => (
              <Select value={field.value} onValueChange={field.onChange}>
                <SelectTrigger id="p-type"><SelectValue /></SelectTrigger>
                <SelectContent>{Object.entries(ENTITY_LABEL).map(([k, v]) => <SelectItem key={k} value={k}>{v}</SelectItem>)}</SelectContent>
              </Select>
            )} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="p-fn">Business functions <span className="font-normal text-muted-foreground">(comma-separated, up to 12)</span></Label>
            <Input id="p-fn" {...register("functions")} placeholder={defaults.join(", ")} />
            {defaults.length > 0 && (
              <button type="button" className="text-xs text-primary hover:underline" onClick={() => setValue("functions", defaults.join(", "))}>Use defaults for {ENTITY_LABEL[et]}</button>
            )}
          </div>
          <div className="space-y-1.5"><Label htmlFor="p-desc">Description</Label><Textarea id="p-desc" rows={3} {...register("description")} placeholder="Products, customer segments, channels…" /></div>
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" form="profile-form" disabled={formState.isSubmitting}>{formState.isSubmitting && <Loader2 className="size-4 animate-spin" />}Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function ImpactPage() {
  const can = useCan();
  const router = useRouter();
  const { data: profiles, error: pErr, mutate: mutP } = useSWR<{ items: Profile[] }>("/api/impact/profiles");
  const { data: assessments, error: aErr, mutate: mutA } = useSWR<{ items: AssessmentRow[]; total: number }>("/api/impact/assessments?page_size=50", {
    refreshInterval: (d) => (d?.items.some((a) => a.status === "running") ? 4000 : 0),
  });
  const [editing, setEditing] = useState<Profile | null | undefined>(undefined);
  const [running, setRunning] = useState<string | null>(null);

  const run = async (p: Profile) => {
    setRunning(p.id);
    try {
      const r = await api<{ id: string }>(`/api/impact/profiles/${p.id}/assess`, { method: "POST" });
      toast.success("Assessment started");
      router.push(`/app/impact/${r.id}`);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Could not start assessment");
    } finally {
      setRunning(null);
    }
  };

  return (
    <div>
      <PageHeader title="Compliance Impact Assessment"
        description="Identify potentially relevant obligations for a business profile. AI suggestions require human review before they are treated as applicable."
        actions={can("impact.run") && <Button onClick={() => setEditing(null)}><Plus className="size-4" />New profile</Button>} />
      <div className="grid gap-6 lg:grid-cols-[1fr_1.3fr]">
        <section>
          <h2 className="mb-3 text-sm font-medium">Business profiles</h2>
          {pErr ? <ErrorState error={pErr} onRetry={() => mutP()} /> : !profiles ? <ListSkeleton rows={3} /> : !profiles.items.length ? (
            <EmptyState icon={Briefcase} title="No business profiles" description="Create a profile such as a payment aggregator or NBFC to run an assessment."
              action={can("impact.run") && <Button size="sm" onClick={() => setEditing(null)}>Create profile</Button>} />
          ) : (
            <ul className="space-y-3">
              {profiles.items.map((p) => (
                <li key={p.id}>
                  <Card>
                    <CardHeader className="flex flex-row items-start justify-between space-y-0 pb-2">
                      <div><CardTitle className="text-sm font-medium">{p.name}</CardTitle><p className="mt-0.5 text-xs text-muted-foreground">{ENTITY_LABEL[p.entity_type]}</p></div>
                      {can("impact.run") && (
                        <div className="flex items-center gap-1">
                          <Button size="sm" onClick={() => run(p)} disabled={running === p.id}>{running === p.id ? <Loader2 className="size-4 animate-spin" /> : <Play className="size-3.5" />}Assess</Button>
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild><Button variant="ghost" size="icon" className="size-8" aria-label={`Options for ${p.name}`}><MoreHorizontal className="size-4" /></Button></DropdownMenuTrigger>
                            <DropdownMenuContent align="end">
                              <DropdownMenuItem onClick={() => setEditing(p)}><Pencil className="size-4" />Edit</DropdownMenuItem>
                              <Confirm title="Delete profile?" description={`“${p.name}” and its assessments will be deleted. This cannot be undone.`} destructive confirmLabel="Delete"
                                onConfirm={async () => { try { await api(`/api/impact/profiles/${p.id}`, { method: "DELETE" }); toast.success("Profile deleted"); mutP(); mutA(); } catch (e) { toast.error(e instanceof Error ? e.message : "Delete failed"); } }}
                                trigger={<DropdownMenuItem className="text-destructive" onSelect={(e) => e.preventDefault()}><Trash2 className="size-4" />Delete</DropdownMenuItem>} />
                            </DropdownMenuContent>
                          </DropdownMenu>
                        </div>
                      )}
                    </CardHeader>
                    <CardContent>
                      {p.description && <p className="mb-2 line-clamp-2 text-sm text-muted-foreground">{p.description}</p>}
                      <div className="flex flex-wrap gap-1">{(p.business_functions.length ? p.business_functions : ["Default functions for entity type"]).map((f) => <Tag key={f}>{f}</Tag>)}</div>
                    </CardContent>
                  </Card>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section>
          <h2 className="mb-3 text-sm font-medium">Assessments</h2>
          {aErr ? <ErrorState error={aErr} onRetry={() => mutA()} /> : !assessments ? <ListSkeleton rows={4} /> : !assessments.items.length ? (
            <EmptyState icon={Target} title="No assessments yet" description="Run an assessment from a business profile." />
          ) : (
            <ul className="divide-y rounded-lg border bg-card">
              {assessments.items.map((a) => (
                <li key={a.id}>
                  <Link href={`/app/impact/${a.id}`} className="flex items-center gap-3 p-4 hover:bg-muted/40">
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium">{a.profile} <span className="font-normal text-muted-foreground">· {ENTITY_LABEL[a.entity_type] ?? humanize(a.entity_type)}</span></p>
                      {a.summary && <p className="mt-0.5 line-clamp-1 text-xs text-muted-foreground">{a.summary}</p>}
                      <p className="mt-0.5 text-xs text-muted-foreground">{formatDateTime(a.created_at)}</p>
                    </div>
                    {a.status === "running" && <Loader2 className="size-4 animate-spin text-muted-foreground" />}
                    <StatusBadge status={a.status} />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
      <ProfileDialog open={editing !== undefined} onOpenChange={(o) => !o && setEditing(undefined)} profile={editing} onSaved={() => mutP()} />
    </div>
  );
}
