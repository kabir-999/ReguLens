import fs from "node:fs";
import path from "node:path";

import { expect, type APIRequestContext, type Page } from "@playwright/test";

const OUTBOX = path.resolve(process.env.E2E_OUTBOX_DIR || "../backend/storage/outbox");

export const PASSWORD = "Correct-Horse-9-Battery";

export function uniqueEmail(tag: string) {
  return `e2e-${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@example.com`;
}

const MAILPIT = process.env.E2E_MAILPIT_URL; // e.g. http://127.0.0.1:8025 for the docker compose dev profile

function linkIn(text: string, route: string): string | null {
  const m = text.match(new RegExp(`https?://[^\\s]+/${route}\\?token=[A-Za-z0-9_\\-]+`));
  return m ? new URL(m[0]).pathname + new URL(m[0]).search : null;
}

async function linkFromMailpit(to: string, route: string): Promise<string | null> {
  const list = await fetch(`${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:"${to}"`)}&limit=5`);
  if (!list.ok) return null;
  const { messages } = (await list.json()) as { messages: { ID: string }[] };
  for (const { ID } of messages ?? []) {
    const msg = await fetch(`${MAILPIT}/api/v1/message/${ID}`);
    const link = msg.ok ? linkIn(((await msg.json()) as { Text: string }).Text, route) : null;
    if (link) return link;
  }
  return null;
}

/** Return the link for `route` from the newest email to an address (dev file outbox, or Mailpit). */
export async function linkFromOutbox(to: string, route: "verify-email" | "reset-password", timeoutMs = 20_000): Promise<string> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (MAILPIT) {
      const link = await linkFromMailpit(to, route);
      if (link) return link;
      await new Promise((r) => setTimeout(r, 500));
      continue;
    }
    if (fs.existsSync(OUTBOX)) {
      const files = fs.readdirSync(OUTBOX).filter((f) => f.endsWith(".json")).sort().reverse();
      for (const f of files) {
        const mail = JSON.parse(fs.readFileSync(path.join(OUTBOX, f), "utf8")) as { to: string; text: string };
        if (mail.to.toLowerCase() !== to.toLowerCase()) continue;
        const link = linkIn(mail.text, route);
        if (link) return link;
      }
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error(`No ${route} email for ${to} in ${MAILPIT ?? OUTBOX}`);
}

async function csrf(api: APIRequestContext): Promise<string> {
  const r = await api.get("/api/auth/csrf");
  return ((await r.json()) as { csrf_token: string }).csrf_token;
}

/** Create (and, if the server requires it, verify) an account through the public API. */
export async function signupAndVerifyViaApi(api: APIRequestContext, name: string, email: string, org: string) {
  let token = await csrf(api);
  const s = await api.post("/api/auth/signup", { data: { full_name: name, email, password: PASSWORD, organization_name: org }, headers: { "X-CSRF-Token": token } });
  expect(s.status()).toBe(201);
  if ((await s.json()).verification_required === false) return;
  const link = await linkFromOutbox(email, "verify-email");
  token = await csrf(api);
  const v = await api.post("/api/auth/verify-email", { data: { token: new URL(link, "http://x").searchParams.get("token") }, headers: { "X-CSRF-Token": token } });
  expect(v.status()).toBe(200);
}

export async function login(page: Page, email: string, password = PASSWORD) {
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/app(\?|$|\/)/);
}

/** Confirm the dialog opened by a workflow button (TransitionButtons / Confirm). */
export async function confirmDialog(page: Page, name: string | RegExp = "Confirm") {
  const dialog = page.getByRole("dialog").or(page.getByRole("alertdialog"));
  await dialog.getByRole("button", { name }).click();
}
