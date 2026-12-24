import "server-only";

import { cookies } from "next/headers";

import type { Me } from "@/types";

const BACKEND = process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000";

/**
 * Server-side session lookup used to gate rendering of authenticated pages.
 * This is a UX convenience only: every API endpoint independently enforces authentication
 * and authorization on the backend.
 */
export async function getMe(): Promise<Me | null> {
  const store = await cookies();
  const session = store.get("regulens_session");
  if (!session) return null;
  try {
    const res = await fetch(`${BACKEND}/api/auth/me`, {
      headers: { cookie: `regulens_session=${session.value}` },
      cache: "no-store",
    });
    if (!res.ok) return null;
    return (await res.json()) as Me;
  } catch {
    return null;
  }
}
