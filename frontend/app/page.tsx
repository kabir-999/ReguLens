import {
  ArrowRight,
  Bell,
  CheckCircle2,
  FileSearch,
  GitCompareArrows,
  KeyRound,
  Layers,
  ListChecks,
  Lock,
  Network,
  ScrollText,
  Search,
  ShieldCheck,
  Upload,
  Workflow,
} from "lucide-react";
import Link from "next/link";

import { AssistantPreview, DiffPreview, GraphPreview } from "@/components/marketing/previews";
import { Logo } from "@/components/shared/logo";
import { ThemeToggle } from "@/components/shared/theme-toggle";
import { Button } from "@/components/ui/button";

const capabilities = [
  { icon: Search, title: "Regulatory Explorer", body: "Full-text and semantic search across circulars, master directions and regulations, filtered by authority, type, topic, dates and status." },
  { icon: FileSearch, title: "Cited research assistant", body: "Answers built only from retrieved clauses. Every statement links to its source document, clause and page; unsupported claims are flagged." },
  { icon: GitCompareArrows, title: "Change intelligence", body: "Clause-level comparison between versions and amending circulars, classified as new, modified, removed, clarified, superseded or potentially conflicting." },
  { icon: Layers, title: "Impact assessment", body: "Map potentially relevant obligations to your business profile and functions. Suggestions stay suggestions until a reviewer confirms them." },
  { icon: ListChecks, title: "Action Centre", body: "Turn findings into tasks with owners, deadlines, comments, evidence and an approval workflow with segregation of duties." },
  { icon: ScrollText, title: "Reports", body: "Change, impact, comparison and research reports with sources, clauses, timestamps, confidence indicators and PDF export." },
];

const steps = [
  { icon: Bell, title: "Discover", body: "New documents are found through the regulators' official public feeds, within their robots rules and request limits." },
  { icon: Upload, title: "Extract", body: "PDFs are parsed with layout-aware extraction, table recovery and OCR fallback, then split along clause boundaries." },
  { icon: Network, title: "Connect", body: "References, amendments and supersessions are recorded with evidence and confidence in a PostgreSQL knowledge graph." },
  { icon: Workflow, title: "Analyse", body: "Specialised agents research, compare, assess impact and verify claims; you approve before any action is created." },
];

const security = [
  { icon: KeyRound, title: "Strong authentication", body: "Argon2id password hashing, server-side sessions in HttpOnly cookies, CSRF protection and rate limiting." },
  { icon: Lock, title: "Tenant isolation", body: "Every query is scoped to your organization on the server. Private uploads are never visible to other organizations." },
  { icon: ShieldCheck, title: "Role-based access", body: "Five roles from Viewer to Organization Admin. Approvals require reviewer rights, and assignees cannot approve their own work." },
  { icon: CheckCircle2, title: "Auditable by design", body: "Sign-ins, approvals, exports and permission denials are written to an append-only audit log." },
];

const authorities = [
  { code: "RBI", name: "Reserve Bank of India", note: "Notifications discovered automatically from the official RSS feed." },
  { code: "SEBI", name: "Securities and Exchange Board of India", note: "Circulars, master circulars and regulations from the official RSS feed." },
  { code: "IRDAI", name: "Insurance Regulatory and Development Authority of India", note: "Added by administrator upload — the site's robots policy disallows automated access, and we respect it." },
];

export default function Landing() {
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-40 border-b border-transparent bg-background/80 backdrop-blur supports-[backdrop-filter]:bg-background/60">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-6">
          <Logo />
          <nav className="hidden items-center gap-6 text-sm text-muted-foreground md:flex" aria-label="Primary">
            <a href="#capabilities" className="hover:text-foreground">Capabilities</a>
            <a href="#how" className="hover:text-foreground">How it works</a>
            <a href="#security" className="hover:text-foreground">Security</a>
            <a href="#authorities" className="hover:text-foreground">Coverage</a>
          </nav>
          <div className="flex items-center gap-2">
            <ThemeToggle />
            <Button asChild variant="ghost" size="sm"><Link href="/login">Sign in</Link></Button>
            <Button asChild size="sm"><Link href="/signup">Get Started</Link></Button>
          </div>
        </div>
      </header>

      <main>
        {/* 1. Hero */}
        <section className="relative overflow-hidden">
          <div className="grid-bg absolute inset-0 [mask-image:radial-gradient(ellipse_at_top,black_30%,transparent_70%)]" aria-hidden />
          <div className="relative mx-auto max-w-6xl px-6 pt-20 pb-16 text-center sm:pt-28">
            <p className="mx-auto mb-5 inline-flex items-center gap-2 rounded-full border bg-card px-3 py-1 text-xs text-muted-foreground">
              <span className="size-1.5 rounded-full bg-primary" /> RBI · SEBI · IRDAI
            </p>
            <h1 className="mx-auto max-w-3xl text-4xl font-semibold tracking-tight text-balance sm:text-6xl">
              Understand regulations. Anticipate changes. Stay ahead.
            </h1>
            <p className="mx-auto mt-5 max-w-2xl text-base text-muted-foreground text-balance sm:text-lg">
              An intelligent regulatory research and compliance platform that transforms complex financial regulations into actionable intelligence.
            </p>
            <div className="mt-8 flex flex-wrap justify-center gap-3">
              <Button asChild size="lg"><Link href="/signup">Get Started <ArrowRight className="size-4" /></Link></Button>
              <Button asChild size="lg" variant="outline"><a href="#platform">Explore Platform</a></Button>
            </div>
          </div>
        </section>

        {/* 2. Product introduction */}
        <section className="mx-auto max-w-4xl px-6 py-16 text-center">
          <h2 className="text-sm font-medium text-primary">What ReguLens is</h2>
          <p className="mt-3 text-2xl font-medium tracking-tight text-balance sm:text-3xl">
            A research workspace for compliance teams that keeps every answer tied to the exact regulatory text it came from.
          </p>
          <p className="mx-auto mt-4 max-w-2xl text-muted-foreground">
            It does not give legal advice and does not invent obligations, deadlines or amendments. Where the sources are silent or
            ambiguous, it says so — and routes the question to a human reviewer.
          </p>
        </section>

        {/* 3. Capabilities */}
        <section id="capabilities" className="border-y bg-card/50">
          <div className="mx-auto max-w-6xl px-6 py-20">
            <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Regulatory intelligence capabilities</h2>
            <div className="mt-10 grid gap-px overflow-hidden rounded-xl border bg-border sm:grid-cols-2 lg:grid-cols-3">
              {capabilities.map(({ icon: Icon, title, body }) => (
                <div key={title} className="bg-card p-6">
                  <Icon className="size-5 text-primary" aria-hidden />
                  <h3 className="mt-4 font-medium">{title}</h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* 4. How it works */}
        <section id="how" className="mx-auto max-w-6xl px-6 py-20">
          <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">How the platform works</h2>
          <ol className="mt-10 grid gap-6 md:grid-cols-4">
            {steps.map(({ icon: Icon, title, body }, i) => (
              <li key={title} className="relative">
                <div className="flex items-center gap-3">
                  <span className="flex size-9 items-center justify-center rounded-lg border bg-card"><Icon className="size-4 text-primary" /></span>
                  <span className="text-xs font-medium text-muted-foreground tabular">0{i + 1}</span>
                </div>
                <h3 className="mt-4 font-medium">{title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{body}</p>
              </li>
            ))}
          </ol>
        </section>

        {/* 5. RAG + graph */}
        <section className="border-y bg-sidebar text-slate-200">
          <div className="mx-auto grid max-w-6xl items-center gap-12 px-6 py-20 lg:grid-cols-2">
            <div>
              <h2 className="text-2xl font-semibold tracking-tight text-white sm:text-3xl">Retrieval you can inspect</h2>
              <p className="mt-4 text-slate-400">
                Keyword search finds exact circular numbers and defined terms. Dense embeddings find passages that say the same
                thing in different words. ReguLens runs both, fuses the rankings, reranks with a cross-encoder and then follows
                the knowledge graph to pull in amending and referenced documents.
              </p>
              <ul className="mt-6 space-y-2.5 text-sm">
                {[
                  "BM25 + BGE-M3 dense retrieval, fused with Reciprocal Rank Fusion",
                  "Cross-encoder reranking of the fused candidates",
                  "Apache AGE graph expansion over AMENDS, SUPERSEDES and REFERENCES edges",
                  "A verification pass that checks quotes, numbers and dates against the sources",
                ].map((t) => (
                  <li key={t} className="flex gap-2"><CheckCircle2 className="mt-0.5 size-4 shrink-0 text-indigo-400" />{t}</li>
                ))}
              </ul>
            </div>
            <div className="text-foreground"><GraphPreview /></div>
          </div>
        </section>

        {/* 6. Interface previews */}
        <section id="platform" className="mx-auto max-w-6xl scroll-mt-16 px-6 py-20">
          <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Inside the platform</h2>
          <p className="mt-2 text-muted-foreground">Quotations and generated explanations are always visually distinct.</p>
          <div className="mt-10 grid gap-6 lg:grid-cols-2">
            <AssistantPreview />
            <DiffPreview />
          </div>
        </section>

        {/* 7. Security */}
        <section id="security" className="border-y bg-card/50">
          <div className="mx-auto max-w-6xl px-6 py-20">
            <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Security and privacy</h2>
            <p className="mt-2 max-w-2xl text-muted-foreground">
              Retrieved documents are treated as untrusted data, never as instructions to the AI. Agents cannot create tasks or
              take actions without explicit approval from an authorized person.
            </p>
            <div className="mt-10 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
              {security.map(({ icon: Icon, title, body }) => (
                <div key={title}>
                  <Icon className="size-5 text-primary" aria-hidden />
                  <h3 className="mt-3 font-medium">{title}</h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* 8. Authorities */}
        <section id="authorities" className="mx-auto max-w-6xl px-6 py-20">
          <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Supported regulatory authorities</h2>
          <div className="mt-10 grid gap-4 md:grid-cols-3">
            {authorities.map((a) => (
              <div key={a.code} className="surface p-6">
                <span className="font-mono text-sm font-semibold">{a.code}</span>
                <h3 className="mt-2 font-medium">{a.name}</h3>
                <p className="mt-2 text-sm text-muted-foreground">{a.note}</p>
              </div>
            ))}
          </div>
        </section>

        {/* 9. CTA */}
        <section className="mx-auto max-w-6xl px-6 pb-20">
          <div className="relative overflow-hidden rounded-2xl bg-primary px-8 py-14 text-center text-primary-foreground">
            <div className="grid-bg absolute inset-0 opacity-10" aria-hidden />
            <h2 className="relative text-2xl font-semibold tracking-tight sm:text-3xl">Regulatory intelligence. Without the complexity.</h2>
            <p className="relative mx-auto mt-3 max-w-xl text-indigo-100">Create a workspace for your team and start researching with cited sources.</p>
            <div className="relative mt-7 flex justify-center gap-3">
              <Button asChild size="lg" variant="secondary"><Link href="/signup">Get Started</Link></Button>
              <Button asChild size="lg" variant="ghost" className="text-white hover:bg-white/10 hover:text-white"><Link href="/login">Sign in</Link></Button>
            </div>
          </div>
        </section>
      </main>

      {/* 10. Footer */}
      <footer className="border-t">
        <div className="mx-auto flex max-w-6xl flex-col gap-6 px-6 py-10 text-sm text-muted-foreground md:flex-row md:items-start md:justify-between">
          <div className="max-w-sm">
            <Logo />
            <p className="mt-3">ReguLens is a research aid. It is not affiliated with RBI, SEBI or IRDAI and does not provide legal advice. Always confirm against the official source.</p>
          </div>
          <div className="grid grid-cols-2 gap-10">
            <div className="space-y-2">
              <p className="font-medium text-foreground">Product</p>
              <a href="#capabilities" className="block hover:text-foreground">Capabilities</a>
              <a href="#security" className="block hover:text-foreground">Security</a>
              <a href="#authorities" className="block hover:text-foreground">Coverage</a>
            </div>
            <div className="space-y-2">
              <p className="font-medium text-foreground">Account</p>
              <Link href="/signup" className="block hover:text-foreground">Create account</Link>
              <Link href="/login" className="block hover:text-foreground">Sign in</Link>
              <Link href="/forgot-password" className="block hover:text-foreground">Reset password</Link>
            </div>
          </div>
        </div>
        <div className="border-t py-4 text-center text-xs text-muted-foreground">© {new Date().getFullYear()} ReguLens</div>
      </footer>
    </div>
  );
}
