"use client";

import { LogOut } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { useCan, useMe } from "@/components/app/me-context";
import { Logo } from "@/components/shared/logo";
import { ThemeToggle } from "@/components/shared/theme-toggle";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]?.toUpperCase()).join("") || "U";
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
        <DropdownMenuItem onClick={logout}><LogOut className="size-4" /> Sign out</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

const TABS = [
  { href: "/app", label: "Home" },
  { href: "/app/assistant", label: "Chat" },
  { href: "/app/security", label: "Security", permission: "audit.read" },
];

/** Minimal shell: logo, Home / Chat (/ Security) tabs, theme toggle and account menu. Pages own their layout below. */
export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const can = useCan();
  const tabs = TABS.filter((t) => !("permission" in t) || !t.permission || can(t.permission));
  return (
    <div className="flex h-screen flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-card focus:px-3 focus:py-2">
        Skip to content
      </a>
      <header className="z-30 grid h-12 shrink-0 grid-cols-[1fr_auto_1fr] items-center border-b bg-card/80 px-4 backdrop-blur-xl">
        <Logo href="/app" />
        <nav className="flex rounded-lg bg-muted p-0.5" aria-label="Main">
          {tabs.map((t) => {
            const active = t.href === "/app" ? pathname === "/app" : pathname.startsWith(t.href);
            return (
              <Link key={t.href} href={t.href} aria-current={active ? "page" : undefined}
                className={cn("rounded-md px-4 py-1 text-[13px] font-medium transition-colors",
                  active ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}>
                {t.label}
              </Link>
            );
          })}
        </nav>
        <div className="flex items-center justify-end gap-1">
          <ThemeToggle />
          <UserMenu />
        </div>
      </header>
      <main id="main" className="min-h-0 flex-1 overflow-y-auto">
        {children}
      </main>
    </div>
  );
}
