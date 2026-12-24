"use client";

import { Bell, Building2, Check, ChevronsUpDown, LogOut, Menu, Settings, UserRound } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import useSWR from "swr";

import { useMe } from "@/components/app/me-context";
import { NAV } from "@/components/app/nav";
import { Logo } from "@/components/shared/logo";
import { ThemeToggle } from "@/components/shared/theme-toggle";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { api } from "@/lib/api";
import { ROLE_LABEL, relativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";

function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]?.toUpperCase()).join("") || "U";
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const me = useMe();
  const pathname = usePathname();

  const switchOrg = async (id: string) => {
    try {
      await api("/api/auth/switch-organization", { method: "POST", body: { organization_id: id } });
      toast.success("Organization switched");
      window.location.href = "/app";
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not switch organization");
    }
  };

  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground">
      <div className="flex h-14 items-center px-4">
        <Logo href="/app" inverted />
      </div>
      <div className="px-3 pb-3">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button className="flex w-full items-center gap-2 rounded-md border border-sidebar-border bg-sidebar-accent px-2.5 py-2 text-left text-sm hover:bg-white/5">
              <Building2 className="size-4 shrink-0 text-sidebar-muted" />
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium text-white">{me.active_organization?.name ?? "No organization"}</span>
                <span className="block truncate text-[11px] text-sidebar-muted">
                  {me.active_organization ? ROLE_LABEL[me.active_organization.role] : me.is_superadmin ? "Super Admin" : "—"}
                </span>
              </span>
              <ChevronsUpDown className="size-3.5 text-sidebar-muted" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-60">
            <DropdownMenuLabel>Organizations</DropdownMenuLabel>
            {me.organizations.map((o) => (
              <DropdownMenuItem key={o.id} onClick={() => o.id !== me.active_organization?.id && switchOrg(o.id)}>
                <span className="flex-1 truncate">{o.name}</span>
                {o.id === me.active_organization?.id && <Check className="size-4" />}
              </DropdownMenuItem>
            ))}
            {me.organizations.length === 0 && <DropdownMenuItem disabled>No memberships</DropdownMenuItem>}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 pb-4" aria-label="Application">
        {NAV.map((group) => {
          const items = group.items.filter((i) => !i.permission || me.permissions.includes(i.permission));
          if (!items.length) return null;
          return (
            <div key={group.section}>
              <p className="mb-1 px-2 text-[11px] font-medium uppercase tracking-wider text-sidebar-muted">{group.section}</p>
              <ul className="space-y-0.5">
                {items.map(({ href, label, icon: Icon, exact }) => {
                  const active = exact ? pathname === href : pathname === href || pathname.startsWith(`${href}/`);
                  return (
                    <li key={href}>
                      <Link
                        href={href}
                        onClick={onNavigate}
                        aria-current={active ? "page" : undefined}
                        className={cn(
                          "flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm transition-colors",
                          active ? "bg-white/10 font-medium text-white" : "hover:bg-white/5 hover:text-white",
                        )}
                      >
                        <Icon className={cn("size-4", active ? "text-indigo-300" : "text-sidebar-muted")} />
                        {label}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </nav>
      {!me.email_verified && (
        <p className="mx-3 mb-3 rounded-md bg-warning/15 px-2.5 py-2 text-[11px] text-amber-200">Your email address is not verified.</p>
      )}
    </div>
  );
}

type Notif = { id: string; kind: string; title: string; body: string; link: string | null; read: boolean; created_at: string };

function Notifications() {
  const router = useRouter();
  const { data, mutate } = useSWR<{ items: Notif[]; unread: number }>("/api/notifications?limit=20", { refreshInterval: 60_000 });
  const open = async (n: Notif) => {
    if (!n.read) await api(`/api/notifications/${n.id}/read`, { method: "POST" }).catch(() => undefined);
    mutate();
    if (n.link && n.link.startsWith("/app")) router.push(n.link);
  };
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="icon" className="relative size-9" aria-label={`Notifications${data?.unread ? `, ${data.unread} unread` : ""}`}>
          <Bell className="size-4" />
          {!!data?.unread && (
            <span className="absolute top-1.5 right-1.5 flex size-4 items-center justify-center rounded-full bg-primary text-[9px] font-semibold text-primary-foreground tabular">
              {data.unread > 9 ? "9+" : data.unread}
            </span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 p-0">
        <div className="flex items-center justify-between border-b px-3 py-2">
          <p className="text-sm font-medium">Notifications</p>
          {!!data?.unread && (
            <button
              className="text-xs text-primary hover:underline"
              onClick={async () => {
                await api("/api/notifications/read-all", { method: "POST" });
                mutate();
              }}
            >
              Mark all read
            </button>
          )}
        </div>
        <div className="max-h-96 overflow-y-auto">
          {!data?.items.length && <p className="px-3 py-8 text-center text-sm text-muted-foreground">You&apos;re all caught up.</p>}
          {data?.items.map((n) => (
            <button key={n.id} onClick={() => open(n)} className="flex w-full gap-2 border-b px-3 py-2.5 text-left last:border-0 hover:bg-muted/60">
              <span className={cn("mt-1.5 size-1.5 shrink-0 rounded-full", n.read ? "bg-transparent" : "bg-primary")} />
              <span className="min-w-0">
                <span className="block text-sm">{n.title}</span>
                {n.body && <span className="block truncate text-xs text-muted-foreground">{n.body}</span>}
                <span className="block text-[11px] text-muted-foreground">{relativeTime(n.created_at)}</span>
              </span>
            </button>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  );
}

function UserMenu() {
  const me = useMe();
  const logout = async () => {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } finally {
      window.location.href = "/login";
    }
  };
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className="rounded-full focus-visible:outline-2" aria-label="Account menu">
          <Avatar className="size-8">
            <AvatarFallback className="bg-accent text-xs font-medium text-accent-foreground">{initials(me.full_name)}</AvatarFallback>
          </Avatar>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel className="font-normal">
          <p className="truncate text-sm font-medium">{me.full_name}</p>
          <p className="truncate text-xs text-muted-foreground">{me.email}</p>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild><Link href="/app/settings"><UserRound className="size-4" /> Profile & security</Link></DropdownMenuItem>
        <DropdownMenuItem asChild><Link href="/app/settings?tab=organization"><Settings className="size-4" /> Organization</Link></DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={logout}><LogOut className="size-4" /> Sign out</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const [mobileOpen, setMobileOpen] = useState(false);
  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-card focus:px-3 focus:py-2">
        Skip to content
      </a>
      <aside className="fixed inset-y-0 left-0 hidden w-60 border-r border-sidebar-border lg:block">
        <Sidebar />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col lg:pl-60">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background/85 px-4 backdrop-blur sm:px-6">
          <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open navigation"><Menu className="size-5" /></Button>
            </SheetTrigger>
            <SheetContent side="left" className="w-64 border-0 p-0">
              <SheetTitle className="sr-only">Navigation</SheetTitle>
              <Sidebar onNavigate={() => setMobileOpen(false)} />
            </SheetContent>
          </Sheet>
          <div className="ml-auto flex items-center gap-1">
            <ThemeToggle />
            <Notifications />
            <UserMenu />
          </div>
        </header>
        <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8">
          {children}
        </main>
      </div>
    </div>
  );
}
