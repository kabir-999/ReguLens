import { ShieldCheck } from "lucide-react";

import { Logo } from "@/components/shared/logo";
import { ThemeToggle } from "@/components/shared/theme-toggle";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_minmax(0,560px)]">
      <aside className="relative hidden overflow-hidden bg-sidebar p-10 text-white lg:flex lg:flex-col">
        <div className="grid-bg absolute inset-0 opacity-[0.07]" aria-hidden />
        <Logo inverted className="relative" />
        <div className="relative mt-auto max-w-md">
          <p className="text-2xl font-semibold leading-snug tracking-tight text-balance">
            Regulatory intelligence. Without the complexity.
          </p>
          <p className="mt-3 text-sm text-slate-400">
            Research RBI, SEBI and IRDAI regulations with cited, verified answers — every claim linked back to the exact clause.
          </p>
          <ul className="mt-8 space-y-3 text-sm text-slate-300">
            {[
              "Answers grounded in official regulatory text",
              "Change detection across versions and amendments",
              "Human approval before any compliance action is created",
            ].map((t) => (
              <li key={t} className="flex items-start gap-2">
                <ShieldCheck className="mt-0.5 size-4 shrink-0 text-indigo-400" aria-hidden />
                {t}
              </li>
            ))}
          </ul>
        </div>
      </aside>
      <main className="flex flex-col px-6 py-6 sm:px-10">
        <div className="flex items-center justify-between">
          <Logo className="lg:invisible" />
          <ThemeToggle />
        </div>
        <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center py-10">{children}</div>
        <p className="text-center text-xs text-muted-foreground">
          ReguLens provides research assistance, not legal advice.
        </p>
      </main>
    </div>
  );
}
