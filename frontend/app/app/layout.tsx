import { redirect } from "next/navigation";

import { AppShell } from "@/components/app/app-shell";
import { MeProvider } from "@/components/app/me-context";
import { getMe } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const me = await getMe();
  if (!me) redirect("/login");
  return (
    <MeProvider me={me}>
      <AppShell>{children}</AppShell>
    </MeProvider>
  );
}
