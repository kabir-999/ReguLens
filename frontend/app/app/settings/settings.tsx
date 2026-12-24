"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2, LogOut, Monitor, Trash2, UserPlus } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import useSWR from "swr";
import { z } from "zod";

import { useCan, useMe } from "@/components/app/me-context";
import { StatusBadge, Tag } from "@/components/shared/badges";
import { Confirm } from "@/components/shared/confirm";
import { FieldError } from "@/components/shared/field-error";
import { PageHeader } from "@/components/shared/page-header";
import { Pagination } from "@/components/shared/pagination";
import { PasswordInput, PasswordStrength, passwordProblems } from "@/components/shared/password-input";
import { ErrorState, ListSkeleton } from "@/components/shared/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, ApiError, qs } from "@/lib/api";
import { formatDateTime, humanize, relativeTime, ROLE_LABEL } from "@/lib/format";
import { useQueryState } from "@/lib/use-query-state";
import type { Member } from "@/types";

type SessionRow = { id: string; created_at: string; last_seen_at: string; expires_at: string; ip_address: string | null; user_agent: string | null; current: boolean };

function describeAgent(ua: string | null) {
  if (!ua) return "Unknown device";
  const browser = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "Browser";
  const os = /Mac OS X/.test(ua) ? "macOS" : /Windows/.test(ua) ? "Windows" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Linux/.test(ua) ? "Linux" : "";
  return [browser, os].filter(Boolean).join(" on ");
}

const pwSchema = z.object({ current_password: z.string().min(1, "Enter your current password"), new_password: z.string(), confirm: z.string() })
  .superRefine((v, ctx) => {
    const p = passwordProblems(v.new_password);
    if (p.length) ctx.addIssue({ code: "custom", path: ["new_password"], message: p.join(" · ") });
    if (v.new_password !== v.confirm) ctx.addIssue({ code: "custom", path: ["confirm"], message: "Passwords do not match" });
  });

function Security() {
  const me = useMe();
  const { data: sessions, error, mutate } = useSWR<SessionRow[]>("/api/auth/sessions");
  const { register, handleSubmit, formState, reset, watch } = useForm<z.infer<typeof pwSchema>>({ resolver: zodResolver(pwSchema) });
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader><CardTitle className="text-sm font-medium">Profile</CardTitle></CardHeader>
        <CardContent className="space-y-3 text-sm">
          <div><p className="text-xs text-muted-foreground">Name</p><p>{me.full_name}</p></div>
          <div><p className="text-xs text-muted-foreground">Email</p><p>{me.email} {me.email_verified ? <Tag tone="success">Verified</Tag> : <Tag tone="warning">Not verified</Tag>}</p></div>
          <div><p className="text-xs text-muted-foreground">Role in {me.active_organization?.name ?? "organization"}</p><p>{me.active_organization ? ROLE_LABEL[me.active_organization.role] : "—"}{me.is_superadmin && " · Super Admin"}</p></div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle className="text-sm font-medium">Change password</CardTitle><CardDescription>All other sessions will be signed out.</CardDescription></CardHeader>
        <CardContent>
          <form className="space-y-3" noValidate onSubmit={handleSubmit(async (v) => {
            try {
              const r = await api<{ message: string }>("/api/auth/change-password", { method: "POST", body: { current_password: v.current_password, new_password: v.new_password } });
              toast.success(r.message); reset(); mutate();
            } catch (e) { toast.error(e instanceof ApiError ? e.message : "Could not change password"); }
          })}>
            <div className="space-y-1.5"><Label htmlFor="cur">Current password</Label><PasswordInput id="cur" autoComplete="current-password" {...register("current_password")} /><FieldError message={formState.errors.current_password?.message} /></div>
            <div className="space-y-1.5"><Label htmlFor="new">New password</Label><PasswordInput id="new" autoComplete="new-password" {...register("new_password")} /><PasswordStrength password={watch("new_password") || ""} email={me.email} /><FieldError message={formState.errors.new_password?.message} /></div>
            <div className="space-y-1.5"><Label htmlFor="conf">Confirm new password</Label><PasswordInput id="conf" autoComplete="new-password" {...register("confirm")} /><FieldError message={formState.errors.confirm?.message} /></div>
            <Button type="submit" disabled={formState.isSubmitting}>{formState.isSubmitting && <Loader2 className="size-4 animate-spin" />}Update password</Button>
          </form>
        </CardContent>
      </Card>
      <Card className="lg:col-span-2">
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <div><CardTitle className="text-sm font-medium">Active sessions</CardTitle><CardDescription>Devices currently signed in to your account.</CardDescription></div>
          {sessions && sessions.length > 1 && (
            <Confirm title="Sign out all other sessions?" description="Every device except this one will be signed out." confirmLabel="Sign out others"
              onConfirm={async () => { try { const r = await api<{ message: string }>("/api/auth/sessions/revoke-others", { method: "POST" }); toast.success(r.message); mutate(); } catch (e) { toast.error(e instanceof Error ? e.message : "Failed"); } }}
              trigger={<Button variant="outline" size="sm"><LogOut className="size-4" />Sign out others</Button>} />
          )}
        </CardHeader>
        <CardContent>
          {error ? <ErrorState error={error} /> : !sessions ? <ListSkeleton rows={2} /> : (
            <ul className="divide-y">
              {sessions.map((s) => (
                <li key={s.id} className="flex items-center gap-3 py-3">
                  <Monitor className="size-4 text-muted-foreground" />
                  <div className="min-w-0 flex-1 text-sm">
                    <p>{describeAgent(s.user_agent)} {s.current && <Tag tone="success">This device</Tag>}</p>
                    <p className="text-xs text-muted-foreground">{s.ip_address ?? "Unknown IP"} · active {relativeTime(s.last_seen_at)} · signed in {formatDateTime(s.created_at)}</p>
                  </div>
                  {!s.current && (
                    <Button variant="ghost" size="sm" onClick={async () => { try { await api(`/api/auth/sessions/${s.id}`, { method: "DELETE" }); toast.success("Session revoked"); mutate(); } catch (e) { toast.error(e instanceof Error ? e.message : "Failed"); } }}>Revoke</Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function Organization() {
  const can = useCan();
  const me = useMe();
  const { data, error, mutate } = useSWR<{ id: string; name: string; members: Member[]; roles: { key: string; name: string; description: string }[] }>("/api/organization");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("viewer");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const manage = can("org.members.manage");
  if (error) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (!data) return <ListSkeleton />;
  const add = async () => {
    setBusy(true);
    try { await api("/api/organization/members", { method: "POST", body: { email, role } }); toast.success("Member added"); setOpen(false); setEmail(""); mutate(); }
    catch (e) { toast.error(e instanceof ApiError ? e.message : "Could not add member"); }
    finally { setBusy(false); }
  };
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <div><CardTitle className="text-sm font-medium">{data.name}</CardTitle><CardDescription>{data.members.length} member{data.members.length === 1 ? "" : "s"}</CardDescription></div>
          {manage && (
            <Dialog open={open} onOpenChange={setOpen}>
              <DialogTrigger asChild><Button size="sm"><UserPlus className="size-4" />Add member</Button></DialogTrigger>
              <DialogContent>
                <DialogHeader><DialogTitle>Add a member</DialogTitle><DialogDescription>The person must already have a verified ReguLens account.</DialogDescription></DialogHeader>
                <div className="space-y-3">
                  <div className="space-y-1.5"><Label htmlFor="m-email">Email</Label><Input id="m-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
                  <div className="space-y-1.5"><Label htmlFor="m-role">Role</Label>
                    <Select value={role} onValueChange={setRole}><SelectTrigger id="m-role"><SelectValue /></SelectTrigger>
                      <SelectContent>{data.roles.map((r) => <SelectItem key={r.key} value={r.key}>{r.name}</SelectItem>)}</SelectContent></Select>
                    <p className="text-xs text-muted-foreground">{data.roles.find((r) => r.key === role)?.description}</p></div>
                </div>
                <DialogFooter><Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button><Button onClick={add} disabled={busy || !/^\S+@\S+\.\S+$/.test(email)}>{busy && <Loader2 className="size-4 animate-spin" />}Add</Button></DialogFooter>
              </DialogContent>
            </Dialog>
          )}
        </CardHeader>
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-y bg-muted/40 text-left text-xs text-muted-foreground"><tr><th className="px-4 py-2 font-medium">Member</th><th className="px-4 py-2 font-medium">Role</th><th className="px-4 py-2 font-medium">Last sign-in</th><th className="px-4 py-2" /></tr></thead>
              <tbody className="divide-y">
                {data.members.map((m) => (
                  <tr key={m.user_id}>
                    <td className="px-4 py-2.5"><p className="font-medium">{m.full_name} {m.user_id === me.id && <span className="text-xs text-muted-foreground">(you)</span>}</p><p className="text-xs text-muted-foreground">{m.email}</p></td>
                    <td className="px-4 py-2.5">
                      {manage && m.user_id !== me.id ? (
                        <Select value={m.role} onValueChange={async (v) => { try { await api(`/api/organization/members/${m.user_id}`, { method: "PATCH", body: { role: v } }); toast.success("Role updated"); mutate(); } catch (e) { toast.error(e instanceof ApiError ? e.message : "Failed"); } }}>
                          <SelectTrigger className="h-8 w-48" aria-label={`Role for ${m.full_name}`}><SelectValue /></SelectTrigger>
                          <SelectContent>{data.roles.map((r) => <SelectItem key={r.key} value={r.key}>{r.name}</SelectItem>)}</SelectContent>
                        </Select>
                      ) : m.role_name}
                    </td>
                    <td className="px-4 py-2.5 text-muted-foreground">{m.last_login_at ? relativeTime(m.last_login_at) : "Never"}</td>
                    <td className="px-4 py-2.5 text-right">
                      {manage && m.user_id !== me.id && (
                        <Confirm title={`Remove ${m.full_name}?`} description="They will immediately lose access to this organization's data." destructive confirmLabel="Remove"
                          onConfirm={async () => { try { await api(`/api/organization/members/${m.user_id}`, { method: "DELETE" }); toast.success("Member removed"); mutate(); } catch (e) { toast.error(e instanceof ApiError ? e.message : "Failed"); } }}
                          trigger={<Button variant="ghost" size="icon" aria-label={`Remove ${m.full_name}`}><Trash2 className="size-4" /></Button>} />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle className="text-sm font-medium">Roles</CardTitle></CardHeader>
        <CardContent><dl className="grid gap-3 sm:grid-cols-2">{data.roles.map((r) => <div key={r.key}><dt className="text-sm font-medium">{r.name}</dt><dd className="text-xs text-muted-foreground">{r.description}</dd></div>)}</dl></CardContent>
      </Card>
    </div>
  );
}

type AuditRow = { id: number; action: string; severity: string; actor: string | null; target_type: string | null; target_id: string | null; ip_address: string | null; details: Record<string, unknown>; created_at: string };

function AuditLog() {
  const [page, setPage] = useState(1);
  const [severity, setSeverity] = useState("");
  const { data, error, mutate } = useSWR<{ items: AuditRow[]; total: number }>(`/api/audit-logs${qs({ page, page_size: 50, severity })}`, { keepPreviousData: true });
  if (error) return <ErrorState error={error} onRetry={() => mutate()} />;
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between space-y-0">
        <div><CardTitle className="text-sm font-medium">Audit log</CardTitle><CardDescription>Append-only record of security-relevant actions in this organization.</CardDescription></div>
        <Select value={severity || "all"} onValueChange={(v) => { setSeverity(v === "all" ? "" : v); setPage(1); }}>
          <SelectTrigger className="h-8 w-36" aria-label="Severity"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="all">All severities</SelectItem><SelectItem value="info">Info</SelectItem><SelectItem value="warning">Warning</SelectItem><SelectItem value="critical">Critical</SelectItem></SelectContent>
        </Select>
      </CardHeader>
      <CardContent className="p-0">
        {!data ? <div className="p-4"><ListSkeleton /></div> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-y bg-muted/40 text-left text-xs text-muted-foreground"><tr><th className="px-4 py-2 font-medium">Time</th><th className="px-4 py-2 font-medium">Action</th><th className="px-4 py-2 font-medium">Actor</th><th className="px-4 py-2 font-medium">Target</th><th className="px-4 py-2 font-medium">IP</th></tr></thead>
              <tbody className="divide-y">
                {data.items.map((r) => (
                  <tr key={r.id}>
                    <td className="whitespace-nowrap px-4 py-2 text-muted-foreground">{formatDateTime(r.created_at)}</td>
                    <td className="px-4 py-2"><span className="font-mono text-xs">{r.action}</span> {r.severity !== "info" && <StatusBadge status={r.severity === "warning" ? "awaiting_review" : "failed"} className="ml-1" />}</td>
                    <td className="px-4 py-2">{r.actor ?? "System"}</td>
                    <td className="px-4 py-2 text-xs text-muted-foreground">{r.target_type ? `${humanize(r.target_type)}` : "—"}</td>
                    <td className="px-4 py-2 font-mono text-xs text-muted-foreground">{r.ip_address ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!data.items.length && <p className="p-6 text-center text-sm text-muted-foreground">No audit entries.</p>}
            <div className="px-4 pb-4"><Pagination page={page} pageSize={50} total={data.total} onPage={setPage} /></div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function Settings() {
  const can = useCan();
  const { get, set } = useQueryState();
  const tab = get("tab") || "security";
  return (
    <div>
      <PageHeader title="Settings" description="Your account, sessions and organization." />
      <Tabs value={tab} onValueChange={(v) => set({ tab: v === "security" ? null : v })}>
        <TabsList>
          <TabsTrigger value="security">Profile & security</TabsTrigger>
          {can("org.members.read") && <TabsTrigger value="organization">Organization</TabsTrigger>}
          {can("audit.read") && <TabsTrigger value="audit">Audit log</TabsTrigger>}
        </TabsList>
        <TabsContent value="security" className="mt-4"><Security /></TabsContent>
        {can("org.members.read") && <TabsContent value="organization" className="mt-4"><Organization /></TabsContent>}
        {can("audit.read") && <TabsContent value="audit" className="mt-4"><AuditLog /></TabsContent>}
      </Tabs>
    </div>
  );
}
